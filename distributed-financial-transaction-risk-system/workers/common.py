from __future__ import annotations

import logging
import os

import redis

from app.config import settings

STREAM_NAME = "finguard:transaction-events"
CONSUMER_GROUP = "finguard-processors"
DEAD_LETTER_STREAM = "finguard:transaction-events:dead-letter"


def configure_logging() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", settings.log_level).upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def redis_client() -> redis.Redis:
    client = redis.Redis.from_url(settings.redis_url, decode_responses=True,
                                  socket_connect_timeout=5, socket_timeout=10,
                                  health_check_interval=30)
    client.ping()
    return client
