import asyncio
import hashlib
import json
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from aiokafka import AIOKafkaProducer
from opentelemetry import propagate, trace

from app.core.config import settings

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)


class ClickEventPublisher:
    """Queue click events quickly and deliver them from a background task."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(
            maxsize=settings.KAFKA_EVENT_QUEUE_SIZE
        )
        self._worker: asyncio.Task[None] | None = None
        self._producer: AIOKafkaProducer | None = None

    async def start(self) -> None:
        if self._worker is None:
            # TestClient can start and stop the app repeatedly, with a new
            # event loop each time. asyncio queues bind to the loop that first
            # waits on them, so give each app lifespan its own queue.
            self._queue = asyncio.Queue(maxsize=settings.KAFKA_EVENT_QUEUE_SIZE)
            self._worker = asyncio.create_task(self._run(), name="click-event-publisher")

    async def stop(self) -> None:
        if self._worker is None:
            return
        self._worker.cancel()
        try:
            await self._worker
        except asyncio.CancelledError:
            pass
        self._worker = None
        await self._stop_producer()

    def publish(self, event: dict[str, Any]) -> None:
        """Never wait for Kafka; drop the event if the bounded queue is full."""
        try:
            self._queue.put_nowait(event)
        except asyncio.QueueFull:
            logger.warning("click_event_dropped", extra={"reason": "queue_full"})

    async def _start_producer(self) -> None:
        producer = AIOKafkaProducer(
            bootstrap_servers=settings.KAFKA_BOOTSTRAP_SERVERS,
            request_timeout_ms=max(100, int(settings.KAFKA_PRODUCER_TIMEOUT_SECONDS * 1000)),
            value_serializer=lambda value: json.dumps(value, separators=(",", ":")).encode(),
        )
        await asyncio.wait_for(
            producer.start(), timeout=settings.KAFKA_PRODUCER_TIMEOUT_SECONDS
        )
        self._producer = producer

    async def _stop_producer(self) -> None:
        producer, self._producer = self._producer, None
        if producer is not None:
            try:
                await asyncio.wait_for(
                    producer.stop(), timeout=settings.KAFKA_PRODUCER_TIMEOUT_SECONDS
                )
            except Exception:
                logger.exception("kafka_producer_stop_failed")

    async def _deliver(self, event: dict[str, Any]) -> None:
        for attempt in range(settings.KAFKA_PRODUCER_MAX_RETRIES + 1):
            try:
                if self._producer is None:
                    await self._start_producer()
                assert self._producer is not None
                with tracer.start_as_current_span("kafka.produce.click") as span:
                    span.set_attribute("messaging.system", "kafka")
                    span.set_attribute("messaging.destination.name", settings.KAFKA_CLICK_TOPIC)
                    span.set_attribute("messaging.operation", "publish")
                    carrier: dict[str, str] = {}
                    propagate.inject(carrier)
                    await asyncio.wait_for(
                        self._producer.send_and_wait(
                            settings.KAFKA_CLICK_TOPIC,
                            event,
                            key=event["code"].encode(),
                            headers=[(name, value.encode()) for name, value in carrier.items()],
                        ),
                        timeout=settings.KAFKA_PRODUCER_TIMEOUT_SECONDS,
                    )
                return
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "click_event_publish_failed", extra={"attempt": attempt + 1}
                )
                await self._stop_producer()
                if attempt < settings.KAFKA_PRODUCER_MAX_RETRIES:
                    await asyncio.sleep(min(0.25 * (2**attempt), 2.0))

    async def _run(self) -> None:
        while True:
            event = await self._queue.get()
            try:
                await self._deliver(event)
            finally:
                self._queue.task_done()


click_events = ClickEventPublisher()


def make_click_event(
    code: str,
    ip_address: str | None,
    user_agent: str | None,
    referrer: str | None,
) -> dict[str, Any]:
    ip_hash = None
    if ip_address:
        ip_hash = hashlib.sha256(
            f"{settings.IP_HASH_SECRET}:{ip_address}".encode()
        ).hexdigest()
    return {
        "event_id": str(uuid4()),
        "code": code,
        "timestamp": datetime.now(UTC).isoformat(),
        "ip_hash": ip_hash,
        "user_agent": user_agent,
        "referrer": referrer,
    }
