"""Payment Processing module: runs the steps of section 2.2 of the brief.

    1 limits/identity -> 2 inquiry -> 3 fee -> 4 fraud checks -> 5 hold money
    -> 6 call biller -> 7 confirm (capture, fee, commission) -> 8 notify -> 9 reconciliation

Important design choices (explained in EXPLANATION.md):
- We COMMIT before calling the biller. A database transaction is never kept open
  while we wait for the network.
- Every state change goes through _transition(): the State objects decide if the
  move is legal, and an atomic "UPDATE ... WHERE state = <old state>" makes sure only
  ONE caller can make the move (two TopUpNet callbacks cannot both complete a payment).
- Notifications are not called directly: we publish an event after the commit (Observer).
"""

import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from app.config import settings
from app.modules.accounts import service as accounts
from app.modules.billers.base import BillerResult, BillerStatus
from app.modules.billers.factory import create_adapter
from app.modules.catalog import service as catalog
from app.modules.fees.strategies import FeeCalculator
from app.modules.fraud.rules import FraudContext, build_chain
from app.modules.payments.models import Payment, PaymentEvent, RefundRequest
from app.modules.payments.states import state_of
from app.shared import audit, events, jobs
from app.shared.clock import clock
from app.shared.errors import BusinessError, Conflict, NotFound
from app.shared.ids import new_reference
from app.shared.money import ZERO, from_piasters, to_money, to_piasters
from app.shared.rules import get_rules

log = logging.getLogger("paylink.payments")

# Payments in these states do not use up the daily limit.
NOT_COUNTED_STATES = ("Rejected", "Failed", "Refunded")


class ConcurrentUpdate(Conflict):
    """Another request changed this payment first (e.g. a duplicate callback)."""


@dataclass
class Quote:
    biller_code: str
    account_number: str
    customer_name: str
    amount: Decimal
    fee: Decimal
    total: Decimal


class PaymentService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.rules = get_rules(session)

    def _adapter(self, biller_code: str):
        return create_adapter(biller_code, float(self.rules["biller_timeout_seconds"]))

    # ------------------------------------------------------------------ inquiry (FR-8)

    def quote(self, biller_code: str, account_number: str, amount: Decimal | None = None) -> Quote:
        biller, service = catalog.get_active_service(self.session, biller_code)
        catalog.validate_account(service, account_number)
        adapter = self._adapter(biller.code)
        customer_name = ""
        if adapter.supports_inquiry:
            bill = adapter.inquiry(account_number)
            customer_name = bill.customer_name
            amount = bill.amount if amount is None else to_money(amount)
        elif amount is None:
            raise BusinessError(f"{biller.name} has no bill inquiry: send the amount")
        amount = to_money(amount)
        fee = FeeCalculator(self.rules).fee_for(biller.code, biller.category, amount, clock.now().date())
        return Quote(biller.code, account_number, customer_name, amount, fee, amount + fee)

    # ------------------------------------------------------------------ pay (FR-9 .. FR-13)

    def pay(
        self, payer_id: str, biller_code: str, account_number: str, amount: Decimal, idempotency_key: str | None = None
    ) -> tuple[Payment, bool]:
        """Returns (payment, replayed). replayed=True means the same idempotency key was seen before."""
        s = self.session
        if idempotency_key:
            existing = self._by_idempotency_key(payer_id, idempotency_key)
            if existing:
                return existing, True

        payer = accounts.get_user(s, payer_id)
        biller, service = catalog.get_active_service(s, biller_code)
        catalog.validate_account(service, account_number)
        amount = to_money(amount)
        if amount <= 0:
            raise BusinessError("Amount must be positive")
        calculator = FeeCalculator(self.rules)
        fee = calculator.fee_for(biller.code, biller.category, amount, clock.now().date())
        commission = calculator.commission(fee) if payer.role == "agent" else ZERO

        # Step 0: record the payment as Initiated (unique idempotency key protects against doubles)
        now = clock.now()
        payment = Payment(
            reference=new_reference(),
            payer_id=payer.id,
            biller_code=biller.code,
            service_code=service.code,
            account_number=account_number,
            amount_piasters=to_piasters(amount),
            fee_piasters=to_piasters(fee),
            total_piasters=to_piasters(amount + fee),
            commission_piasters=to_piasters(commission),
            state="Initiated",
            idempotency_key=idempotency_key,
            created_at=now,
            updated_at=now,
        )
        try:
            s.add(payment)
            s.flush()
            s.add(PaymentEvent(payment_id=payment.id, to_state="Initiated", event="created", created_at=now))
            s.commit()
        except IntegrityError:
            # Two identical requests arrived together: the database let only one in.
            s.rollback()
            existing = self._by_idempotency_key(payer_id, idempotency_key) if idempotency_key else None
            if existing:
                return existing, True
            raise

        # Step 4: fraud checks (Chain of Responsibility)
        decision = build_chain().check(self._fraud_context(payer, payment, service))
        if not decision.ok:
            if decision.block_minutes:
                accounts.block_temporarily(s, payer, decision.block_minutes, decision.reason)
            self._reject(payment, decision.reason)
            return payment, False

        # Step 5: hold the money (atomic, can never go negative)
        wallet = accounts.wallet_of(s, payer.id)
        try:
            accounts.post_transaction(
                s,
                "hold",
                [(wallet.id, "available", -payment.total_piasters), (wallet.id, "held", payment.total_piasters)],
                payment.id,
                f"hold for {payment.reference}",
            )
            self._transition(payment, "funds_held")
            audit.record(s, payer.id, "funds_held", "payment", payment.reference, f"{amount + fee} EGP")
            s.commit()
        except accounts.InsufficientFunds:
            s.rollback()
            self._reject(payment, "Insufficient wallet balance")
            return payment, False

        # Step 6: call the biller (after the commit, outside any transaction)
        self._transition(payment, "sent_to_biller")
        s.commit()
        callback_url = f"{settings.public_base_url}/callbacks/topupnet"
        result = self._adapter(biller.code).pay(payment.reference, account_number, amount, callback_url)

        # Step 7: act on the answer
        self.apply_result(payment, result)
        return payment, False

    def _fraud_context(self, payer, payment: Payment, service) -> FraudContext:
        s = self.session
        now = clock.now()
        start_of_day = datetime.combine(now.date(), time.min)
        today_total = s.scalar(
            select(func.coalesce(func.sum(Payment.amount_piasters), 0)).where(
                Payment.payer_id == payer.id,
                Payment.id != payment.id,
                Payment.created_at >= start_of_day,
                Payment.state.not_in(NOT_COUNTED_STATES),
            )
        )
        window = timedelta(seconds=self.rules["velocity"]["window_seconds"])
        recent_count = s.scalar(
            select(func.count())
            .select_from(Payment)
            .where(Payment.payer_id == payer.id, Payment.id != payment.id, Payment.created_at >= now - window)
        )
        return FraudContext(
            amount=from_piasters(payment.amount_piasters),
            verification_level=payer.verification_level,
            blocked=accounts.is_blocked(payer),
            today_total=from_piasters(int(today_total)),
            recent_count=int(recent_count),
            service_min=from_piasters(service.min_piasters),
            service_max=from_piasters(service.max_piasters),
            rules=self.rules,
            now=now,
        )

    # ------------------------------------------------------------------ results from billers

    def apply_result(self, payment: Payment, result: BillerResult) -> None:
        if result.status == BillerStatus.CONFIRMED:
            self._complete(payment, result)
        elif result.status == BillerStatus.REFUSED:
            self._fail(payment, result.message)
        elif result.status == BillerStatus.UNKNOWN:
            self._mark_unknown(payment, result.message)
        else:  # ACCEPTED: TopUpNet will call us back
            payment.biller_reference = result.biller_reference
            audit.record(self.session, "system", "biller_accepted", "payment", payment.reference, result.message)
            self.session.commit()

    def _complete(self, payment: Payment, result: BillerResult) -> None:
        """Turn the hold into a final charge; credit fee income and agent commission."""
        s = self.session
        self._transition(payment, "biller_confirmed", result.message)
        if result.biller_reference:
            payment.biller_reference = result.biller_reference
        payer_wallet = accounts.wallet_of(s, payment.payer_id)
        fees = accounts.system_wallet(s, "PAYLINK_FEES")
        clearing = accounts.system_wallet(s, "BILLER_CLEARING")
        accounts.post_transaction(
            s,
            "capture",
            [
                (payer_wallet.id, "held", -payment.total_piasters),
                (clearing.id, "available", payment.amount_piasters),
                (fees.id, "available", payment.fee_piasters - payment.commission_piasters),
                (payer_wallet.id, "available", payment.commission_piasters),  # agent commission, 0 for customers
            ],
            payment.id,
            f"payment {payment.reference} completed",
        )
        audit.record(s, "system", "payment_completed", "payment", payment.reference, result.message)
        s.commit()
        events.publish("payment.completed", self._event_payload(payment))

    def _fail(self, payment: Payment, reason: str) -> None:
        """Biller refused: Failed, release the hold, then Refunded (one transaction)."""
        s = self.session
        self._transition(payment, "biller_refused", reason)
        payment.failure_reason = reason
        wallet = accounts.wallet_of(s, payment.payer_id)
        accounts.post_transaction(
            s,
            "release",
            [(wallet.id, "held", -payment.total_piasters), (wallet.id, "available", payment.total_piasters)],
            payment.id,
            f"release hold of {payment.reference}",
        )
        self._transition(payment, "hold_released")
        audit.record(s, "system", "payment_failed_refunded", "payment", payment.reference, reason)
        s.commit()
        events.publish("payment.failed", self._event_payload(payment))

    def _mark_unknown(self, payment: Payment, reason: str) -> None:
        """No clear answer: keep the money held and plan the re-queries (Command pattern)."""
        from app.modules.payments.commands import RequeryPaymentCommand

        s = self.session
        self._transition(payment, "timeout", reason)
        first_delay = self.rules["requery_delays_minutes"][0]
        jobs.schedule(s, RequeryPaymentCommand(payment.id, 1), timedelta(minutes=first_delay))
        audit.record(s, "system", "payment_unknown", "payment", payment.reference, reason)
        s.commit()
        events.publish("payment.processing", self._event_payload(payment))

    def requery(self, payment_id: str, attempt: int) -> None:
        """Ask the biller again about an Unknown payment. Called by RequeryPaymentCommand."""
        from app.modules.payments.commands import RequeryPaymentCommand

        s = self.session
        payment = s.get(Payment, payment_id)
        if payment is None or payment.state != "Unknown":
            return  # already decided by a callback or by reconciliation
        result = self._adapter(payment.biller_code).status(payment.reference)
        payment.requery_attempts = attempt
        if result.status in (BillerStatus.CONFIRMED, BillerStatus.REFUSED):
            self.apply_result(payment, result)
            return
        delays = self.rules["requery_delays_minutes"]  # minutes after becoming Unknown: 1, 5, 15
        if attempt < len(delays):
            gap = delays[attempt] - delays[attempt - 1]
            jobs.schedule(s, RequeryPaymentCommand(payment.id, attempt + 1), timedelta(minutes=gap))
        else:
            audit.record(s, "system", "requery_exhausted", "payment", payment.reference, "waiting for reconciliation")
        s.commit()

    def handle_callback(self, reference: str, status: str, message: str = "") -> bool:
        """TopUpNet callback (FR-14). Returns False when the callback is a duplicate and was ignored."""
        s = self.session
        payment = self.get_by_reference(reference)
        if state_of(payment.state).final or payment.state == "Failed":
            self._log_duplicate(payment, status)
            return False
        result = BillerResult(
            BillerStatus.CONFIRMED if status == "success" else BillerStatus.REFUSED,
            message or f"TopUpNet reported {status}",
        )
        try:
            self.apply_result(payment, result)
        except Conflict:  # another callback for the same payment won the race
            s.rollback()
            self._log_duplicate(payment, status)
            return False
        return True

    def _log_duplicate(self, payment: Payment, status: str) -> None:
        log.info("duplicate callback for %s ignored", payment.reference)
        audit.record(
            self.session,
            "topupnet",
            "duplicate_callback_ignored",
            "payment",
            payment.reference,
            f"payment already {payment.state}; callback said {status}",
        )
        self.session.commit()

    # ------------------------------------------------------------------ helpers

    def _transition(self, payment: Payment, event: str, reason: str = "") -> None:
        old = payment.state
        new = state_of(old).next_state(event).name  # raises InvalidTransition if not allowed
        now = clock.now()
        changed = self.session.execute(
            update(Payment)
            .where(Payment.id == payment.id, Payment.state == old)
            .values(state=new, updated_at=now)
            .execution_options(synchronize_session=False)
        ).rowcount
        if changed != 1:
            raise ConcurrentUpdate(f"Payment {payment.reference} was changed by another request")
        set_committed_value(payment, "state", new)
        self.session.add(
            PaymentEvent(
                payment_id=payment.id, from_state=old, to_state=new, event=event, reason=reason, created_at=now
            )
        )

    def _reject(self, payment: Payment, reason: str) -> None:
        self._transition(payment, "rejected", reason)
        payment.failure_reason = reason
        audit.record(self.session, "fraud-checks", "payment_rejected", "payment", payment.reference, reason)
        self.session.commit()

    def _by_idempotency_key(self, payer_id: str, key: str) -> Payment | None:
        return self.session.scalar(select(Payment).where(Payment.payer_id == payer_id, Payment.idempotency_key == key))

    @staticmethod
    def _event_payload(payment: Payment) -> dict:
        return {
            "payment_id": payment.id,
            "reference": payment.reference,
            "payer_id": payment.payer_id,
            "biller_code": payment.biller_code,
            "total": str(from_piasters(payment.total_piasters)),
            "reason": payment.failure_reason or "",
        }

    def get_by_reference(self, reference: str) -> Payment:
        payment = self.session.scalar(select(Payment).where(Payment.reference == reference))
        if payment is None:
            raise NotFound(f"Payment {reference} not found")
        return payment

    def history(self, reference: str) -> dict:
        """FR-20: a payment with every state change."""
        payment = self.get_by_reference(reference)
        rows = self.session.scalars(
            select(PaymentEvent).where(PaymentEvent.payment_id == payment.id).order_by(PaymentEvent.id)
        )
        return {
            **payment_to_dict(payment),
            "payer_id": payment.payer_id,
            "history": [
                {"from": e.from_state, "to": e.to_state, "event": e.event, "reason": e.reason, "at": e.created_at}
                for e in rows
            ],
        }

    def payments_for_day(self, biller_code: str, day: date) -> list[Payment]:
        start = datetime.combine(day, time.min)
        return list(
            self.session.scalars(
                select(Payment).where(
                    Payment.biller_code == biller_code,
                    Payment.created_at >= start,
                    Payment.created_at < start + timedelta(days=1),
                )
            )
        )

    # ------------------------------------------------------------------ refunds of completed payments (FR-27)

    def request_refund(self, reference: str, user_id: str, reason: str) -> RefundRequest:
        s = self.session
        payment = self.get_by_reference(reference)
        if payment.payer_id != user_id:
            raise NotFound(f"Payment {reference} not found")
        if payment.state != "Completed":
            raise BusinessError("Only a completed payment can be refunded")
        pending = s.scalar(
            select(RefundRequest).where(RefundRequest.payment_id == payment.id, RefundRequest.status == "pending")
        )
        if pending:
            raise Conflict("A refund request for this payment is already waiting")
        request = RefundRequest(payment_id=payment.id, reason=reason, created_at=clock.now())
        s.add(request)
        audit.record(s, user_id, "refund_requested", "payment", reference, reason)
        s.commit()
        return request

    def decide_refund(self, request_id: int, approve: bool, actor: str) -> RefundRequest:
        s = self.session
        request = s.get(RefundRequest, request_id)
        if request is None:
            raise NotFound(f"Refund request {request_id} not found")
        if request.status != "pending":
            raise Conflict(f"Refund request {request_id} is already {request.status}")
        payment = s.get(Payment, request.payment_id)
        if approve:
            payer_wallet = accounts.wallet_of(s, payment.payer_id)
            fees = accounts.system_wallet(s, "PAYLINK_FEES")
            clearing = accounts.system_wallet(s, "BILLER_CLEARING")
            try:
                # The exact opposite of the capture, but the money goes back to AVAILABLE.
                accounts.post_transaction(
                    s,
                    "refund",
                    [
                        (payer_wallet.id, "available", payment.total_piasters - payment.commission_piasters),
                        (clearing.id, "available", -payment.amount_piasters),
                        (fees.id, "available", -(payment.fee_piasters - payment.commission_piasters)),
                    ],
                    payment.id,
                    f"refund of {payment.reference}",
                )
            except accounts.InsufficientFunds:
                s.rollback()
                raise BusinessError("Refund cannot be paid: not enough money in the clearing or fee wallet") from None
        request.status = "approved" if approve else "rejected"
        request.decided_by = actor
        audit.record(s, actor, f"refund_{request.status}", "payment", payment.reference, request.reason)
        s.commit()
        return request

    # ------------------------------------------------------------------ admin report (FR-28)

    def daily_totals(self, day: date) -> dict:
        start = datetime.combine(day, time.min)
        rows = self.session.execute(
            select(
                Payment.biller_code,
                Payment.state,
                func.count(),
                func.coalesce(func.sum(Payment.amount_piasters), 0),
                func.coalesce(func.sum(Payment.fee_piasters - Payment.commission_piasters), 0),
                func.coalesce(func.sum(Payment.commission_piasters), 0),
            )
            .where(Payment.created_at >= start, Payment.created_at < start + timedelta(days=1))
            .group_by(Payment.biller_code, Payment.state)
        ).all()
        report = {
            "date": day.isoformat(),
            "payments_by_state": {},
            "paid_amount": ZERO,
            "fees_earned": ZERO,
            "commissions_paid": ZERO,
            "failures_per_biller": {},
        }
        for biller_code, state, count, amount, fee_net, commission in rows:
            report["payments_by_state"][state] = report["payments_by_state"].get(state, 0) + count
            if state == "Completed":
                report["paid_amount"] += from_piasters(int(amount))
                report["fees_earned"] += from_piasters(int(fee_net))
                report["commissions_paid"] += from_piasters(int(commission))
            if state in ("Failed", "Refunded"):
                report["failures_per_biller"][biller_code] = report["failures_per_biller"].get(biller_code, 0) + count
        return report


def payment_to_dict(payment: Payment) -> dict:
    state = state_of(payment.state)
    message = state.customer_message
    if payment.failure_reason and payment.state in ("Rejected", "Failed", "Refunded"):
        message += f" Reason: {payment.failure_reason}."
    return {
        "reference": payment.reference,
        "state": payment.state,
        "biller_code": payment.biller_code,
        "account_number": payment.account_number,
        "amount": from_piasters(payment.amount_piasters),
        "fee": from_piasters(payment.fee_piasters),
        "total": from_piasters(payment.total_piasters),
        "commission": from_piasters(payment.commission_piasters),
        "failure_reason": payment.failure_reason,
        "biller_reference": payment.biller_reference,
        "message": message,
        "created_at": payment.created_at,
        "updated_at": payment.updated_at,
    }
