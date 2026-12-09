from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import FinancialTransaction

HIGH_RISK_CATEGORIES = {"crypto", "cash_advance", "gift_cards", "gambling"}


def assess_transaction(db: Session, *, actor_user_id: str, amount_minor: int,
                       merchant_category: str, counterparty_country: str) -> dict:
    """Transparent, deterministic demo rules. This is not a production fraud model."""
    score = 0
    reasons: list[str] = []
    amount = amount_minor / 100

    if amount >= 100_000:
        score += 35
        reasons.append("Large-value transfer (>= INR 100,000)")
    elif amount >= 50_000:
        score += 25
        reasons.append("Elevated transfer amount (>= INR 50,000)")
    elif amount >= 10_000:
        score += 12
        reasons.append("Higher-than-baseline transfer amount (>= INR 10,000)")

    since = datetime.now(timezone.utc) - timedelta(hours=1)
    recent_count = db.scalar(
        select(func.count(FinancialTransaction.id)).where(
            FinancialTransaction.actor_user_id == actor_user_id,
            FinancialTransaction.created_at >= since,
        )
    ) or 0
    if recent_count >= 5:
        score += 30
        reasons.append("High transaction velocity: 5 or more in the last hour")
    elif recent_count >= 3:
        score += 18
        reasons.append("Elevated transaction velocity: 3 or more in the last hour")

    if merchant_category in HIGH_RISK_CATEGORIES:
        score += 25
        reasons.append(f"High-risk merchant category: {merchant_category}")

    if counterparty_country != "IN":
        score += 18
        reasons.append(f"Cross-border counterparty country: {counterparty_country}")

    score = min(score, 100)
    if score >= settings.risk_decline_threshold:
        decision = "DECLINE"
    elif score >= settings.risk_review_threshold:
        decision = "REVIEW"
    else:
        decision = "APPROVE"

    if not reasons:
        reasons.append("No configured demo risk rules were triggered")
    return {"score": score, "decision": decision, "reasons": reasons, "policy_version": "rules-v1"}
