"""Reconciliation module (FR-26, hard case 7).

Input: the biller's settlement CSV for one day:   reference,amount
For every line and every PayLink payment of that biller and day we decide:

  in file?  PayLink state        what we do                               issue
  yes       Completed, same amt  nothing                                  (matched, not stored)
  yes       Completed, other amt flag for support                         amount_mismatch
  yes       Unknown/SentToBiller biller has it -> complete the payment    resolved_completed
  yes       Failed/Refunded/...  money returned but biller got it -> flag settled_but_failed_in_paylink
  yes       (no such payment)    flag                                     unknown_reference
  no        Completed            flag                                     missing_in_settlement
  no        Unknown              biller never got it -> fail + refund     resolved_failed

The work runs as an event handler ("settlement.received"), so in docker compose it runs in
the worker process, not in the API request (event-driven evolution, ADR-0004).
"""

import csv
import io
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import db
from app.modules.billers.base import BillerResult, BillerStatus
from app.modules.payments.service import PaymentService
from app.modules.reconciliation.models import ReconciliationItem, ReconciliationReport
from app.shared import audit, events
from app.shared.clock import clock
from app.shared.errors import BusinessError, NotFound
from app.shared.money import to_piasters

FAILED_STATES = ("Failed", "Refunded", "Rejected", "Initiated", "FundsHeld")


def parse_settlement(raw: str) -> dict[str, int]:
    """CSV with header reference,amount -> {reference: piasters}."""
    rows = {}
    reader = csv.DictReader(io.StringIO(raw.strip()))
    if not reader.fieldnames or not {"reference", "amount"} <= set(reader.fieldnames):
        raise BusinessError("Settlement file must be CSV with columns reference,amount")
    try:
        for row in reader:
            rows[row["reference"].strip()] = to_piasters(row["amount"])
    except (KeyError, ValueError, ArithmeticError) as exc:
        raise BusinessError("Settlement file must be CSV with columns reference,amount") from exc
    return rows


def submit(session: Session, biller_code: str, file_date: date, raw: str, actor: str) -> ReconciliationReport:
    parse_settlement(raw)  # reject a broken file right away
    report = ReconciliationReport(
        biller_code=biller_code, file_date=file_date, raw_file=raw, summary={}, created_at=clock.now()
    )
    session.add(report)
    audit.record(session, actor, "settlement_received", "reconciliation", biller_code, file_date.isoformat())
    session.commit()
    events.publish("settlement.received", {"report_id": report.id})
    return report


def reconcile(session: Session, report_id: int) -> ReconciliationReport:
    report = session.get(ReconciliationReport, report_id)
    if report is None or report.status == "done":
        return report
    payments = PaymentService(session)
    settled = parse_settlement(report.raw_file)
    ours = {p.reference: p for p in payments.payments_for_day(report.biller_code, report.file_date)}
    counts: dict[str, int] = {"matched": 0}
    found: list[tuple[str, object, int | None]] = []  # (issue, payment, biller amount)

    for reference, biller_amount in settled.items():
        payment = ours.get(reference)
        if payment is None:
            found.append(("unknown_reference", reference, biller_amount))
        elif payment.state == "Completed":
            if payment.amount_piasters == biller_amount:
                counts["matched"] += 1
            else:
                found.append(("amount_mismatch", payment, biller_amount))
        elif payment.state in ("Unknown", "SentToBiller"):
            payments.apply_result(payment, BillerResult(BillerStatus.CONFIRMED, "Found in settlement file"))
            found.append(("resolved_completed", payment, biller_amount))
        else:
            found.append(("settled_but_failed_in_paylink", payment, biller_amount))

    for reference, payment in ours.items():
        if reference in settled:
            continue
        if payment.state == "Completed":
            found.append(("missing_in_settlement", payment, None))
        elif payment.state == "Unknown":
            payments.apply_result(
                payment, BillerResult(BillerStatus.REFUSED, "Not found in the biller settlement file")
            )
            found.append(("resolved_failed", payment, None))

    for issue, payment, biller_amount in found:
        counts[issue] = counts.get(issue, 0) + 1
        is_payment = not isinstance(payment, str)
        session.add(
            ReconciliationItem(
                report_id=report.id,
                reference=payment.reference if is_payment else payment,
                issue=issue,
                our_state=payment.state if is_payment else None,
                our_amount_piasters=payment.amount_piasters if is_payment else None,
                biller_amount_piasters=biller_amount,
                needs_review=not issue.startswith("resolved"),
            )
        )
    report.status = "done"
    report.summary = counts
    audit.record(session, "reconciliation", "reconciliation_done", "reconciliation", report.id, str(counts))
    session.commit()
    return report


def get_report(session: Session, report_id: int) -> dict:
    report = session.get(ReconciliationReport, report_id)
    if report is None:
        raise NotFound(f"Reconciliation report {report_id} not found")
    items = session.scalars(select(ReconciliationItem).where(ReconciliationItem.report_id == report_id))
    return {
        "id": report.id,
        "biller_code": report.biller_code,
        "file_date": report.file_date,
        "status": report.status,
        "summary": report.summary,
        "items": [
            {
                "reference": i.reference,
                "issue": i.issue,
                "our_state": i.our_state,
                "our_amount_piasters": i.our_amount_piasters,
                "biller_amount_piasters": i.biller_amount_piasters,
                "needs_review": i.needs_review,
            }
            for i in items
        ],
    }


def _on_settlement_received(payload: dict) -> None:
    with db.SessionLocal() as session:
        reconcile(session, payload["report_id"])


def register(bus) -> None:
    bus.subscribe("settlement.received", _on_settlement_received)
