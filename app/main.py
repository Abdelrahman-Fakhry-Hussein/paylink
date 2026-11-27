"""PayLink - Phase 1 skeleton.

An "empty" application: no business features yet. It starts, connects to the
database and answers /health. Phase 2 adds the modules (wallet, payments, ...).

Run locally:  uvicorn app.main:app --reload     ->  http://localhost:8000/docs
"""

import os

from fastapi import FastAPI
from sqlalchemy import create_engine, text

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./paylink.db")

engine = create_engine(DATABASE_URL, pool_pre_ping=True)

app = FastAPI(title="PayLink API", version="0.1.0", description="Phase 1 skeleton of the PayLink backend")


@app.get("/")
def root():
    return {"service": "PayLink", "phase": 1, "docs": "/docs"}


@app.get("/health")
def health():
    """Used by docker compose and CI: proves the app runs and can reach the database."""
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}
