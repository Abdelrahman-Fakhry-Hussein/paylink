# Quality analysis: performance, availability, modifiability

All numbers below were measured on our team laptop (8 CPU cores, 16 GB RAM, Docker on Linux/WSL)
with the full `docker compose` stack: API (8 uvicorn processes), worker, PostgreSQL 16, Redis 7,
mock billers. Note: this laptop is slow for Python (a 10-million-step Python loop takes 1.6–2.7 s;
a typical desktop needs about 0.5 s).

## 1. Performance — target: 100 payments/s for 1 minute (NFR-2)

**Result: not met on our laptop. Measured: about 22–23 payments/s sustained, with 0 lost and 0 wrong payments.**

| Test (`scripts/load_test.py`) | Sent | Result | Throughput | p50 | p95 |
|---|---|---|---|---|---|
| 100/s offered, 60 s, 8 client processes | 6,000 | 5,998 Completed, 2 Unknown | 22.3 /s | 123 s | 225 s |
| 40/s offered, 40 s, 4 client processes | 1,600 | 1,600 Completed | 22.7 /s | 11.6 s | 43.1 s |
| One payment, no load | 1 | Completed | — | 0.18–0.29 s | — |

The 2 Unknown payments are the design working as intended: under overload the biller answer came
after the 10 s timeout, so the money stayed **held** (not refunded, not lost) and the re-query job
completes them later.

**Where the time goes (measured, not guessed).** During the 40/s run the whole laptop was at
**99.5 % CPU** (`top`). Per completed payment: API ≈ 100 ms of CPU, PostgreSQL ≈ 40 ms, worker ≈ 25 ms
(notifications), plus the load-test clients themselves on the same machine. So the limit is CPU on
one shared laptop, not a lock or a slow query.

**What we tried, in order (with results):**

1. *Guess: the two system wallets are a hot row that every payment locks.* We changed system wallets
   to ledger-only entries. Result: no improvement (still ~31/s). Guess was wrong, but the change is
   kept because it removes a real future bottleneck.
2. *More API processes (4 → 8).* Result: errors "too many clients" — 8 processes × 15 pooled
   connections > PostgreSQL's 100. Fixed with `DB_POOL_SIZE` and `max_connections=200`.
3. *Measured the test tool.* One Python HTTP client with hundreds of requests in flight spent most
   time in its own connection pool (`cProfile`). The load test now uses 8 processes with small pools.
4. *Measured CPU.* Machine saturated → the real cause.

**How the design reaches 100/s.** The API is stateless (all state is in PostgreSQL and Redis), so
throughput grows by adding API replicas on more CPU: at ~100 ms CPU per payment, 100/s needs about
10 cores for the API alone, and PostgreSQL at ~40 ms needs about 4 cores. A cloud deployment with
3 × 4-core API instances and a 4-core database (see `deployment-comparison.md`) fits this. In code,
the next steps are fewer SQL statements per payment (now ~35 statements and 4 commits) and the
faster `uvicorn[standard]` HTTP parser.

## 2. Availability (NFR-3: a biller outage does not stop other billers)

| Situation | What happens | Evidence |
|---|---|---|
| AquaCo is down | AquaCo payments go to Unknown (money held); ElectroCo payments still complete | `test_biller_outage_does_not_stop_other_billers` |
| Biller too slow | Timeout 10 s, Unknown, re-queried after 1/5/15 min | `test_hc2_...`, `test_unknown_payment_waits_for_reconciliation_after_three_requeries` |
| SMS provider down | Payment completes; SMS retried 3 times, then `undelivered` | `test_hc5_...` |
| API process crashes | Docker restarts it; other 7 uvicorn processes keep serving | `--workers 8`, compose healthcheck |
| New version is broken | `scripts/deploy.sh` health-checks and rolls back to the previous image tag | tested: deploy, then `deploy.sh rollback` → previous tag healthy |

Remaining single points of failure (accepted for a course project): one PostgreSQL, one Redis,
one host. In the cloud: managed database with a standby replica and two API instances in two zones.

## 3. Modifiability (NFR-4: a new biller touches only Biller Integration + configuration)

| Change | Files touched | Evidence |
|---|---|---|
| ElectroCo API v2 (change request) | 1 new adapter + 3 lines in `factory.py` | `docs/change-request-electroco-v2.md`; full suite passes with v2 |
| New biller (FiberNet) | 1 adapter class + `register_adapter` + catalog entry via admin API | `test_hc8_new_biller_needs_only_an_adapter_and_configuration` |
| New fee type | 1 strategy class + 1 line in `FEE_TYPES` | Strategy pattern, `fees/strategies.py` |
| Change a fee or limit | No code; `PUT /admin/settings/{key}` | `test_admin_changes_fee_without_redeploy_and_it_is_audited` |
| New fraud rule | 1 `Rule` class + 1 `.then()` | Chain of Responsibility, `fraud/rules.py` |
| New listener for payments | 1 handler + `bus.subscribe` | Observer, `app/wiring.py` |

## Other measured qualities

| Quality | Target | Measured |
|---|---|---|
| Correctness (NFR-1) | 0 double charges, 0 negative balances | Hard cases 1 and 4 pass on SQLite and PostgreSQL; ledger of every test sums to 0 |
| Testability (NFR-6) | ≥ 70 % coverage | 93 % line coverage of `app/` (63 tests); CI fails below 70 % |
| Auditability (NFR-5) | 100 % of money movements audited | `test_every_money_movement_has_an_audit_record` |
