# PayLink — Final Report (Phase 2)

| Name | ID | Role in Phase 2 |
|---|---|---|
| Abdelrahman Fakhry Hussein Mohammed | 11422025423119 | Architecture lead |
| Mohamed Nasr Zaki Mourad | 11422025437075 | Quality and DevOps lead |

*(Roles rotate between phases; adjust the role column to what you really did.)*

Repository tag: **final**. Run: `docker compose up -d --build --wait`, then http://localhost:8000/docs.

## 1. Architecture overview

PayLink is a **layered modular monolith** (ADR-0001): one FastAPI application split into nine modules
(`accounts`, `catalog`, `payments`, `billers`, `fees`, `fraud`, `notifications`, `reconciliation`,
`admin`), each with `api → service → models` layers and its own tables (ADR-0003). One PostgreSQL
transaction covers every money movement: hold, ledger entries, payment state and audit record.

Communication (ADR-0002): direct calls inside the money path; events after it. Notifications and
Reconciliation were then evolved to an **event-driven** style (ADR-0004): the API pushes events to
Redis and a separate `worker` container handles them and runs scheduled jobs.

```
             +-----------------------------  docker compose  -----------------------------+
 client -->  | api (FastAPI, 8 processes) --SQL--> db (PostgreSQL 16, 14 tables)           |
             |      |  \--HTTP--> billers (mock ElectroCo / AquaCo / TopUpNet / SMS)        |
             |      +--events--> redis --> worker (notifications, reconciliation, jobs) ----+
             +------------------------------------------------------------------------------+
```

Key money design: balances come from a **ledger** whose lines add up to zero; a payment first
**holds** money, then captures or releases it; balances change only through one guarded SQL update
(`... WHERE available - X >= 0`), so concurrent payments cannot overspend; money is `Decimal` in code
and whole piasters in the database. Payments follow the exact life cycle of the brief (State pattern);
an **Unknown** payment keeps its money held until a re-query, callback or settlement file decides.

Requirements coverage: 6 required + 2 extra modules; 3 billers with different protocols; 31 REST
endpoints with OpenAPI; 14 tables with Alembic migrations; asynchronous flow through Redis.

## 2. Pattern catalogue

| Pattern | Problem | Where |
|---|---|---|
| Adapter | Each biller has its own protocol (JSON pounds, XML error codes, async callbacks, signed v2) | `app/modules/billers/*.py` |
| Factory | Payments must not know adapter classes | `billers/factory.py` |
| Strategy | Fixed, percentage, tiered fees from configuration | `fees/strategies.py` |
| State | Only the 9 allowed transitions | `payments/states.py` |
| Chain of Responsibility | Fraud checks in order, stop at first failure | `fraud/rules.py` |
| Observer | Listeners react to payment events without coupling | `shared/events.py`, `wiring.py` |
| Command | Re-queries (1/5/15 min) and SMS retries that survive restarts | `shared/jobs.py`, `payments/commands.py` |

Full notes (problem, before code, prompt, pitfalls, final code): `docs/patterns.md`.

## 3. Hard cases and tests

| # | Hard case | Test (`tests/hard_cases/test_hard_cases.py`) | Result |
|---|---|---|---|
| 1 | Same payment sent twice | `test_hc1_same_payment_sent_twice_is_charged_once`, `..._at_the_same_moment_...` | one payment, charged once |
| 2 | ElectroCo too slow | `test_hc2_slow_electroco_...` | Unknown, money held, completed by re-query |
| 3 | AquaCo error code | `test_hc3_aquaco_refuses_...` | Refunded, SMS "Amount is more than the water bill" |
| 4 | Two payments, money for one | `test_hc4_two_payments_at_the_same_moment_...` | one Completed, one Rejected, balance 47.50 |
| 5 | SMS provider down | `test_hc5_sms_provider_down_...` | payment Completed, SMS undelivered after 3 retries |
| 6 | Duplicate TopUpNet callback | `test_hc6_topupnet_calls_back_twice_...` | completed once, duplicate logged |
| 7 | Settlement lists a failed payment | `test_hc7_settlement_lists_...` | flagged `settled_but_failed_in_paylink` |
| 8 | New biller | `test_hc8_new_biller_needs_only_an_adapter_and_configuration` | adapter + config only |

Totals: **63 tests** (55 test functions: 15 unit, 31 integration including 4 for ElectroCo v2, 9 hard-case; parametrised cases make 63),
all passing on SQLite and PostgreSQL, and again with the ElectroCo v2 adapter. **Coverage: 93 %**
of `app/` (target 70 %). The mock billers run as a real HTTP server during tests, so timeouts and
error codes are real.

## 4. Change request: ElectroCo v2

Changed in `app/`: one new file `billers/electroco_v2.py` and 3 lines in `billers/factory.py`.
No other module changed. The full suite passes with `TEST_ELECTROCO_VERSION=v2`.
Details and diff: `docs/change-request-electroco-v2.md`.

## 5. Quality results (measured)

| Quality | Target | Measured |
|---|---|---|
| Correctness | 0 double charges / negative balances | hard cases 1 and 4 pass; ledger sums to 0 |
| Performance | 100 payments/s for 1 min | **~23/s** on our laptop (CPU 99.5 % busy); 0 lost payments; not met |
| Resilience | outage of one biller does not stop others | test passes |
| Modifiability | new biller touches only integration + config | hard case 8, ElectroCo v2 |
| Auditability | 100 % of money movements audited | test passes |
| Testability | ≥ 70 % coverage | 93 % |

Performance analysis, what we tried and the scaling plan: `docs/quality-analysis.md`.
Local vs two cloud options: `docs/deployment-comparison.md`.

## 6. Pipeline and deployment

`.github/workflows/ci.yml`, on every push: **lint** (ruff) → **test** (pytest on a PostgreSQL service,
coverage report, fails below 70 %; then again with ElectroCo v2) → **build** (docker compose build,
start the whole stack, smoke test: register, top up, inquiry, pay, check the SMS). On `main`:
**deploy** on a self-hosted runner with `scripts/deploy.sh` — images tagged with the git commit,
health check on `/health`, automatic rollback to the previous tag if unhealthy, manual rollback with
`./scripts/deploy.sh rollback`. Both deploy and rollback were tested on our laptop.

## 7. Lessons about AI (from `docs/prompt-log.md`)

Phase 1 log: 6 entries, 3 first answers wrong (PlantUML syntax, Decimal sent as float in JSON,
wrong Docker build context). Phase 2 log: 8 entries, 6 suggestions rejected or fixed:

- **Where AI helped:** writing first versions fast (adapters, tests, compose, deploy script), and
  suggesting the patterns that fit each problem.
- **Where AI failed:** it guessed the performance bottleneck wrongly (hot row) and only measurement
  found the real cause (CPU); it wrote a shell wait loop that never ended; it scaled processes without
  noticing PostgreSQL's connection limit; its load-test tool was itself the bottleneck; its CSV
  parser accepted a broken file. In each case **a test or a measurement**, not reading the code,
  showed the error.
- **Main lesson:** treat AI output as a proposal (Lab 2). Our rule became: no AI change is accepted
  until a test passes or a number is measured.
