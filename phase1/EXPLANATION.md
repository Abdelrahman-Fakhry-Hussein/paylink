# Phase 1 — what we did, what we used, and why

Read this before the discussion. Each section is one deliverable.

## 1. Requirements (`docs/requirements.md`)

**What it is.** The "what must the system do" document. It has the problem in our words, the people who care (stakeholders), 34 user stories, 8 measurable non-functional requirements (NFRs), priorities and our decisions on unclear points.

**Why user stories with Given/When/Then.** Lab 6 (testing) says every test needs an *oracle*, the source of the expected value. A Given/When/Then line is exactly a test: *Given* 1,000 EGP, *When* I pay 350 + 2.50 fee, *Then* available = 647.50. In Phase 2 each line becomes a pytest test.

**Why "measurable" NFRs.** Week 6 lecture: "the system should be fast" cannot be tested. "100 payments per second, p95 ≤ 1 s" can. Each NFR in our table says *how* we will measure it.

**Priorities.** MoSCoW (Must / Should / Could), the same as in the brief and the Week 6 case study.

**Ambiguities.** Week 6 Stage 1: requirements always have gaps. We wrote 12 questions and the decision for each, for example: *connection refused* means the biller never got the request, so we refund; a *timeout* means it might have, so the payment stays Unknown.

## 2. Design diagrams (`docs/design/*.puml`)

**Tool.** PlantUML, "diagram as code" (Lab 5). The diagram is a text file, so it lives in git and can be reviewed in a pull request. We generated drafts with AI and fixed them (see the prompt log, entry 2).

| Diagram | What it shows | Lecture / lab link |
|---|---|---|
| Use case | Who (actors) can do what (use cases). Agent *is a* Customer (generalisation). "Pay a bill" *includes* fraud check, hold funds, send to biller, notify. | Lab 1 (UML) |
| Domain class | The main classes and their relations: User *owns* one Wallet (composition), Wallet has many LedgerEntries, Payment has a current PaymentState, plus the pattern classes (Strategy, Chain, Adapter, Factory, State). | Lab 1 relations, Week 3 SOLID |
| Sequence: pay a bill | The order of messages for Sara's 350 EGP payment, including the timeout branch (`alt`) and the repeated request (idempotency). | Lab 1 sequence diagrams |
| Sequence: refund a failed payment | AquaCo refuses with E201; the hold is released and the payment ends Refunded, all in one database transaction; then the SMS. | Lab 1 |
| State | The payment life cycle of section 2.5 exactly: 8 states, 9 allowed transitions, 3 final states. | State pattern |
| ER diagram | The 14 database tables with primary keys, foreign keys, unique and check constraints. | Week 4 data model view |

**Key design ideas shown in the diagrams** (explained simply):
- **Ledger.** We never "set" a balance. Every money movement writes entries that add up to zero, so money is never created or lost, and the balance is the sum of the entries.
- **Hold.** Money moves from *available* to *held* before calling the biller; it becomes a real charge only when the biller confirms.
- **Money as integers.** 352.50 EGP is stored as 35250 piasters. A float can lose small amounts (Week 1 lecture: the float32 PID bug).
- **Idempotency key.** `UNIQUE (payer_id, idempotency_key)` in the database: a second identical request cannot create a second payment.
- **CHECK constraint** `available_piasters >= 0`: even a code bug cannot make a balance negative.

**Architecture planned for Phase 2.** A *layered modular monolith* (Week 5: layered style): one deployable app, split into modules (Accounts, Catalog, Payments, Billers, Fees, Notifications, Fraud, Reconciliation), each with API → service → models layers. Then Notifications and Reconciliation move behind an event bus (Week 5/6: messaging style).

**Patterns planned** (from the Design Patterns lab): Adapter + Factory (billers), Strategy (fees), State (payment), Chain of Responsibility (fraud), Observer (notifications), Command (retries).

## 3. Docker (`Dockerfile`, `docker-compose.yml`)

**What it is.** Same steps as Lab 3: start from a base image (`python:3.12-slim`), copy the code, install, set the start command. The compose file starts two containers: the app and PostgreSQL.

**Why `depends_on: condition: service_healthy`.** Without it the app can start before the database is ready and crash. The database has a `pg_isready` health check; the app waits for it.

**Why a non-root user.** If someone breaks into the app, they are not root inside the container.

**The empty app** (`app/main.py`) has only `/` and `/health`. `/health` runs `SELECT 1` on the database, so a green health check proves the app *and* the database work.

## 4. CI pipeline (`.github/workflows/ci.yml`)

**What it is.** Lab 4's idea (GitLab CI), written for GitHub Actions. On every push and pull request:
1. `lint-and-test` job: install, `ruff check` (lint), `pytest` (2 tests).
2. `build` job (only if job 1 passed): build the image, `docker compose up --wait`, call `/health`, stop.

**The tests** (`tests/test_health.py`): one checks `/health`, one checks the first money rule (350.00 + 2.50 = 352.50 exactly, with Decimal).

**Protected main branch.** This is a GitHub setting, not a file; the steps are in the README. The rule makes CI and one reviewer mandatory before merge.

## 5. Prompt log (`docs/prompt-log.md`)

Lab 2 (prompt engineering): every prompt has role, context, task, constraints and output format. The log has 6 entries; 3 are cases where the first AI answer was wrong (PlantUML syntax, Decimal turned into float in JSON, wrong Docker build context) and how the prompt was improved. **Add or adjust entries so they match the prompts you really ran.**

## 6. Possible TA questions

- *Why a modular monolith and not microservices?* A small team, one database transaction for money moves (hold + ledger + state change must succeed or fail together). Microservices would need distributed transactions (Week 2: First Law, everything is a trade-off).
- *Why does Unknown never refund automatically?* The biller might have received the money; refunding would pay the customer twice.
- *How do you stop two payments spending the same money?* One SQL statement `UPDATE wallets SET available = available - X WHERE available >= X`; the database runs these one at a time, so only one passes.
- *Where are the business numbers?* In configuration (`business_rules.json` in Phase 2), not in code, as the brief requires.
