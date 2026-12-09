from __future__ import annotations

import json
import logging
import os
import socket
import time
import uuid

from sqlalchemy import select

from app.database import SessionLocal
from app.models import AuditLog, ProcessedEvent
from workers.common import (CONSUMER_GROUP, DEAD_LETTER_STREAM, STREAM_NAME,
                            configure_logging, redis_client)

logger = logging.getLogger("finguard.event-worker")


def ensure_group(client) -> None:
    try:
        client.xgroup_create(STREAM_NAME, CONSUMER_GROUP, id="0", mkstream=True)
    except Exception as exc:
        # BUSYGROUP is the normal case after another replica created it.
        if "BUSYGROUP" not in str(exc):
            raise


def process_message(message_id: str, fields: dict) -> bool:
    event_id = fields.get("event_id")
    if not event_id:
        raise ValueError("Stream message is missing event_id")
    payload = json.loads(fields.get("payload", "{}"))
    with SessionLocal() as db:
        existing = db.get(ProcessedEvent, event_id)
        if existing is None:
            db.add(ProcessedEvent(
                event_id=event_id,
                event_type=fields.get("event_type", "unknown"),
                aggregate_id=fields.get("aggregate_id", "unknown"),
                payload=payload,
            ))
            db.add(AuditLog(
                actor_user_id=None,
                action="EVENT_CONSUMED",
                entity_type=fields.get("aggregate_type", "event"),
                entity_id=fields.get("aggregate_id", event_id),
                details={"event_id": event_id, "event_type": fields.get("event_type", "unknown"),
                         "stream_message_id": message_id},
            ))
            db.commit()
    return True


def main() -> None:
    configure_logging()
    consumer = f"{socket.gethostname()}-{uuid.uuid4().hex[:8]}"
    logger.info("Event worker starting as %s", consumer)
    client = None
    while True:
        try:
            if client is None:
                client = redis_client()
                ensure_group(client)
                logger.info("Consuming stream %s in group %s", STREAM_NAME, CONSUMER_GROUP)
            batches = client.xreadgroup(
                groupname=CONSUMER_GROUP,
                consumername=consumer,
                streams={STREAM_NAME: ">"},
                count=20,
                block=5000,
            )
            for stream, messages in batches:
                for message_id, fields in messages:
                    try:
                        process_message(message_id, fields)
                        client.xack(STREAM_NAME, CONSUMER_GROUP, message_id)
                        logger.info("Processed event %s (%s)", fields.get("event_id"), fields.get("event_type"))
                    except Exception as exc:
                        logger.exception("Event %s failed; forwarding to dead-letter stream", message_id)
                        try:
                            client.xadd(DEAD_LETTER_STREAM, {
                                "source_message_id": message_id,
                                "fields": json.dumps(fields),
                                "error": str(exc)[:2000],
                            }, maxlen=10_000, approximate=True)
                            client.xack(STREAM_NAME, CONSUMER_GROUP, message_id)
                        except Exception:
                            logger.exception("Could not dead-letter event; it remains pending")
        except KeyboardInterrupt:
            logger.info("Event worker stopping")
            break
        except Exception:
            logger.exception("Event worker loop failed; reconnecting")
            client = None
            time.sleep(3)


if __name__ == "__main__":
    main()
