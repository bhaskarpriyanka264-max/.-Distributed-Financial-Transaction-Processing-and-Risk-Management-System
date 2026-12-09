from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class TransactionCreate(BaseModel):
    source_account_id: str
    destination_account_id: str
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    description: str = Field(default="Internal transfer", min_length=3, max_length=240)
    merchant_category: str = Field(default="general", min_length=2, max_length=48)
    counterparty_country: str = Field(default="IN", min_length=2, max_length=2)

    @field_validator("currency", "counterparty_country")
    @classmethod
    def uppercase_codes(cls, value: str) -> str:
        return value.upper()

    @field_validator("merchant_category")
    @classmethod
    def normalize_category(cls, value: str) -> str:
        return value.strip().lower().replace(" ", "_")

    @model_validator(mode="after")
    def different_accounts(self):
        if self.source_account_id == self.destination_account_id:
            raise ValueError("Source and destination accounts must be different")
        return self

    @property
    def amount_minor(self) -> int:
        return int(self.amount * 100)


class ReviewDecision(BaseModel):
    decision: Literal["approve", "reject"]
    note: str = Field(default="Reviewed by operations", min_length=3, max_length=500)


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    reference: str
    source_account_id: str
    destination_account_id: str
    amount_minor: int
    currency: str
    description: str
    status: str
    risk_score: int
    risk_decision: str
    risk_reasons: list[str]
    created_at: str
