"""Payment Processing tables: payments, their state history, refund requests."""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.shared.clock import clock
from app.shared.ids import new_id


class Payment(Base):
    __tablename__ = "payments"
    # Idempotency (FR-10): the database itself refuses a second payment with the same key.
    __table_args__ = (UniqueConstraint("payer_id", "idempotency_key", name="uq_payment_idempotency"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    reference: Mapped[str] = mapped_column(String(20), unique=True)
    payer_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    biller_code: Mapped[str] = mapped_column(String(32), index=True)
    service_code: Mapped[str] = mapped_column(String(32))
    account_number: Mapped[str] = mapped_column(String(32))
    amount_piasters: Mapped[int] = mapped_column(BigInteger)
    fee_piasters: Mapped[int] = mapped_column(BigInteger)
    total_piasters: Mapped[int] = mapped_column(BigInteger)
    commission_piasters: Mapped[int] = mapped_column(BigInteger, default=0)
    state: Mapped[str] = mapped_column(String(16), index=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    biller_reference: Mapped[str | None] = mapped_column(String(64), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    requery_attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class PaymentEvent(Base):
    """One row per state change: the full history support sees (FR-20)."""

    __tablename__ = "payment_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    payment_id: Mapped[str] = mapped_column(ForeignKey("payments.id"), index=True)
    from_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    to_state: Mapped[str] = mapped_column(String(16))
    event: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class RefundRequest(Base):
    """FR-27: refund of a COMPLETED payment, approved by support."""

    __tablename__ = "refund_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    payment_id: Mapped[str] = mapped_column(ForeignKey("payments.id"), index=True)
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | approved | rejected
    decided_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)
