# Phase 2 — how each part works, what we used, and why

Read this before the discussion. Each section is one part of the system: what it is, what we used,
how it works, and where it comes from in the lectures and labs.

## 1. The architecture: a layered modular monolith

**What it is.** One application (one Docker image), split into modules. Each module is a folder in
`app/modules/` with three layers:

```
api.py      -> HTTP: reads the request, returns JSON (FastAPI)
service.py  -> business rules (e.g. "hold the money, then call the biller")
models.py   -> database tables (SQLAlchemy)
```

**Why.** One payment changes the wallet, the ledger, the payment state and the audit log. In one
application these happen in **one database transaction**: all succeed or all fail. With
microservices we would need distributed transactions (Week 2: "everything is a trade-off";
Week 5: layered style). Details: `docs/adr/0001-architecture-style.md`.

**Used:** FastAPI (web framework, makes the OpenAPI page at `/docs` automatically), SQLAlchemy
(talks to the database), Alembic (database migrations), PostgreSQL.

## 2. Money: ledger, hold, exact decimals

**Ledger** (`app/modules/accounts/service.py`, `post_transaction`). We never "set" a balance. Every
movement writes ledger lines that add up to zero:

| Movement | Lines (piasters) |
|---|---|
| Top-up 1000 EGP by card | EXTERNAL −100000, Sara available +100000 |
| Hold 352.50 | Sara available −35250, Sara held +35250 |
| Biller confirmed | Sara held −35250, BILLER_CLEARING +35000, PAYLINK_FEES +250 |

Sum is always 0, so money is never created or lost. A test checks it (`test_fee_income_and_ledger_balance_to_zero`).

**No negative balance, even with two payments at the same moment** (hard case 4). The customer's
balance is changed with one SQL statement:

```sql
UPDATE wallets SET available_piasters = available_piasters - 35250
WHERE id = :wallet AND code IS NULL AND available_piasters - 35250 >= 0
```

The database runs two such updates one after the other. The second finds not enough money,
changes 0 rows, and we reject that payment. A `CHECK (available_piasters >= 0)` in the table is a
second safety net.

**Exact money.** `Decimal` in Python, whole piasters (integers) in the database, strings like
`"352.50"` in JSON. Never `float` (Week 1: the float32 PID bug).

## 3. Payment life cycle — State pattern

**File:** `app/modules/payments/states.py`. Each of the 8 states is a class that lists the events it
accepts. `state_of("Completed").next_state("hold_released")` raises an error, so an illegal move is
impossible. The service then runs `UPDATE payments SET state = 'Completed' WHERE id = :id AND state = 'SentToBiller'`.
If another request moved the payment first, 0 rows change → we ignore the duplicate (hard case 6).

## 4. The payment steps — `PaymentService.pay()`

`app/modules/payments/service.py`, the 9 steps of section 2.2:

1. **Idempotency:** look for a payment with the same `Idempotency-Key`. Found → return it (hard case 1).
   The database also has `UNIQUE(payer_id, idempotency_key)`, so two identical requests at the same
   moment still create only one payment.
2. Save the payment as `Initiated` and **commit**.
3. **Fraud chain** → `Rejected` with a clear reason, or continue.
4. **Hold** the total → `FundsHeld` → `SentToBiller`, **commit**. We never keep a database
   transaction open while waiting for the network.
5. **Call the biller** through its adapter (10 s timeout).
6. Answer: `CONFIRMED` → capture (fee + commission) → `Completed`; `REFUSED` → release the hold →
   `Failed` → `Refunded`; `UNKNOWN` (timeout) → `Unknown`, money stays held, re-query scheduled;
   `ACCEPTED` (TopUpNet) → wait for the callback.
7. **Publish an event** after the commit → Notifications sends SMS + push.

## 5. Billers — Adapter and Factory patterns

**Adapter** (`app/modules/billers/`). Every biller is one class with the same three methods:
`inquiry()`, `pay()`, `status()`. Inside, each one speaks its own language:

| Biller | File | Language |
|---|---|---|
| ElectroCo v1 | `electroco_v1.py` | JSON, pounds |
| ElectroCo v2 | `electroco_v2.py` | JSON, piasters, HMAC signature |
| AquaCo | `aquaco.py` | XML, error codes (`E201` → "Amount is more than the water bill") |
| TopUpNet | `topupnet.py` | JSON, answers "accepted", real result later on `/callbacks/topupnet` |

**Safe network errors** (`base.py`, `_send`): could not connect → the biller never got it → `REFUSED`
(safe to refund). Timeout after sending → the biller might have it → `UNKNOWN` (keep money held).

**Factory** (`factory.py`): `create_adapter("AQUACO", timeout)` returns the right object; Payments
never imports an adapter class.

**Mock billers** (`mock_billers/main.py`): a small FastAPI server that follows the contracts and can
be told to fail: `POST /_control/electroco {"delay": 12}`, `{"mode": "refuse"}`, SMS `{"mode": "down"}`.

## 6. Fees — Strategy pattern

`app/modules/fees/strategies.py`: `FixedFee` (2.50), `PercentageFee` (1.5 %, min 1.00), `TieredFee`
(2.00 up to 200, 4.00 above). Which one is used comes from `config/business_rules.json`. Promotion
(fee 0 for one biller between two dates) and agent commission (40 % of the fee) are in `FeeCalculator`.

## 7. Fraud checks — Chain of Responsibility

`app/modules/fraud/rules.py`: `BlockedAccountRule → AmountRangeRule → DailyLimitRule → VelocityRule`.
Each rule either rejects with a reason or passes to the next. Velocity: the 6th payment in 60 s is
rejected and the account is blocked for 10 minutes.

## 8. Notifications — Observer pattern + retry

`app/shared/events.py`: Payments calls `publish("payment.completed", data)` and does not know who
listens. Notifications subscribes (`app/wiring.py`) and sends SMS (HTTP to the SMS provider) and
push. If the SMS fails, a `RetryNotificationCommand` is saved; after 3 retries the SMS is
`undelivered`, and the payment is still `Completed` (hard case 5).

## 9. Retries and re-queries — Command pattern

`app/shared/jobs.py`: a request is turned into an object (`RequeryPaymentCommand(payment_id, attempt)`)
and saved in the `scheduled_jobs` table with the time it must run (1, 5, 15 minutes). The worker runs
due jobs every second. Because it is in the database, it survives restarts. Tests do not wait:
`clock.advance(minutes=1)` moves a fake clock.

## 10. Reconciliation

`app/modules/reconciliation/service.py`: an admin uploads the biller's settlement CSV. For each line
and each of our payments of that day we decide: matched, `amount_mismatch`, `settled_but_failed_in_paylink`
(hard case 7), `missing_in_settlement`, `unknown_reference`, or we finally resolve an `Unknown`
payment (in the file → Completed; not in the file → Failed and refunded).

## 11. Event-driven evolution: Redis + worker

Brief: build the monolith first, then move Notifications and Reconciliation to an event-driven style.
The `EventBus` interface has two versions: in-memory (tests) and Redis (docker compose, `EVENT_BUS=redis`).
The API only pushes the event into Redis; the separate `worker` container takes it out and sends
the SMS or runs reconciliation. So a slow SMS provider never slows a payment. The payment code did
not change when we switched (Dependency Inversion, Week 3). See `docs/adr/0004-...`.

## 12. Configuration instead of hard-coded numbers

`config/business_rules.json` holds every number from section 2.6. An admin can change one at runtime
with `PUT /admin/settings/fees` (FR-24); the new value is saved in the `settings` table and audited.

## 13. Audit log

`app/shared/audit.py`: every money movement and admin action adds a row (who, what, which entity,
why, when) **in the same transaction** as the change, so there is never a change without its audit row.

## 14. Tests (Lab 6)

| Folder | What | Example |
|---|---|---|
| `tests/unit/` | Pure logic, no database | fee strategies, fraud chain, every state × event pair |
| `tests/integration/` | Real API + real database + real mock billers | pay a bill, limits, refunds, reconciliation, migrations match the models |
| `tests/hard_cases/` | One test per hard case 1–8 | two threads pay at the same moment (hard case 4) |

63 tests, 93 % coverage. They run on SQLite locally and on PostgreSQL in CI.

**TDD evidence (you must do this in git):** the brief wants the commit history to show *failing
test → code → cleanup* for 3 features. Good candidates: the velocity rule, the AquaCo error-code
message, the promotion fee. For each: commit the test alone (red), then the code (green), then a
small cleanup commit.

## 15. Docker, pipeline, deployment

- `Dockerfile` (API + worker, same image), `mock_billers/Dockerfile`, `docker-compose.yml` with 5
  services and health checks; the API runs `alembic upgrade head` and the seed on start.
- `.github/workflows/ci.yml`: lint → tests on PostgreSQL with coverage (fails below 70 %) → tests
  with ElectroCo v2 → build images, start the stack, smoke test → on `main`, deploy on a self-hosted
  runner.
- `scripts/deploy.sh`: images tagged with the git commit; after start it calls `/health`; if
  unhealthy it starts the previous tag again. `bash scripts/deploy.sh rollback` does it by hand.

## 16. Possible TA questions

- *Why is Unknown never refunded automatically?* The biller may have the money; refunding would pay twice.
- *Two TopUpNet callbacks arrive: why is the second ignored?* The state update has `WHERE state = 'SentToBiller'`; after the first, 0 rows match.
- *Why commit before calling the biller?* A transaction open for 10 s would hold locks and connections; a crash would also lose the hold record.
- *Why Redis and not RabbitMQ?* Simpler for our size; trade-off: Redis lists are at-most-once (ADR-0004).
- *Why didn't you reach 100 payments/s?* Measured: the laptop was at 99.5 % CPU at ~23/s. The API is stateless, so more replicas on more CPU scale it (`docs/quality-analysis.md`).
- *Which files changed for ElectroCo v2?* One new adapter and 3 lines in the factory.
