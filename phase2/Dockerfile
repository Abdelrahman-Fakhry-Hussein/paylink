# One image for the API and the worker (same code, different start command).
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini .
COPY migrations ./migrations
COPY config ./config
COPY app ./app

# Do not run as root inside the container.
RUN useradd --create-home paylink
USER paylink

EXPOSE 8000
# 1) create/upgrade the tables  2) insert billers and system wallets  3) start the API with 8 processes
CMD ["sh", "-c", "alembic upgrade head && python -m app.seed && uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${API_WORKERS:-8}"]
