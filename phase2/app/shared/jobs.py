"""Scheduled work as Command objects (Command pattern).

A Command is a request turned into an object: it knows what to do (execute) and
can be saved to the scheduled_jobs table (kind + payload) to run later.
Examples: "re-query payment X in 5 minutes", "retry SMS 42 in 30 seconds".
The worker calls run_due_jobs() every second; tests call it after clock.advance().
"""

import logging
from abc import ABC, abstractmethod
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import db
from app.shared.clock import clock
from app.shared.models import ScheduledJob

log = logging.getLogger("paylink.jobs")


class Command(ABC):
    kind: str = ""

    @abstractmethod
    def execute(self, session: Session) -> None: ...

    @abstractmethod
    def to_payload(self) -> dict: ...


COMMANDS: dict[str, type[Command]] = {}


def register_command(cls: type[Command]) -> type[Command]:
    """Class decorator: lets the runner rebuild a Command from (kind, payload)."""
    COMMANDS[cls.kind] = cls
    return cls


def schedule(session: Session, command: Command, delay: timedelta) -> None:
    """Save the command. The caller commits."""
    session.add(
        ScheduledJob(kind=command.kind, payload=command.to_payload(), run_at=clock.now() + delay, status="pending")
    )


def run_due_jobs(limit: int = 50) -> int:
    """Run every pending job whose time has come. Returns how many ran."""
    with db.SessionLocal() as session:
        due = session.scalars(
            select(ScheduledJob.id)
            .where(ScheduledJob.status == "pending", ScheduledJob.run_at <= clock.now())
            .order_by(ScheduledJob.run_at)
            .limit(limit)
        ).all()
    ran = 0
    for job_id in due:
        with db.SessionLocal() as session:
            # Claim the job first, so two workers never run the same job.
            claimed = session.execute(
                update(ScheduledJob)
                .where(ScheduledJob.id == job_id, ScheduledJob.status == "pending")
                .values(status="running")
            ).rowcount
            session.commit()
            if not claimed:
                continue
            job = session.get(ScheduledJob, job_id)
            command = COMMANDS[job.kind](**job.payload)
            try:
                command.execute(session)
                status, error = "done", ""
            except Exception as exc:  # keep the worker alive, remember the error
                session.rollback()
                log.exception("job %s (%s) failed", job_id, job.kind)
                status, error = "failed", str(exc)
            session.execute(
                update(ScheduledJob).where(ScheduledJob.id == job_id).values(status=status, last_error=error)
            )
            session.commit()
            ran += 1
    return ran
