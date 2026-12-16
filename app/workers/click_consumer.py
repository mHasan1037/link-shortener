"""Consume Kafka click events and persist them in idempotent batches.

Run with ``python -m app.workers.click_consumer``.
"""
import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from aiokafka import AIOKafkaConsumer
from opentelemetry import propagate, trace
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.core.config import settings
from app.core.observability import (
    KAFKA_CONSUMER_LAG,
    configure_logging,
    configure_tracing,
)
from app.db.models import Click, Link
from app.db.session import AsyncSessionLocal, engine
from app.services.redis_client import redis_client

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)


def _click_row(event: dict[str, Any], link_id: int) -> dict[str, Any]:
    clicked_at = datetime.fromisoformat(event["timestamp"])
    if clicked_at.tzinfo is None:
        clicked_at = clicked_at.replace(tzinfo=UTC)
    return {
        "event_id": event["event_id"],
        "link_id": link_id,
        "clicked_at": clicked_at,
        "ip_address": event.get("ip_hash"),
        "user_agent": event.get("user_agent"),
        "referrer": event.get("referrer"),
    }


async def persist_batch(events: list[dict[str, Any]]) -> int:
    """Insert a batch atomically; repeated Kafka deliveries are ignored."""
    if not events:
        return 0
    async with AsyncSessionLocal() as session:
        codes = {event["code"] for event in events}
        result = await session.execute(select(Link.short_code, Link.id).where(Link.short_code.in_(codes)))
        link_ids = {code: link_id for code, link_id in result.all()}
        rows = [
            _click_row(event, link_ids[event["code"]])
            for event in events
            if event.get("code") in link_ids
        ]
        if not rows:
            return 0
        statement = (
            insert(Click)
            .values(rows)
            .on_conflict_do_nothing(constraint="uq_clicks_event_id")
        )
        result = await session.execute(statement)
        await session.commit()
        return result.rowcount or 0


async def consume() -> None:
    consumer = AIOKafkaConsumer(
        settings.KAFKA_CLICK_TOPIC,
        bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
        group_id=settings.KAFKA_CONSUMER_GROUP_ID,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        value_deserializer=lambda value: json.loads(value.decode("utf-8")),
    )
    await consumer.start()
    logger.info("click_consumer_started")
    try:
        while True:
            batches = await consumer.getmany(
                timeout_ms=settings.KAFKA_CONSUMER_POLL_TIMEOUT_MS,
                max_records=settings.KAFKA_CONSUMER_BATCH_SIZE,
            )
            messages = [message for partition_messages in batches.values() for message in partition_messages]
            observed_lag: dict[str, int] = {}
            for partition in consumer.assignment():
                try:
                    committed = await consumer.committed(partition)
                    highwater = consumer.highwatermark(partition)
                    if highwater is not None:
                        lag = max(0, highwater - (committed or 0))
                        KAFKA_CONSUMER_LAG.labels(partition.topic, str(partition.partition)).set(lag)
                        observed_lag[f"{partition.topic}:{partition.partition}"] = lag
                except Exception:
                    logger.exception("consumer_lag_update_failed", extra={"partition": str(partition)})
            if observed_lag:
                try:
                    await redis_client.hset("observability:kafka_consumer_lag", mapping=observed_lag)
                except Exception:
                    logger.exception("consumer_lag_publish_failed")
            if not messages:
                continue
            try:
                events = []
                for message in messages:
                    event = message.value
                    if "event_id" not in event:
                        # Events published by older API containers lack an ID.
                        # Kafka coordinates provide a stable ID across replay.
                        event["event_id"] = str(
                            uuid5(
                                NAMESPACE_URL,
                                f"{message.topic}:{message.partition}:{message.offset}",
                            )
                        )
                    events.append(event)
                carrier = {
                    name: value.decode("utf-8")
                    for name, value in (messages[0].headers or [])
                    if value is not None
                }
                parent_context = propagate.extract(carrier)
                with tracer.start_as_current_span(
                    "kafka.consume.click_batch", context=parent_context
                ) as span:
                    span.set_attribute("messaging.system", "kafka")
                    span.set_attribute("messaging.destination.name", settings.KAFKA_CLICK_TOPIC)
                    span.set_attribute("messaging.operation", "process")
                    span.set_attribute("messaging.batch.message_count", len(events))
                    inserted = await persist_batch(events)
                    # Advance Kafka only after the database transaction succeeds.
                    await consumer.commit()
                logger.info(
                    "click_batch_persisted",
                    extra={"received": len(messages), "inserted": inserted},
                )
            except Exception:
                logger.exception("click_batch_persist_failed", extra={"received": len(messages)})
                # Do not commit these offsets. Restart the consumer so Kafka
                # redelivers this batch after a short backoff.
                raise
    finally:
        await consumer.stop()
        await redis_client.aclose()
        await engine.dispose()


async def main() -> None:
    configure_logging()
    configure_tracing("link-shortener-click-consumer")
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

    SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine)
    await consume()


if __name__ == "__main__":
    asyncio.run(main())
