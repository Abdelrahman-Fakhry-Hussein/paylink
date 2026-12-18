"""REST endpoints of the Biller Catalog module."""

from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session
from app.modules.catalog import service
from app.shared.security import require_staff

router = APIRouter(tags=["catalog"])


class InputField(BaseModel):
    name: str
    label: str
    pattern: str


class ServiceIn(BaseModel):
    code: str
    name: str
    input_fields: list[InputField] = Field(min_length=1)
    min_amount: Decimal
    max_amount: Decimal
    active: bool = True


class BillerIn(BaseModel):
    code: str = Field(pattern="^[A-Z0-9_]{3,32}$")
    name: str
    category: str = Field(pattern="^(electricity|water|mobile|internet)$")
    protocol: str = ""
    active: bool = True
    services: list[ServiceIn] = Field(min_length=1)


class BillerUpdateIn(BaseModel):
    name: str
    category: str = Field(pattern="^(electricity|water|mobile|internet)$")
    protocol: str = ""
    active: bool = True
    services: list[ServiceIn] = Field(min_length=1)


@router.get("/billers", summary="Active billers and the input fields each needs (FR-7)")
def list_billers(session: Session = Depends(get_session)):
    return [service.biller_to_dict(b) for b in service.list_billers(session)]


@router.get("/billers/{code}", summary="One biller")
def get_biller(code: str, session: Session = Depends(get_session)):
    return service.biller_to_dict(service.get_biller(session, code))


@router.get("/admin/billers", summary="All billers, including disabled ones")
def admin_list_billers(session: Session = Depends(get_session), _: str = Depends(require_staff("admin"))):
    return [service.biller_to_dict(b) for b in service.list_billers(session, include_disabled=True)]


@router.post("/admin/billers", status_code=201, summary="Add a biller (FR-6)")
def create_biller(
    body: BillerIn, session: Session = Depends(get_session), actor: str = Depends(require_staff("admin"))
):
    return service.biller_to_dict(service.save_biller(session, body.model_dump(mode="json"), actor))


@router.put("/admin/billers/{code}", summary="Edit a biller and its services (FR-6)")
def update_biller(
    code: str,
    body: BillerUpdateIn,
    session: Session = Depends(get_session),
    actor: str = Depends(require_staff("admin")),
):
    service.get_biller(session, code)  # 404 if missing
    data = {"code": code, **body.model_dump(mode="json")}
    return service.biller_to_dict(service.save_biller(session, data, actor))


@router.post("/admin/billers/{code}/disable", summary="Disable a biller (FR-6)")
def disable_biller(code: str, session: Session = Depends(get_session), actor: str = Depends(require_staff("admin"))):
    return service.biller_to_dict(service.set_biller_active(session, code, False, actor))


@router.post("/admin/billers/{code}/enable", summary="Enable a biller again")
def enable_biller(code: str, session: Session = Depends(get_session), actor: str = Depends(require_staff("admin"))):
    return service.biller_to_dict(service.set_biller_active(session, code, True, actor))
