from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    app_name: str = os.getenv("APP_NAME", "FinGuard Distributed Transaction Platform")
    app_env: str = os.getenv("APP_ENV", "development")
    secret_key: str = os.getenv(
        "APP_SECRET_KEY", "local-development-secret-change-before-deployment"
    )
    token_ttl_minutes: int = int(os.getenv("TOKEN_TTL_MINUTES", "720"))
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./finguard_dev.db")
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    demo_user_email: str = os.getenv("DEMO_USER_EMAIL", "admin@demo.local")
    demo_user_password: str = os.getenv("DEMO_USER_PASSWORD", "DemoPass123!")
    demo_user_name: str = os.getenv("DEMO_USER_NAME", "Demo Administrator")
    risk_review_threshold: int = int(os.getenv("RISK_REVIEW_THRESHOLD", "50"))
    risk_decline_threshold: int = int(os.getenv("RISK_DECLINE_THRESHOLD", "80"))
    max_transaction_amount: int = int(os.getenv("MAX_TRANSACTION_AMOUNT", "500000"))
    outbox_poll_seconds: float = float(os.getenv("OUTBOX_POLL_SECONDS", "1.0"))
    worker_block_ms: int = int(os.getenv("WORKER_BLOCK_MS", "5000"))
    log_level: str = os.getenv("LOG_LEVEL", "INFO")


settings = Settings()


def validate_runtime_settings() -> None:
    if not 0 <= settings.risk_review_threshold <= 100:
        raise RuntimeError("RISK_REVIEW_THRESHOLD must be between 0 and 100")
    if not 0 <= settings.risk_decline_threshold <= 100:
        raise RuntimeError("RISK_DECLINE_THRESHOLD must be between 0 and 100")
    if settings.risk_decline_threshold <= settings.risk_review_threshold:
        raise RuntimeError("RISK_DECLINE_THRESHOLD must be greater than RISK_REVIEW_THRESHOLD")
    if settings.max_transaction_amount <= 0:
        raise RuntimeError("MAX_TRANSACTION_AMOUNT must be positive")
    if settings.app_env.lower() in {"production", "prod"}:
        if len(settings.secret_key) < 32 or settings.secret_key.startswith("replace-this"):
            raise RuntimeError("Production requires a unique APP_SECRET_KEY of at least 32 characters")
        if settings.demo_user_password == "DemoPass123!":
            raise RuntimeError("Production must not use the default demo administrator password")
