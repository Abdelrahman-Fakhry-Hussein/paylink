"""FastAPI application: plugs the module routers together.

Run locally:   uvicorn app.main:app --reload
OpenAPI docs:  http://localhost:8000/docs   (Swagger UI, our simple web UI)
"""

import logging
from contextlib import asynccontextmanager
from decimal import Decimal

from fastapi import FastAPI, Request
from fastapi.encoders import ENCODERS_BY_TYPE
from fastapi.responses import JSONResponse
from sqlalchemy import text

import app.models  # noqa: F401
from app import db
from app.modules.accounts.api import router as accounts_router
from app.modules.admin.api import router as admin_router
from app.modules.billers.base import BillerError
from app.modules.catalog.api import router as catalog_router
from app.modules.notifications.api import router as notifications_router
from app.modules.payments.api import router as payments_router
from app.modules.reconciliation.api import router as reconciliation_router
from app.shared.errors import BusinessError, Conflict, NotFound
from app.wiring import build_bus

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

# Money must stay exact in JSON too: send Decimal("352.50") as the string "352.50", not the float 352.5.
ENCODERS_BY_TYPE[Decimal] = lambda value: f"{value:.2f}"


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    build_bus()
    yield


app = FastAPI(
    title="PayLink API",
    version="2.0.0",
    description="Bill-payment and wallet backend (course project). Staff endpoints need the X-Api-Key header.",
    lifespan=lifespan,
)

for router in (
    accounts_router,
    catalog_router,
    payments_router,
    notifications_router,
    reconciliation_router,
    admin_router,
):
    app.include_router(router)


def _error(status: int):
    async def handler(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=status, content={"detail": str(exc)})

    return handler


app.add_exception_handler(NotFound, _error(404))
app.add_exception_handler(BusinessError, _error(400))
app.add_exception_handler(Conflict, _error(409))
app.add_exception_handler(BillerError, _error(502))


@app.get("/health", tags=["health"], summary="Used by docker compose and the deploy script")
def health():
    with db.SessionLocal() as session:
        session.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}
