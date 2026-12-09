from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings, validate_runtime_settings
from app.database import SessionLocal, engine, get_db, init_db
from app.models import User
from app.schemas import LoginRequest, ReviewDecision, TransactionCreate
from app.security import create_access_token, get_current_user, require_admin, verify_password
from app.services import (create_transaction, dashboard_summary, get_transaction,
                          list_accounts, list_audit_logs, list_processed_events,
                          list_review_queue, list_transactions, review_transaction,
                          seed_demo_data, transaction_to_dict)

logging.basicConfig(level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("finguard.api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    validate_runtime_settings()
    init_db()
    with SessionLocal() as db:
        seed_demo_data(db)
    logger.info("FinGuard API started in %s mode", settings.app_env)
    yield
    logger.info("FinGuard API stopped")


app = FastAPI(
    title=settings.app_name,
    description="A simulated distributed financial transaction processing and risk management platform.",
    version="1.0.0",
    lifespan=lifespan,
)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
app.mount("/assets", StaticFiles(directory=FRONTEND_DIR), name="assets")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/api/health/live", tags=["Health"])
def liveness():
    return {"status": "alive", "service": "api"}


@app.get("/api/health/ready", tags=["Health"])
def readiness(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ready", "database": "connected", "service": "api"}
    except Exception as exc:
        logger.exception("Readiness check failed")
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc


@app.post("/api/auth/login", tags=["Authentication"])
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.lower()).first()
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    return {
        "access_token": create_access_token(user),
        "token_type": "bearer",
        "expires_in": settings.token_ttl_minutes * 60,
        "user": {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role},
    }


@app.get("/api/auth/me", tags=["Authentication"])
def me(user: User = Depends(get_current_user)):
    return {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role}


@app.get("/api/dashboard/summary", tags=["Dashboard"])
def summary(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return dashboard_summary(db)


@app.get("/api/accounts", tags=["Accounts"])
def accounts(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return list_accounts(db, user)


@app.get("/api/transactions", tags=["Transactions"])
def transactions(
    limit: int = Query(default=50, ge=1, le=200),
    status: str | None = Query(default=None, pattern="^(SETTLED|UNDER_REVIEW|DECLINED)$"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return list_transactions(db, user, limit, status)


@app.post("/api/transactions", tags=["Transactions"], status_code=201)
def submit_transaction(
    payload: TransactionCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if idempotency_key is None:
        raise HTTPException(status_code=400, detail="Idempotency-Key header is required")
    tx, replayed = create_transaction(db, user, payload, idempotency_key)
    return {"transaction": transaction_to_dict(tx, db), "idempotent_replay": replayed}


@app.get("/api/transactions/{transaction_id}", tags=["Transactions"])
def transaction_detail(transaction_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return get_transaction(db, user, transaction_id)


@app.get("/api/reviews", tags=["Risk Operations"])
def reviews(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    return list_review_queue(db)


@app.post("/api/reviews/{transaction_id}/decision", tags=["Risk Operations"])
def decide_review(
    transaction_id: str,
    payload: ReviewDecision,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    tx = review_transaction(db, user, transaction_id, payload.decision, payload.note)
    return transaction_to_dict(tx, db)


@app.get("/api/audit", tags=["Operations"])
def audit_logs(limit: int = Query(default=50, ge=1, le=200), _: User = Depends(require_admin), db: Session = Depends(get_db)):
    return list_audit_logs(db, limit)


@app.get("/api/events", tags=["Operations"])
def processed_events(limit: int = Query(default=30, ge=1, le=100), _: User = Depends(require_admin), db: Session = Depends(get_db)):
    return list_processed_events(db, limit)


@app.get("/api/risk/policy", tags=["Risk Operations"])
def risk_policy(_: User = Depends(get_current_user)):
    return {
        "policy_version": "rules-v1",
        "review_threshold": settings.risk_review_threshold,
        "decline_threshold": settings.risk_decline_threshold,
        "max_transaction_amount_inr": settings.max_transaction_amount,
        "high_risk_categories": ["crypto", "cash_advance", "gift_cards", "gambling"],
        "note": "Demonstration rules only; not a production fraud detection model.",
    }
