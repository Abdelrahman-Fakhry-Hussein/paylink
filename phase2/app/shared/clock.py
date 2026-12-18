"""One place that answers "what time is it now?".

Tests move time forward (velocity rule, retries after 1/5/15 minutes)
without sleeping, by calling clock.advance(minutes=5).
All times are UTC without timezone info.
"""

from datetime import UTC, datetime, timedelta


class Clock:
    def __init__(self) -> None:
        self.offset = timedelta(0)

    def now(self) -> datetime:
        return datetime.now(UTC).replace(tzinfo=None) + self.offset

    def advance(self, **kwargs: float) -> None:
        self.offset += timedelta(**kwargs)

    def reset(self) -> None:
        self.offset = timedelta(0)


clock = Clock()
