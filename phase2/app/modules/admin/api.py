"""Admin endpoints: runtime settings (FR-24), audit log (FR-25), daily totals (FR-28)."""

from datetime import date

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.modules.payments.service import PaymentService
from app.shared.clock import clock
from app.shared.models import AuditLog
from app.shared.rules import get_rules, set_rule
from app.shared.security import require_staff

router = APIRouter(prefix="/admin", tags=["admin"])


class SettingIn(BaseModel):
    value: object


@router.get("/settings", summary="Current business rules (file defaults + admin overrides)")
def list_settings(session: Session = Depends(get_session), _: str = Depends(require_staff("admin"))):
    return get_rules(session)


@router.put("/settings/{key}", summary="Change a fee or limit without redeploying (FR-24)")
def update_setting(
    key: str, body: SettingIn, session: Session = Depends(get_session), actor: str = Depends(require_staff("admin"))
):
    set_rule(session, key, body.value, actor)
    return {key: get_rules(session)[key]}


@router.get("/audit-log", summary="Audit records: who, when, why (FR-25)")
def audit_log(
    entity_id: str | None = None,
    limit: int = Query(default=100, le=1000),
    session: Session = Depends(get_session),
    _: str = Depends(require_staff("admin", "support")),
):
    query = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if entity_id:
        query = query.where(AuditLog.entity_id == entity_id)
    return [
        {
            "id": a.id,
            "actor": a.actor,
            "action": a.action,
            "entity": a.entity,
            "entity_id": a.entity_id,
            "reason": a.reason,
            "created_at": a.created_at,
        }
        for a in session.scalars(query)
    ]


@router.get("/reports/daily", summary="Daily totals: payments, fees, commissions, failures per biller (FR-28)")
def daily_report(
    day: date | None = None, session: Session = Depends(get_session), _: str = Depends(require_staff("admin"))
):
    return PaymentService(session).daily_totals(day or clock.now().date())
