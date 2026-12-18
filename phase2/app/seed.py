"""Insert the starting data: system wallets and the billers from config/billers.json.

Safe to run many times. Docker runs it on every start:  python -m app.seed
"""

import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import db
from app.modules.accounts.models import Wallet
from app.modules.accounts.service import SYSTEM_WALLETS
from app.modules.catalog.models import Biller
from app.modules.catalog.service import save_biller

BILLERS_FILE = Path(__file__).resolve().parents[1] / "config" / "billers.json"


def seed(session: Session) -> None:
    for code in SYSTEM_WALLETS:
        if session.scalar(select(Wallet).where(Wallet.code == code)) is None:
            session.add(Wallet(code=code))
    session.commit()
    for biller in json.loads(BILLERS_FILE.read_text()):
        if session.scalar(select(Biller).where(Biller.code == biller["code"])) is None:
            save_biller(session, biller, actor="seed")


if __name__ == "__main__":
    import app.models  # noqa: F401

    db.init_db()
    with db.SessionLocal() as session:
        seed(session)
    print("seed done")
