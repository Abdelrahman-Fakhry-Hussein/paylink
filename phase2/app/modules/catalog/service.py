"""Biller Catalog module: which billers exist, what input they need, their amount range."""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.catalog.models import Biller, BillerService
from app.shared import audit
from app.shared.errors import BusinessError, NotFound
from app.shared.money import from_piasters, to_piasters


def list_billers(session: Session, include_disabled: bool = False) -> list[Biller]:
    query = select(Biller).order_by(Biller.code)
    if not include_disabled:
        query = query.where(Biller.active.is_(True))
    return list(session.scalars(query))


def get_biller(session: Session, code: str) -> Biller:
    biller = session.scalar(select(Biller).where(Biller.code == code))
    if biller is None:
        raise NotFound(f"Biller {code} not found")
    return biller


def get_active_service(session: Session, biller_code: str) -> tuple[Biller, BillerService]:
    """The biller and its first active service. Each biller in this project has one service."""
    biller = get_biller(session, biller_code)
    if not biller.active:
        raise BusinessError(f"Biller {biller_code} is disabled")
    for service in biller.services:
        if service.active:
            return biller, service
    raise BusinessError(f"Biller {biller_code} has no active service")


def validate_account(service: BillerService, account_number: str) -> None:
    field = service.input_fields[0]
    if not re.fullmatch(field["pattern"], account_number or ""):
        raise BusinessError(f"{field['label']} is not valid")


def biller_to_dict(biller: Biller) -> dict:
    return {
        "code": biller.code,
        "name": biller.name,
        "category": biller.category,
        "protocol": biller.protocol,
        "active": biller.active,
        "services": [
            {
                "code": s.code,
                "name": s.name,
                "input_fields": s.input_fields,
                "min_amount": from_piasters(s.min_piasters),
                "max_amount": from_piasters(s.max_piasters),
                "active": s.active,
            }
            for s in biller.services
        ],
    }


def save_biller(session: Session, data: dict, actor: str) -> Biller:
    """Create or update a biller and its services from a dict shaped like config/billers.json."""
    biller = session.scalar(select(Biller).where(Biller.code == data["code"]))
    created = biller is None
    if created:
        biller = Biller(code=data["code"])
        session.add(biller)
    biller.name = data["name"]
    biller.category = data["category"]
    biller.protocol = data.get("protocol", "")
    biller.active = data.get("active", True)
    session.flush()
    existing = {s.code: s for s in biller.services}
    for item in data.get("services", []):
        service = existing.get(item["code"])
        if service is None:
            service = BillerService(biller_id=biller.id, code=item["code"])
            session.add(service)
        service.name = item["name"]
        service.input_fields = item["input_fields"]
        service.min_piasters = to_piasters(item["min_amount"])
        service.max_piasters = to_piasters(item["max_amount"])
        service.active = item.get("active", True)
    audit.record(session, actor, "biller_created" if created else "biller_updated", "biller", biller.code)
    session.commit()
    session.refresh(biller)
    return biller


def set_biller_active(session: Session, code: str, active: bool, actor: str) -> Biller:
    biller = get_biller(session, code)
    biller.active = active
    audit.record(session, actor, "biller_enabled" if active else "biller_disabled", "biller", code)
    session.commit()
    return biller
