"""REST endpoints of the Payment Processing module."""

import secrets
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_session
from app.modules.payments.service import PaymentService, payment_to_dict
from app.shared.security import require_staff

router = APIRouter(tags=["payments"])


class InquiryIn(BaseModel):
    biller_code: str = Field(examples=["ELECTROCO"])
    account_number: str = Field(examples=["12345678"])
    amount: Decimal | None = Field(default=None, description="Needed only for billers without inquiry (TopUpNet)")


class PayIn(BaseModel):
    payer_id: str
    biller_code: str = Field(examples=["ELECTROCO"])
    account_number: str = Field(examples=["12345678"])
    amount: Decimal = Field(gt=0, examples=["350.00"])


class CallbackIn(BaseModel):
    ref: str
    status: str = Field(pattern="^(success|failed)$")
    txn_id: str | None = None
    message: str = ""


class RefundRequestIn(BaseModel):
    user_id: str
    reason: str = Field(min_length=3)


class DecisionIn(BaseModel):
    approve: bool


@router.post("/inquiries", summary="Bill inquiry: amount, fee and total before paying (FR-8)")
def inquiry(body: InquiryIn, session: Session = Depends(get_session)):
    quote = PaymentService(session).quote(body.biller_code, body.account_number, body.amount)
    return quote.__dict__


@router.post("/payments", status_code=201, summary="Pay a bill from the wallet (FR-9, FR-10)")
def pay(
    body: PayIn,
    response: Response,
    session: Session = Depends(get_session),
    idempotency_key: str | None = Header(default=None, max_length=64),
):
    """Send the same Idempotency-Key header again and you get the first result back (hard case 1)."""
    payment, replayed = PaymentService(session).pay(
        body.payer_id, body.biller_code, body.account_number, body.amount, idempotency_key
    )
    if replayed:
        response.status_code = 200
        response.headers["Idempotent-Replay"] = "true"
    return payment_to_dict(payment)


@router.get("/payments/{reference}", summary="Payment status for the customer")
def get_payment(reference: str, session: Session = Depends(get_session)):
    return payment_to_dict(PaymentService(session).get_by_reference(reference))


@router.post("/callbacks/topupnet", summary="Asynchronous result from TopUpNet (FR-14)")
def topupnet_callback(
    body: CallbackIn, session: Session = Depends(get_session), x_callback_token: str = Header(default="")
):
    if not secrets.compare_digest(x_callback_token, settings.topupnet_callback_token):
        raise HTTPException(status_code=401, detail="Bad callback token")
    processed = PaymentService(session).handle_callback(body.ref, body.status, body.message)
    return {"processed": processed}


@router.post(
    "/payments/{reference}/refund-requests", status_code=201, summary="Ask a refund of a completed payment (FR-27)"
)
def request_refund(reference: str, body: RefundRequestIn, session: Session = Depends(get_session)):
    request = PaymentService(session).request_refund(reference, body.user_id, body.reason)
    return {"id": request.id, "status": request.status}


@router.get("/support/payments/{reference}", summary="Payment with its full history (FR-20)")
def support_payment(
    reference: str, session: Session = Depends(get_session), _: str = Depends(require_staff("support"))
):
    return PaymentService(session).history(reference)


@router.post("/support/refund-requests/{request_id}/decision", summary="Approve or reject a refund (FR-27)")
def decide_refund(
    request_id: int,
    body: DecisionIn,
    session: Session = Depends(get_session),
    actor: str = Depends(require_staff("support")),
):
    request = PaymentService(session).decide_refund(request_id, body.approve, actor)
    return {"id": request.id, "status": request.status}
