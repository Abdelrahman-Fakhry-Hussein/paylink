"""Accounts and Wallet module: public functions used by the API and by other modules.

The most important function is post_transaction(): EVERY money movement
(top-up, hold, release, capture, refund) goes through it, so:
  1. every movement creates ledger entries (FR-5),
  2. the entries of one movement always add up to zero (money is never created or lost),
  3. a wallet can never go below zero, even when two payments arrive at the same moment.
"""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.modules.accounts.models import LedgerEntry, User, Wallet
from app.shared import audit
from app.shared.clock import clock
from app.shared.errors import BusinessError, NotFound
from app.shared.ids import new_id
from app.shared.money import from_piasters, to_piasters

SYSTEM_WALLETS = ("EXTERNAL", "PAYLINK_FEES", "BILLER_CLEARING")


class InsufficientFunds(BusinessError):
    pass


# ---------- users ----------


def register_user(session: Session, name: str, phone: str, email: str | None = None, role: str = "customer") -> User:
    if session.scalar(select(User).where(User.phone == phone)):
        raise BusinessError(f"Phone {phone} is already registered")
    user = User(name=name, phone=phone, email=email, role=role)
    session.add(user)
    session.flush()
    session.add(Wallet(owner_id=user.id))
    audit.record(session, user.id, f"{role}_registered", "user", user.id)
    session.commit()
    return user


def get_user(session: Session, user_id: str) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise NotFound(f"User {user_id} not found")
    return user


def set_verification(session: Session, user_id: str, level: str, actor: str) -> User:
    if level not in ("basic", "verified"):
        raise BusinessError("level must be 'basic' or 'verified'")
    user = get_user(session, user_id)
    user.verification_level = level
    audit.record(session, actor, "verification_changed", "user", user_id, level)
    session.commit()
    return user


def set_blocked(session: Session, user_id: str, blocked: bool, actor: str, reason: str) -> User:
    user = get_user(session, user_id)
    user.blocked = blocked
    if not blocked:
        user.blocked_until = None
    audit.record(session, actor, "account_blocked" if blocked else "account_unblocked", "user", user_id, reason)
    session.commit()
    return user


def block_temporarily(session: Session, user: User, minutes: int, reason: str) -> None:
    """Velocity rule: block for N minutes. Caller commits."""
    user.blocked_until = clock.now() + timedelta(minutes=minutes)
    audit.record(session, "fraud-checks", "account_blocked", "user", user.id, reason)


def is_blocked(user: User) -> bool:
    return user.blocked or (user.blocked_until is not None and user.blocked_until > clock.now())


# ---------- wallets ----------


def wallet_of(session: Session, user_id: str) -> Wallet:
    wallet = session.scalar(select(Wallet).where(Wallet.owner_id == user_id))
    if wallet is None:
        raise NotFound(f"Wallet of user {user_id} not found")
    return wallet


def system_wallet(session: Session, code: str) -> Wallet:
    wallet = session.scalar(select(Wallet).where(Wallet.code == code))
    if wallet is None:
        raise NotFound(f"System wallet {code} not found (run the seed)")
    return wallet


def balance(session: Session, wallet_id: str) -> dict[str, Decimal]:
    """Balance computed from the ledger (the source of truth), not from the wallet columns."""
    rows = session.execute(
        select(LedgerEntry.bucket, func.coalesce(func.sum(LedgerEntry.amount_piasters), 0))
        .where(LedgerEntry.wallet_id == wallet_id)
        .group_by(LedgerEntry.bucket)
    ).all()
    sums = {bucket: int(total) for bucket, total in rows}
    return {"available": from_piasters(sums.get("available", 0)), "held": from_piasters(sums.get("held", 0))}


def history(session: Session, wallet_id: str, limit: int = 100) -> list[LedgerEntry]:
    return list(
        session.scalars(
            select(LedgerEntry).where(LedgerEntry.wallet_id == wallet_id).order_by(LedgerEntry.id.desc()).limit(limit)
        )
    )


def post_transaction(
    session: Session,
    kind: str,
    entries: list[tuple[str, str, int]],
    payment_id: str | None = None,
    description: str = "",
) -> str:
    """Move money. entries = [(wallet_id, "available"|"held", piasters), ...], must add up to 0.

    Each customer/agent wallet is changed with ONE atomic SQL statement:
        UPDATE wallets SET available = available - 35250
        WHERE id = :id AND code IS NULL AND available - 35250 >= 0
    If the database answers "0 rows changed", there was not enough money: we raise
    InsufficientFunds and the caller rolls back the whole transaction. Two payments
    racing for the same money cannot both pass, because the database serialises the updates.

    System wallets (EXTERNAL, PAYLINK_FEES, BILLER_CLEARING) get ledger entries only.
    Every payment touches them, so updating their row would make ALL payments wait for
    one row lock (measured: about 40 payments/s). Their balance is read from the ledger.
    The caller commits.
    """
    entries = [entry for entry in entries if entry[2] != 0]
    if sum(amount for _, _, amount in entries) != 0:
        raise ValueError("ledger entries of one transaction must add up to zero")
    transaction_id = new_id()
    for wallet_id, bucket, amount in entries:
        column = Wallet.available_piasters if bucket == "available" else Wallet.held_piasters
        statement = update(Wallet).where(Wallet.id == wallet_id, Wallet.code.is_(None))
        if amount < 0:
            statement = statement.where(column + amount >= 0)
        changed = session.execute(
            statement.values({column: column + amount}).execution_options(synchronize_session=False)
        ).rowcount
        if changed != 1 and session.scalar(select(Wallet.code).where(Wallet.id == wallet_id)) is None:
            raise InsufficientFunds("Insufficient wallet balance")
        session.add(
            LedgerEntry(
                transaction_id=transaction_id,
                wallet_id=wallet_id,
                bucket=bucket,
                amount_piasters=amount,
                kind=kind,
                payment_id=payment_id,
                description=description,
                created_at=clock.now(),
            )
        )
    return transaction_id


def top_up(session: Session, user_id: str, amount: Decimal, method: str, agent_id: str | None = None) -> str:
    """FR-4. method 'card' = money comes from outside; 'agent_cash' = the agent's float pays it."""
    if amount <= 0:
        raise BusinessError("Top-up amount must be positive")
    target = wallet_of(session, user_id)
    if method == "card":
        source = system_wallet(session, "EXTERNAL")
    elif method == "agent_cash":
        if not agent_id or get_user(session, agent_id).role != "agent":
            raise BusinessError("agent_cash top-up needs a valid agent_id")
        source = wallet_of(session, agent_id)
    else:
        raise BusinessError("method must be 'card' or 'agent_cash'")
    piasters = to_piasters(amount)
    try:
        tx = post_transaction(
            session,
            "topup",
            [(source.id, "available", -piasters), (target.id, "available", piasters)],
            description=f"top-up by {method}",
        )
        audit.record(session, agent_id or user_id, "wallet_topup", "wallet", target.id, f"{amount} EGP by {method}")
        session.commit()
    except Exception:
        session.rollback()
        raise
    return tx
