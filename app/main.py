import logging

from fastapi import FastAPI
from fastapi.responses import Response
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from redis.exceptions import RedisError

from app.api.auth import router as auth_router
from app.api.links import router as links_router
from app.core.config import settings
from app.core.observability import (
    KAFKA_CONSUMER_LAG,
    RequestObservabilityMiddleware,
    configure_logging,
    configure_tracing,
)
from app.core.rate_limit import rate_limit_request
from app.db.session import engine
from app.services.events import click_events
from app.services.redis_client import redis_client

configure_logging()
configure_tracing("link-shortener-api")

app = FastAPI(
    title=settings.app_name,
    description="A URL shortener with analytics",
    version="1.0.0"
    )

app.middleware("http")(rate_limit_request)
app.add_middleware(RequestObservabilityMiddleware)
FastAPIInstrumentor.instrument_app(app)
SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine)


@app.on_event("shutdown")
async def close_redis():
    await click_events.stop()
    await redis_client.aclose()
    from opentelemetry import trace

    provider = trace.get_tracer_provider()
    if hasattr(provider, "force_flush"):
        provider.force_flush(timeout_millis=3000)
    if hasattr(provider, "shutdown"):
        provider.shutdown()


@app.on_event("startup")
async def start_click_event_publisher():
    await click_events.start()

@app.get("/health")
async def health():
    return {
        "status": "ok", 
        "service": "link-shortener",
        }


@app.get("/metrics", include_in_schema=False)
async def metrics():
    # The Kafka consumer runs in another process, so its latest lag values are
    # shared through Redis and copied into this process's Prometheus registry.
    try:
        lag_values = await redis_client.hgetall("observability:kafka_consumer_lag")
        for partition, lag in lag_values.items():
            topic, separator, partition_id = partition.rpartition(":")
            if separator:
                KAFKA_CONSUMER_LAG.labels(topic, partition_id).set(float(lag))
    except RedisError:
        logging.getLogger(__name__).debug(
            "Unable to read Kafka consumer lag from Redis", exc_info=True
        )
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


app.include_router(links_router)
app.include_router(auth_router)
