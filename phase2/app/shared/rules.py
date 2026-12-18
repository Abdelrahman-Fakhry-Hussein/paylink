"""Business rules = config/business_rules.json + admin overrides from the settings table.

Code always calls get_rules(session); it never hard-codes 5000, 2.50, 10 seconds, ...
An admin can change a value with PUT /admin/settings/{key} without redeploying (FR-24).
"""

import copy
import json
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.shared import audit
from app.shared.clock import clock
from app.shared.errors import NotFound
from app.shared.models import Setting

RULES_FILE = Path(__file__).resolve().parents[2] / "config" / "business_rules.json"


@lru_cache
def default_rules() -> dict:
    return json.loads(RULES_FILE.read_text())


def get_rules(session: Session) -> dict:
    rules = copy.deepcopy(default_rules())
    for setting in session.scalars(select(Setting)):
        rules[setting.key] = setting.value
    return rules


def set_rule(session: Session, key: str, value: object, actor: str) -> None:
    if key not in default_rules():
        raise NotFound(f"Unknown setting '{key}'")
    setting = session.get(Setting, key)
    if setting is None:
        session.add(Setting(key=key, value=value, updated_by=actor, updated_at=clock.now()))
    else:
        setting.value = value
        setting.updated_by = actor
        setting.updated_at = clock.now()
    audit.record(session, actor, "setting_changed", "setting", key, json.dumps(value))
    session.commit()
