"""Biller Catalog tables: billers and the services they offer."""

from sqlalchemy import JSON, BigInteger, Boolean, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Biller(Base):
    __tablename__ = "billers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)  # also the key of its integration adapter
    name: Mapped[str] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(32))  # electricity | water | mobile | internet (fee rule key)
    protocol: Mapped[str] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    services: Mapped[list["BillerService"]] = relationship(back_populates="biller", order_by="BillerService.id")


class BillerService(Base):
    __tablename__ = "biller_services"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    biller_id: Mapped[int] = mapped_column(ForeignKey("billers.id"))
    code: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(100))
    # [{"name": "meter_number", "label": "...", "pattern": "^[0-9]{8}$"}]
    input_fields: Mapped[list] = mapped_column(JSON)
    min_piasters: Mapped[int] = mapped_column(BigInteger)
    max_piasters: Mapped[int] = mapped_column(BigInteger)
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    biller: Mapped[Biller] = relationship(back_populates="services")
