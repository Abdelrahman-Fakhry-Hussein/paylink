"""Audit log helper (FR-25: every money movement and admin action is recorded)."""

from sqlalchemy.orm import Session

from app.shared.clock import clock
from app.shared.models import AuditLog


def record(session: Session, actor: str, action: str, entity: str, entity_id: object, reason: str = "") -> None:
    """Add an audit row. The CALLER commits, so the audit row and the change succeed or fail together."""
    session.add(
        AuditLog(
            actor=actor,
            action=action,
            entity=entity,
            entity_id=str(entity_id),
            reason=reason,
            created_at=clock.now(),
        )
    )
