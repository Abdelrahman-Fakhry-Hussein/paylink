"""Commands of the Payment module (Command pattern, see app/shared/jobs.py)."""

from dataclasses import asdict, dataclass

from sqlalchemy.orm import Session

from app.shared.jobs import Command, register_command


@register_command
@dataclass
class RequeryPaymentCommand(Command):
    """Ask the biller again what happened to an Unknown payment (after 1, 5, 15 minutes)."""

    payment_id: str
    attempt: int
    kind = "requery_payment"

    def execute(self, session: Session) -> None:
        from app.modules.payments.service import PaymentService

        PaymentService(session).requery(self.payment_id, self.attempt)

    def to_payload(self) -> dict:
        return asdict(self)
