"""REST endpoints of the Accounts and Wallet module."""

from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session
from app.modules.accounts import service
from app.modules.accounts.models import User
from app.shared.money import from_piasters, to_money
from app.shared.security import require_staff

router = APIRouter(tags=["accounts"])


class RegisterIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    phone: str = Field(pattern=r"^01[0-9]{9}$", examples=["01012345678"])
    email: str | None = None


class UserOut(BaseModel):
    id: str
    name: str
    phone: str
    role: str
    verification_level: str
    blocked: bool
    blocked_until: datetime | None


class TopUpIn(BaseModel):
    amount: Decimal = Field(gt=0, examples=["500.00"])
    method: str = Field(default="card", pattern="^(card|agent_cash)$")
    agent_id: str | None = None


class VerifyIn(BaseModel):
    level: str = Field(pattern="^(basic|verified)$")


class BlockIn(BaseModel):
    reason: str = Field(min_length=3)


def _user_out(user: User) -> UserOut:
    return UserOut(**{k: getattr(user, k) for k in UserOut.model_fields})


@router.post("/customers", status_code=201, response_model=UserOut, summary="Register a customer (FR-1)")
def register_customer(body: RegisterIn, session: Session = Depends(get_session)):
    return _user_out(service.register_user(session, body.name, body.phone, body.email, "customer"))


@router.post("/agents", status_code=201, response_model=UserOut, summary="Register an agent (FR-17)")
def register_agent(body: RegisterIn, session: Session = Depends(get_session)):
    return _user_out(service.register_user(session, body.name, body.phone, body.email, "agent"))


@router.get("/customers/{user_id}", response_model=UserOut, summary="Get a customer or agent")
def get_customer(user_id: str, session: Session = Depends(get_session)):
    return _user_out(service.get_user(session, user_id))


@router.get("/customers/{user_id}/wallet", summary="Available and held balance, computed from the ledger (FR-3)")
def get_wallet(user_id: str, session: Session = Depends(get_session)):
    wallet = service.wallet_of(session, user_id)
    return {"wallet_id": wallet.id, **service.balance(session, wallet.id)}


@router.get("/customers/{user_id}/transactions", summary="Ledger entries of the wallet (FR-3, FR-5)")
def get_transactions(user_id: str, session: Session = Depends(get_session)):
    wallet = service.wallet_of(session, user_id)
    return [
        {
            "transaction_id": e.transaction_id,
            "kind": e.kind,
            "bucket": e.bucket,
            "amount": from_piasters(e.amount_piasters),
            "payment_id": e.payment_id,
            "description": e.description,
            "created_at": e.created_at,
        }
        for e in service.history(session, wallet.id)
    ]


@router.post("/customers/{user_id}/topups", status_code=201, summary="Top up the wallet by card or agent cash (FR-4)")
def top_up(user_id: str, body: TopUpIn, session: Session = Depends(get_session)):
    tx = service.top_up(session, user_id, to_money(body.amount), body.method, body.agent_id)
    wallet = service.wallet_of(session, user_id)
    return {"transaction_id": tx, **service.balance(session, wallet.id)}


@router.post("/support/customers/{user_id}/verification", response_model=UserOut, summary="Upgrade to verified (FR-2)")
def set_verification(
    user_id: str,
    body: VerifyIn,
    session: Session = Depends(get_session),
    actor: str = Depends(require_staff("support", "admin")),
):
    return _user_out(service.set_verification(session, user_id, body.level, actor))


@router.post("/support/customers/{user_id}/block", response_model=UserOut, summary="Block an account (FR-21)")
def block(
    user_id: str, body: BlockIn, session: Session = Depends(get_session), actor: str = Depends(require_staff("support"))
):
    return _user_out(service.set_blocked(session, user_id, True, actor, body.reason))


@router.post("/support/customers/{user_id}/unblock", response_model=UserOut, summary="Unblock an account (FR-21)")
def unblock(
    user_id: str, body: BlockIn, session: Session = Depends(get_session), actor: str = Depends(require_staff("support"))
):
    return _user_out(service.set_blocked(session, user_id, False, actor, body.reason))
