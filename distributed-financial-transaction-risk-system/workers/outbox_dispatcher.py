from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone

from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models import OutboxEvent
from workers.common import STREAM_NAME, configure_logging, redis_client

logger = logging.getLogger("finguard.outbox")


def dispatch_once(client) -> int:
    dispatched = 0
    with SessionLocal() as db:
        events = db.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.status == "PENDING")
            .order_by(OutboxEvent.created_at.asc())
            .limit(100)
            .with_for_update(skip_locked=True)
        ).all()
        for event in events:
            try:
                client.xadd(STREAM_NAME, {
                    "event_id": event.id,
                    "event_type": event.event_type,
                    "aggregate_type": event.aggregate_type,
                    "aggregate_id": event.aggregate_id,
                    "payload": json.dumps(event.payload, separators=(",", ":")),
                    "created_at": event.created_at.isoformat(),
                }, maxlen=100_000, approximate=True)
                event.status = "PUBLISHED"
                event.published_at = datetime.now(timezone.utc)
                event.attempts += 1
                event.last_error = None
                dispatched += 1
            except Exception as exc:  # retain the row for retry on the next poll
                event.attempts += 1
                event.last_error = str(exc)[:2000]
                logger.exception("Could not publish outbox event %s", event.id)
                if event.attempts >= 20:
                    event.status = "DEAD"
        db.commit()
    return dispatched


def main() -> None:
    configure_logging()
    logger.info("Outbox dispatcher starting")
    client = None
    while True:
        try:
            if client is None:
                client = redis_client()
                logger.info("Connected to Redis stream %s", STREAM_NAME)
            count = dispatch_once(client)
            if count:
                logger.info("Published %s outbox event(s)", count)
            time.sleep(settings.outbox_poll_seconds)
        except KeyboardInterrupt:
            logger.info("Outbox dispatcher stopping")
            break
        except Exception:
            logger.exception("Outbox dispatcher loop failed; retrying")
            client = None
            time.sleep(3)


if __name__ == "__main__":
    main()
