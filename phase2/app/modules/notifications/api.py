"""REST endpoints of the Notifications module."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_session
from app.modules.notifications import service

router = APIRouter(tags=["notifications"])


@router.get("/customers/{user_id}/notifications", summary="SMS and push messages sent to a user (FR-22, FR-23)")
def list_notifications(user_id: str, session: Session = Depends(get_session)):
    return [
        {
            "id": n.id,
            "channel": n.channel,
            "recipient": n.recipient,
            "message": n.message,
            "status": n.status,
            "attempts": n.attempts,
            "payment_reference": n.payment_reference,
            "created_at": n.created_at,
        }
        for n in service.for_user(session, user_id)
    ]
