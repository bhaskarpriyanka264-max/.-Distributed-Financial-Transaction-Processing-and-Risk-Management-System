from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (Account, AuditLog, FinancialTransaction, LedgerEntry,
                        OutboxEvent, RiskAssessment, User)
from app.risk_engine import assess_transaction
from app.schemas import TransactionCreate


def money_string(amount_minor: int) -> str:
    return f"{amount_minor / 100:.2f}"


def account_to_dict(account: Account) -> dict:
    return {
        "id": account.id,
        "account_number": account.account_number,
        "display_name": account.display_name,
        "currency": account.currency,
        "balance_minor": account.balance_minor,
        "balance": money_string(account.balance_minor),
        "status": account.status,
    }


def transaction_to_dict(tx: FinancialTransaction, db: Session | None = None) -> dict:
    result = {
        "id": tx.id,
        "reference": tx.reference,
        "source_account_id": tx.source_account_id,
        "destination_account_id": tx.destination_account_id,
        "amount_minor": tx.amount_minor,
        "amount": money_string(tx.amount_minor),
        "currency": tx.currency,
        "description": tx.description,
        "merchant_category": tx.merchant_category,
        "counterparty_country": tx.counterparty_country,
        "status": tx.status,
        "risk_score": tx.risk_score,
        "risk_decision": tx.risk_decision,
        "risk_reasons": tx.risk_reasons or [],
        "review_note": tx.review_note,
        "created_at": tx.created_at.isoformat() if tx.created_at else None,
        "updated_at": tx.updated_at.isoformat() if tx.updated_at else None,
    }
    if db is not None:
        source = db.get(Account, tx.source_account_id)
        destination = db.get(Account, tx.destination_account_id)
        result["source_account"] = source.account_number if source else "Unknown"
        result["destination_account"] = destination.account_number if destination else "Unknown"
    return result


def _can_access_account(account: Account | None, actor: User) -> bool:
    return account is not None and (actor.role == "admin" or account.owner_user_id == actor.id)


def _add_outbox(db: Session, tx: FinancialTransaction, event_type: str) -> None:
    db.add(OutboxEvent(
        aggregate_type="financial_transaction",
        aggregate_id=tx.id,
        event_type=event_type,
        payload={
            "transaction_id": tx.id,
            "reference": tx.reference,
            "status": tx.status,
            "amount_minor": tx.amount_minor,
            "currency": tx.currency,
            "risk_score": tx.risk_score,
            "risk_decision": tx.risk_decision,
            "occurred_at": datetime.now(timezone.utc).isoformat(),
        },
        status="PENDING",
    ))


def _add_ledger_entries(db: Session, tx: FinancialTransaction,
                        source: Account, destination: Account) -> None:
    source.balance_minor -= tx.amount_minor
    destination.balance_minor += tx.amount_minor
    db.add_all([
        LedgerEntry(
            transaction_id=tx.id,
            account_id=source.id,
            entry_type="DEBIT",
            amount_minor=tx.amount_minor,
            balance_after_minor=source.balance_minor,
            currency=tx.currency,
        ),
        LedgerEntry(
            transaction_id=tx.id,
            account_id=destination.id,
            entry_type="CREDIT",
            amount_minor=tx.amount_minor,
            balance_after_minor=destination.balance_minor,
            currency=tx.currency,
        ),
    ])


def create_transaction(db: Session, actor: User, payload: TransactionCreate,
                       idempotency_key: str) -> tuple[FinancialTransaction, bool]:
    if not idempotency_key or len(idempotency_key) < 8 or len(idempotency_key) > 128:
        raise HTTPException(status_code=400, detail="Idempotency-Key must be 8 to 128 characters")
    if payload.currency != "INR":
        raise HTTPException(status_code=422, detail="This demo ledger supports INR only")
    if payload.amount_minor > settings.max_transaction_amount * 100:
        raise HTTPException(status_code=422, detail=f"Amount exceeds configured maximum of INR {settings.max_transaction_amount}")

    canonical = payload.model_dump(mode="json")
    request_hash = hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()
    previous = db.scalar(select(FinancialTransaction).where(
        FinancialTransaction.actor_user_id == actor.id,
        FinancialTransaction.idempotency_key == idempotency_key,
    ))
    if previous:
        if previous.request_hash != request_hash:
            raise HTTPException(status_code=409, detail="Idempotency key was already used with a different request")
        return previous, True

    account_rows = db.scalars(
        select(Account)
        .where(Account.id.in_([payload.source_account_id, payload.destination_account_id]))
        .order_by(Account.id)
        .with_for_update()
    ).all()
    accounts = {account.id: account for account in account_rows}
    source = accounts.get(payload.source_account_id)
    destination = accounts.get(payload.destination_account_id)
    if not _can_access_account(source, actor) or not _can_access_account(destination, actor):
        raise HTTPException(status_code=404, detail="One or more accounts were not found")
    if source.id == destination.id:
        raise HTTPException(status_code=422, detail="Source and destination accounts must be different")
    if source.status != "ACTIVE" or destination.status != "ACTIVE":
        raise HTTPException(status_code=409, detail="Both accounts must be active")
    if source.currency != payload.currency or destination.currency != payload.currency:
        raise HTTPException(status_code=422, detail="Account currency does not match transaction currency")
    if source.balance_minor < payload.amount_minor:
        raise HTTPException(status_code=409, detail="Insufficient available balance")

    risk = assess_transaction(
        db,
        actor_user_id=actor.id,
        amount_minor=payload.amount_minor,
        merchant_category=payload.merchant_category,
        counterparty_country=payload.counterparty_country,
    )
    status_value = {"APPROVE": "SETTLED", "REVIEW": "UNDER_REVIEW", "DECLINE": "DECLINED"}[risk["decision"]]
    tx = FinancialTransaction(
        reference=f"FG-{secrets.token_hex(6).upper()}",
        actor_user_id=actor.id,
        source_account_id=source.id,
        destination_account_id=destination.id,
        amount_minor=payload.amount_minor,
        currency=payload.currency,
        description=payload.description,
        merchant_category=payload.merchant_category,
        counterparty_country=payload.counterparty_country,
        status=status_value,
        risk_score=risk["score"],
        risk_decision=risk["decision"],
        risk_reasons=risk["reasons"],
        idempotency_key=idempotency_key,
        request_hash=request_hash,
    )
    db.add(tx)
    db.flush()
    db.add(RiskAssessment(
        transaction_id=tx.id,
        score=risk["score"],
        decision=risk["decision"],
        reasons=risk["reasons"],
        policy_version=risk["policy_version"],
    ))

    if status_value == "SETTLED":
        _add_ledger_entries(db, tx, source, destination)
        event_type = "transaction.settled"
    elif status_value == "UNDER_REVIEW":
        event_type = "transaction.review_required"
    else:
        event_type = "transaction.declined"

    db.add(AuditLog(
        actor_user_id=actor.id,
        action="TRANSACTION_CREATED",
        entity_type="financial_transaction",
        entity_id=tx.id,
        details={"status": tx.status, "risk_score": tx.risk_score, "amount_minor": tx.amount_minor},
    ))
    _add_outbox(db, tx, event_type)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        previous = db.scalar(select(FinancialTransaction).where(
            FinancialTransaction.actor_user_id == actor.id,
            FinancialTransaction.idempotency_key == idempotency_key,
        ))
        if previous and previous.request_hash == request_hash:
            return previous, True
        raise HTTPException(status_code=409, detail="Transaction conflict; retry with a new idempotency key") from exc
    db.refresh(tx)
    return tx, False


def review_transaction(db: Session, actor: User, transaction_id: str,
                       decision: str, note: str) -> FinancialTransaction:
    tx = db.scalar(select(FinancialTransaction).where(
        FinancialTransaction.id == transaction_id
    ).with_for_update())
    if tx is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    if tx.status != "UNDER_REVIEW":
        raise HTTPException(status_code=409, detail="Only transactions under review can be decided")

    accounts = db.scalars(
        select(Account)
        .where(Account.id.in_([tx.source_account_id, tx.destination_account_id]))
        .order_by(Account.id)
        .with_for_update()
    ).all()
    account_map = {item.id: item for item in accounts}
    source = account_map.get(tx.source_account_id)
    destination = account_map.get(tx.destination_account_id)
    if source is None or destination is None:
        raise HTTPException(status_code=409, detail="Transaction account is no longer available")

    if decision == "approve":
        if source.status != "ACTIVE" or destination.status != "ACTIVE":
            raise HTTPException(status_code=409, detail="Both accounts must be active before approval")
        if source.balance_minor < tx.amount_minor:
            raise HTTPException(status_code=409, detail="Insufficient balance at approval time")
        _add_ledger_entries(db, tx, source, destination)
        tx.status = "SETTLED"
        event_type = "transaction.settled_after_review"
        audit_action = "TRANSACTION_APPROVED"
    else:
        tx.status = "DECLINED"
        event_type = "transaction.declined_after_review"
        audit_action = "TRANSACTION_REJECTED"

    tx.review_note = note
    tx.updated_at = datetime.now(timezone.utc)
    db.add(AuditLog(
        actor_user_id=actor.id,
        action=audit_action,
        entity_type="financial_transaction",
        entity_id=tx.id,
        details={"decision": decision, "note": note},
    ))
    _add_outbox(db, tx, event_type)
    db.commit()
    db.refresh(tx)
    return tx


def seed_demo_data(db: Session) -> None:
    from app.security import hash_password

    existing = db.scalar(select(User).where(User.email == settings.demo_user_email.lower()))
    if existing:
        return
    user = User(
        email=settings.demo_user_email.lower(),
        full_name=settings.demo_user_name,
        password_hash=hash_password(settings.demo_user_password),
        role="admin",
        is_active=True,
    )
    db.add(user)
    db.flush()
    db.add_all([
        Account(account_number="FG-1000-0001", owner_user_id=user.id,
                display_name="Primary Operating", currency="INR", balance_minor=1_500_000),
        Account(account_number="FG-1000-0002", owner_user_id=user.id,
                display_name="Reserve Savings", currency="INR", balance_minor=500_000),
        Account(account_number="FG-1000-0003", owner_user_id=user.id,
                display_name="Settlement Account", currency="INR", balance_minor=250_000),
    ])
    db.commit()


def list_accounts(db: Session, actor: User) -> list[dict]:
    stmt = select(Account).order_by(Account.created_at.asc())
    if actor.role != "admin":
        stmt = stmt.where(Account.owner_user_id == actor.id)
    return [account_to_dict(item) for item in db.scalars(stmt).all()]


def list_transactions(db: Session, actor: User, limit: int = 50, status_filter: str | None = None) -> list[dict]:
    stmt = select(FinancialTransaction).order_by(FinancialTransaction.created_at.desc()).limit(limit)
    if actor.role != "admin":
        stmt = stmt.where(FinancialTransaction.actor_user_id == actor.id)
    if status_filter:
        stmt = stmt.where(FinancialTransaction.status == status_filter.upper())
    return [transaction_to_dict(tx, db) for tx in db.scalars(stmt).all()]


def get_transaction(db: Session, actor: User, transaction_id: str) -> dict:
    tx = db.get(FinancialTransaction, transaction_id)
    if tx is None or (actor.role != "admin" and tx.actor_user_id != actor.id):
        raise HTTPException(status_code=404, detail="Transaction not found")
    result = transaction_to_dict(tx, db)
    result["ledger_entries"] = [
        {
            "account_id": entry.account_id,
            "entry_type": entry.entry_type,
            "amount_minor": entry.amount_minor,
            "balance_after_minor": entry.balance_after_minor,
            "currency": entry.currency,
            "created_at": entry.created_at.isoformat(),
        }
        for entry in db.scalars(select(LedgerEntry).where(LedgerEntry.transaction_id == tx.id).order_by(LedgerEntry.created_at)).all()
    ]
    return result


def list_review_queue(db: Session) -> list[dict]:
    items = db.scalars(select(FinancialTransaction).where(
        FinancialTransaction.status == "UNDER_REVIEW"
    ).order_by(FinancialTransaction.created_at.asc())).all()
    return [transaction_to_dict(tx, db) for tx in items]


def dashboard_summary(db: Session) -> dict:
    statuses = {status: count for status, count in db.execute(
        select(FinancialTransaction.status, func.count(FinancialTransaction.id)).group_by(FinancialTransaction.status)
    ).all()}
    settled_volume = db.scalar(select(func.coalesce(func.sum(FinancialTransaction.amount_minor), 0)).where(
        FinancialTransaction.status == "SETTLED"
    )) or 0
    total_accounts = db.scalar(select(func.count(Account.id))) or 0
    total_transactions = db.scalar(select(func.count(FinancialTransaction.id))) or 0
    average_risk = db.scalar(select(func.coalesce(func.avg(FinancialTransaction.risk_score), 0))) or 0
    return {
        "total_transactions": total_transactions,
        "settled": statuses.get("SETTLED", 0),
        "under_review": statuses.get("UNDER_REVIEW", 0),
        "declined": statuses.get("DECLINED", 0),
        "settled_volume_minor": int(settled_volume),
        "settled_volume": money_string(int(settled_volume)),
        "total_accounts": total_accounts,
        "average_risk_score": round(float(average_risk), 1),
    }


def list_audit_logs(db: Session, limit: int = 50) -> list[dict]:
    items = db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)).all()
    return [{
        "id": item.id,
        "actor_user_id": item.actor_user_id,
        "action": item.action,
        "entity_type": item.entity_type,
        "entity_id": item.entity_id,
        "details": item.details,
        "created_at": item.created_at.isoformat(),
    } for item in items]


def list_processed_events(db: Session, limit: int = 30) -> list[dict]:
    from app.models import ProcessedEvent
    items = db.scalars(select(ProcessedEvent).order_by(ProcessedEvent.processed_at.desc()).limit(limit)).all()
    return [{
        "event_id": item.event_id,
        "event_type": item.event_type,
        "aggregate_id": item.aggregate_id,
        "payload": item.payload,
        "processed_at": item.processed_at.isoformat(),
    } for item in items]
