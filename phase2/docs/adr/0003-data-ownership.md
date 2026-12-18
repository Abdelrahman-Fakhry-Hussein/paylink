# ADR-0003: Who owns which data

- Status: Accepted
- Date: 2026-11-28

## Context

All modules share one PostgreSQL database (ADR-0001). If every module reads and writes every table,
the modules become coupled through the schema, and a change in one table breaks code in another
module (Week 6: "no shared databases between subsystems"). Money data also needs one owner so that
balances can only change in one, well-tested place.

## Options

| | A. Shared tables, anyone writes | B. Table ownership per module inside one database | C. One database per module |
|---|---|---|---|
| Coupling | High | Low (by rule) | Lowest |
| Cross-module transaction (hold + payment state) | Easy | Easy (same database) | Needs a saga |
| Operational cost | 1 database | 1 database | 8 databases |
| Risk of money bug | Any module can change a balance | Only Accounts changes balances | Only Accounts |

## Decision

Option B. Each table has exactly one owner module; other modules use the owner's service functions.

| Module | Owns tables |
|---|---|
| Accounts and Wallet | `users`, `wallets`, `ledger_entries` |
| Biller Catalog | `billers`, `biller_services` |
| Payment Processing | `payments`, `payment_events`, `refund_requests` |
| Notifications | `notifications` |
| Reconciliation | `reconciliation_reports`, `reconciliation_items` |
| Shared (platform) | `audit_log`, `settings`, `scheduled_jobs` |

The most important rule: **only `accounts.service.post_transaction()` changes money**. It writes
ledger entries that add up to zero and updates the customer's balance with one guarded SQL
statement (`... WHERE available - X >= 0`). Database CHECK constraints are a second safety net.

Notifications needs the customer's phone number, so it reads `users` read-only. This is the one
accepted exception, written here on purpose.

## Consequences

- Positive: a money bug can only live in one function, which has its own tests (hard cases 1 and 4).
- Positive: splitting a module out later (ADR-0004) is easier, because its tables are already separate.
- Negative: ownership is a convention; nothing in PostgreSQL stops a module from writing another
  module's table. Separate database schemas (`accounts.*`, `payments.*`) with separate users would
  enforce it; future work.
