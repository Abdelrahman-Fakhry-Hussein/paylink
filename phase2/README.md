# PayLink — final system (Phase 2)

Bill-payment and wallet backend: customers pay electricity, water and mobile bills from a wallet.

**Team:** Abdelrahman Fakhry Hussein Mohammed (ID 11422025423119), Mohamed Nasr Zaki Mourad (ID 11422025437075).

Stack: Python 3.12, FastAPI, SQLAlchemy + Alembic, PostgreSQL 16, Redis 7, Docker Compose, GitHub Actions, pytest, ruff.

## Run it (two commands)

```bash
git clone <repo-url> && cd <repo>/phase2
docker compose up -d --build --wait
```

| What | URL |
|---|---|
| API + Swagger UI (our simple web UI) | http://localhost:8000/docs |
| Health check | http://localhost:8000/health |
| Mock billers (ElectroCo, AquaCo, TopUpNet, SMS) | http://localhost:9000/docs |

Try a full payment from the command line: `bash scripts/smoke_test.sh` → `SMOKE TEST PASSED`.
Staff endpoints need the header `X-Api-Key: admin-dev-key` (admin) or `support-dev-key` (support).
Set real keys with environment variables `ADMIN_API_KEY`, `SUPPORT_API_KEY` (see `docker-compose.yml`).

## Run the tests

```bash
pip install -r requirements-dev.txt
ruff check . && pytest --cov=app          # 63 tests, ~93 % coverage, SQLite
TEST_DATABASE_URL=postgresql+psycopg2://user:pass@localhost:5432/test pytest   # same tests on PostgreSQL
TEST_ELECTROCO_VERSION=v2 pytest          # same tests with the ElectroCo v2 adapter
```

The tests start the real mock-billers server on a free port, so timeouts and error codes are real.

## Project map

```
app/
  main.py, wiring.py, worker.py, seed.py
  shared/        money, clock, audit, events (Observer), jobs (Command), rules, security
  modules/
    accounts/       users, wallets, ledger            (Accounts and Wallet)
    catalog/        billers and services              (Biller Catalog)
    payments/       life cycle (State), orchestration (Payment Processing)
    billers/        adapters + factory                (Biller Integration)
    fees/           fee strategies                    (Fees and Commissions)
    fraud/          rule chain                        (Fraud Checks)
    notifications/  SMS / push / e-mail with retry    (Notifications)
    reconciliation/ settlement files                  (Reconciliation)
    admin/          settings, audit log, daily report
config/          business_rules.json (fees, limits, timeouts), billers.json
migrations/      Alembic schema migrations (14 tables)
mock_billers/    fake ElectroCo / AquaCo / TopUpNet / SMS provider (can fail on purpose)
scripts/         deploy.sh (health check + rollback), smoke_test.sh, load_test.py
tests/           unit/, integration/, hard_cases/ (one test per hard case 1–8)
docs/            requirements, design (PlantUML), adr/, patterns, change request, quality, deployment, prompt log
```

## Where each requirement is

| Requirement of the brief | Where |
|---|---|
| 6+ modules, each with its own package, tests and public interface | `app/modules/*` |
| 3 billers with different formats | `app/modules/billers/` + `mock_billers/main.py` |
| 20+ REST endpoints, OpenAPI | 31 endpoints, http://localhost:8000/docs |
| Asynchronous flow through a broker | Redis event bus + `worker` service (ADR-0004) |
| 10+ tables, migrations in the repo | 14 tables, `migrations/versions/0001_initial_schema.py` |
| 5 design patterns | 7 patterns, `docs/patterns.md` |
| 8 hard cases | `tests/hard_cases/test_hard_cases.py` |
| 3+ ADRs | `docs/adr/` (4 ADRs) |
| Quality analysis | `docs/quality-analysis.md` |
| ElectroCo v2 change request | `docs/change-request-electroco-v2.md` |
| Pipeline + local deploy + health check + rollback | `.github/workflows/ci.yml`, `scripts/deploy.sh` |
| Deployment comparison | `docs/deployment-comparison.md` |
| Prompt log | `docs/prompt-log.md` |

## Deploy and roll back locally

```bash
bash scripts/deploy.sh             # build images tagged with the git commit, start, health check
bash scripts/deploy.sh rollback    # start the previous working tag again
```

On a push to `main`, the `deploy` job runs `deploy.sh` on a self-hosted GitHub runner (a team laptop).
Register one under Settings → Actions → Runners → New self-hosted runner.

## Known simplifications

- Customer endpoints have no login (the brief grades the backend); staff endpoints use an API key.
- NetCo (daily batch) is not built (optional in the brief).
- Performance target 100 payments/s is not reached on our laptop (measured ~23/s, CPU-bound); see `docs/quality-analysis.md`.
