# The mock billers (ElectroCo, AquaCo, TopUpNet) and the fake SMS provider.
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir fastapi==0.115.6 uvicorn==0.34.0 httpx==0.28.1

COPY mock_billers ./mock_billers

RUN useradd --create-home mock
USER mock

EXPOSE 9000
CMD ["uvicorn", "mock_billers.main:app", "--host", "0.0.0.0", "--port", "9000"]
