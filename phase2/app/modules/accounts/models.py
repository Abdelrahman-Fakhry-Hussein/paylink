"""Accounts and Wallet tables: users, wallets, ledger entries."""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.shared.clock import clock
from app.shared.ids import new_id


class User(Base):
    """A customer or an agent (a shop with a PayLink terminal)."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(100))
    phone: Mapped[str] = mapped_column(String(20), unique=True)
    email: Mapped[str | None] = mapped_column(String(120), nullable=True)
    role: Mapped[str] = mapped_column(String(16), default="customer")  # customer | agent
    verification_level: Mapped[str] = mapped_column(String(16), default="basic")  # basic | verified
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)  # blocked by support
    blocked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # velocity block
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class Wallet(Base):
    """Money of one user, or a system wallet (code = EXTERNAL, PAYLINK_FEES, BILLER_CLEARING).

    For customer and agent wallets the two balance columns are a fast copy of the ledger,
    used for the atomic "enough money?" check. The CHECK constraints make a negative balance
    impossible even if the code had a bug. System wallets keep their columns at 0: their
    balance is only the sum of their ledger entries (see post_transaction).
    """

    __tablename__ = "wallets"
    __table_args__ = (
        CheckConstraint("available_piasters >= 0 OR code = 'EXTERNAL'", name="ck_wallet_available_not_negative"),
        CheckConstraint("held_piasters >= 0", name="ck_wallet_held_not_negative"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), unique=True, nullable=True)
    code: Mapped[str | None] = mapped_column(String(32), unique=True, nullable=True)
    available_piasters: Mapped[int] = mapped_column(BigInteger, default=0)
    held_piasters: Mapped[int] = mapped_column(BigInteger, default=0)


class LedgerEntry(Base):
    """One line of a money movement. All lines of one transaction_id add up to zero."""

    __tablename__ = "ledger_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transaction_id: Mapped[str] = mapped_column(String(32), index=True)
    wallet_id: Mapped[str] = mapped_column(ForeignKey("wallets.id"), index=True)
    bucket: Mapped[str] = mapped_column(String(10))  # available | held
    amount_piasters: Mapped[int] = mapped_column(BigInteger)  # + money in, - money out
    kind: Mapped[str] = mapped_column(String(16))  # topup|hold|release|capture|refund
    payment_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    description: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)
