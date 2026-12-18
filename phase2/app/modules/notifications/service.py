"""Notifications module: templates, sending with retry (FR-22, FR-23).

It reacts to payment events (Observer). It never imports the Payment module:
everything it needs (reference, total, reason) is inside the event payload.
"""

from dataclasses import asdict, dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import db
from app.modules.accounts.models import User
from app.modules.notifications.channels import CHANNELS, ChannelError
from app.modules.notifications.models import Notification
from app.shared import jobs
from app.shared.clock import clock
from app.shared.jobs import Command, register_command
from app.shared.rules import get_rules

TEMPLATES = {
    "payment.completed": "PayLink: payment {reference} to {biller_code} is complete. Total paid {total} EGP.",
    "payment.failed": "PayLink: payment {reference} to {biller_code} failed: {reason}. "
    "{total} EGP is back in your wallet.",
    "payment.processing": "PayLink: payment {reference} to {biller_code} is being processed. "
    "Your money is held safely.",
}


def notify(session: Session, user: User, event_name: str, data: dict, channels=("sms", "push")) -> list[Notification]:
    message = TEMPLATES[event_name].format(**data)
    created = []
    for channel in channels:
        recipient = user.email if channel == "email" else user.phone
        if not recipient:
            continue
        notification = Notification(
            user_id=user.id,
            payment_reference=data.get("reference"),
            channel=channel,
            recipient=recipient,
            message=message,
            created_at=clock.now(),
        )
        session.add(notification)
        session.flush()
        deliver(session, notification)
        created.append(notification)
    session.commit()
    return created


def deliver(session: Session, notification: Notification) -> None:
    """One attempt. On failure, schedule a retry; after 3 retries mark it undelivered. Caller commits."""
    rules = get_rules(session)["notification"]
    notification.attempts += 1
    try:
        CHANNELS[notification.channel].send(notification.recipient, notification.message)
        notification.status = "sent"
    except ChannelError as exc:
        notification.last_error = str(exc)
        retries_done = notification.attempts - 1
        if retries_done < rules["max_retries"]:
            jobs.schedule(
                session, RetryNotificationCommand(notification.id), timedelta(seconds=rules["retry_delay_seconds"])
            )
        else:
            notification.status = "undelivered"


@register_command
@dataclass
class RetryNotificationCommand(Command):
    notification_id: int
    kind = "retry_notification"

    def execute(self, session: Session) -> None:
        notification = session.get(Notification, self.notification_id)
        if notification and notification.status == "pending":
            deliver(session, notification)
            session.commit()

    def to_payload(self) -> dict:
        return asdict(self)


def for_user(session: Session, user_id: str) -> list[Notification]:
    return list(session.scalars(select(Notification).where(Notification.user_id == user_id).order_by(Notification.id)))


# ---------- Observer: event handlers ----------


def _handler(event_name: str):
    def handle(payload: dict) -> None:
        with db.SessionLocal() as session:
            user = session.get(User, payload["payer_id"])
            if user is not None:
                notify(session, user, event_name, payload)

    handle.__name__ = f"notify_{event_name.replace('.', '_')}"
    return handle


def register(bus) -> None:
    for event_name in TEMPLATES:
        bus.subscribe(event_name, _handler(event_name))
