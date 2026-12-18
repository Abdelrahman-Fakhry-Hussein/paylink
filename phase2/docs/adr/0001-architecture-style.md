# ADR-0001: Architecture style — layered modular monolith

- Status: Accepted
- Date: 2026-11-28
- Deciders: Abdelrahman Fakhry, Mohamed Nasr

## Context

PayLink moves money. One payment changes several things that must succeed or fail together:
the payment state, the wallet balance, the ledger entries and the audit record. The team is two
students, the deadline is three weeks, and the brief asks for 6–8 modules with clear boundaries,
a database with schema migrations, and Docker Compose for deployment.

Quality attributes that drive the choice (from `docs/requirements.md`): correctness (NFR-1),
modifiability (NFR-4), testability (NFR-6), deployability (NFR-8).

## Options

| | A. Layered modular monolith | B. Microservices (one service per module) | C. Plain monolith (no module boundaries) |
|---|---|---|---|
| Money consistency | One database transaction covers hold + ledger + state + audit | Needs a saga / distributed transaction across services | One transaction |
| Modifiability | Modules with their own package and public functions; a new biller touches only `billers/` | Strong boundaries, but every contract change needs versioned APIs | Changes spread everywhere |
| Operational cost | 1 API image + 1 worker | 8+ services, 8+ pipelines, service discovery | 1 image |
| Testing | Fast in-process tests (63 tests in ~25 s) | Contract tests and many containers | Fast but tangled |
| Team size fit | Good for 2 people | Too much for 2 people | Good, but grows into a mess |

## Decision

Option A. One deployable application, split into modules under `app/modules/`:
`accounts`, `catalog`, `payments`, `billers`, `fees`, `fraud`, `notifications`, `reconciliation`, `admin`.
Each module has layers: `api.py` (HTTP) → `service.py` (business rules) → `models.py` (tables).
Shared, domain-free helpers are in `app/shared/` (money, clock, audit, events, jobs, rules).

Rules we follow:
1. A module's API layer calls only its own service layer.
2. A module may call another module only through that module's `service.py` functions, never its tables directly.
3. The Notifications and Reconciliation modules are only reached through events (see ADR-0004).

## Consequences

- Positive: money movements stay ACID; one image to build and deploy; adding the ElectroCo v2
  change touched only `app/modules/billers/` (see `docs/change-request-electroco-v2.md`).
- Negative: all modules scale together; a bug that crashes the process stops every module.
- Rule 2 is enforced by review, not by the compiler. A fitness-function test (Week 2 lecture) that
  checks imports would make it automatic; listed as future work.
- Revisit when: one module needs very different scaling (e.g. Reconciliation on huge files), or the
  team grows beyond ~3 teams (Conway's law, Week 6).
