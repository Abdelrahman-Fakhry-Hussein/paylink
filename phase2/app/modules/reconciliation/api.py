"""REST endpoints of the Reconciliation module."""

from datetime import date

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session
from app.modules.reconciliation import service
from app.shared.security import require_staff

router = APIRouter(tags=["reconciliation"])


class SettlementIn(BaseModel):
    biller_code: str = Field(examples=["ELECTROCO"])
    file_date: date
    csv: str = Field(examples=["reference,amount\nPL0123456789,350.00\n"])


@router.post(
    "/admin/reconciliation", status_code=202, summary="Upload a settlement file; it is reconciled asynchronously"
)
def upload_settlement(
    body: SettlementIn, session: Session = Depends(get_session), actor: str = Depends(require_staff("admin"))
):
    report = service.submit(session, body.biller_code, body.file_date, body.csv, actor)
    return {"report_id": report.id, "status": "accepted"}


@router.get("/admin/reconciliation/{report_id}", summary="Reconciliation report with every difference (FR-26)")
def get_report(
    report_id: int, session: Session = Depends(get_session), _: str = Depends(require_staff("admin", "support"))
):
    return service.get_report(session, report_id)
