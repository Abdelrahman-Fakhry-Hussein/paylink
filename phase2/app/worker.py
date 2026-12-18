"""The worker process: handles events from Redis and runs scheduled jobs.

    python -m app.worker

- events: notifications (SMS/push) and reconciliation run here, not in the API
- jobs:   re-query Unknown payments, retry failed SMS
"""

import logging
import time

import app.models  # noqa: F401
from app import db
from app.shared.events import RedisEventBus
from app.shared.jobs import run_due_jobs
from app.wiring import build_bus

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("paylink.worker")


def main() -> None:
    db.init_db()
    bus = build_bus()
    log.info("worker started (bus=%s)", type(bus).__name__)
    while True:
        try:
            if isinstance(bus, RedisEventBus):
                bus.consume_once(timeout=1)
            else:
                time.sleep(1)
            run_due_jobs()
        except Exception:
            log.exception("worker loop error, retrying in 2 s")
            time.sleep(2)


if __name__ == "__main__":
    main()
