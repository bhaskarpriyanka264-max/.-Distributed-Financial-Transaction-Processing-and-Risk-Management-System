from __future__ import annotations

import json
import sys
import types

# The worker business logic is exercised with a fake Redis client in this suite.
# Docker Compose installs the real redis-py package for actual stream transport.
if "redis" not in sys.modules:
    redis_stub = types.ModuleType("redis")
    class _RedisPlaceholder:
        @staticmethod
        def from_url(*args, **kwargs):
            raise RuntimeError("Use a fake Redis client in unit tests")
    redis_stub.Redis = _RedisPlaceholder
    sys.modules["redis"] = redis_stub

from sqlalchemy import select, func

from app.database import SessionLocal
from app.models import OutboxEvent, ProcessedEvent, AuditLog
from workers.outbox_dispatcher import dispatch_once
from workers.event_worker import process_message


class FakeRedis:
    def __init__(self):
        self.messages = []

    def xadd(self, stream, fields, **kwargs):
        self.messages.append((stream, fields))
        return f"{len(self.messages)}-0"


def test_outbox_dispatch_and_consumer_deduplication(client, auth_headers, account_ids):
    response = client.post(
        "/api/transactions",
        headers={**auth_headers, "Idempotency-Key":"worker-flow-test-0001"},
        json={
            "source_account_id":account_ids[0],
            "destination_account_id":account_ids[1],
            "amount":"25.00",
            "currency":"INR",
            "description":"Outbox integration test",
            "merchant_category":"general",
            "counterparty_country":"IN",
        },
    )
    assert response.status_code == 201

    fake_redis = FakeRedis()
    assert dispatch_once(fake_redis) == 1
    assert len(fake_redis.messages) == 1
    _, fields = fake_redis.messages[0]
    assert fields["event_type"] == "transaction.settled"

    # Consumer processing is idempotent by event_id, even when Redis redelivers.
    process_message("1-0", fields)
    process_message("1-0", fields)
    with SessionLocal() as db:
        processed_count = db.scalar(select(func.count(ProcessedEvent.event_id)))
        consumed_audits = db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "EVENT_CONSUMED"))
        published_count = db.scalar(select(func.count(OutboxEvent.id)).where(OutboxEvent.status == "PUBLISHED"))
    assert processed_count == 1
    assert consumed_audits == 1
    assert published_count == 1
