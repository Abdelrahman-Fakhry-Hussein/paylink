"""Reconciliation tables: one report per settlement file, one item per difference."""

from datetime import date, datetime

from sqlalchemy import JSON, BigInteger, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.shared.clock import clock


class ReconciliationReport(Base):
    __tablename__ = "reconciliation_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    biller_code: Mapped[str] = mapped_column(String(32))
    file_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | done
    raw_file: Mapped[str] = mapped_column(Text)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class ReconciliationItem(Base):
    __tablename__ = "reconciliation_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("reconciliation_reports.id"), index=True)
    reference: Mapped[str] = mapped_column(String(20))
    issue: Mapped[str] = mapped_column(String(40))
    our_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    our_amount_piasters: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    biller_amount_piasters: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    needs_review: Mapped[bool] = mapped_column(default=True)
