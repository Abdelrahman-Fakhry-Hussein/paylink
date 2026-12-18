# ADR-0002: How modules communicate — direct calls inside the money path, events outside it

- Status: Accepted
- Date: 2026-11-28

## Context

Inside one payment, Payments needs answers *now*: the fee (Fees), the fraud decision (Fraud),
the hold (Accounts), the biller's answer (Billers). After the payment, other modules must *react*:
send SMS and push (Notifications), record data for reconciliation. Hard case 5 says: if the SMS
provider is down, the payment must still complete.

## Options

| | A. Direct function calls everywhere | B. Events everywhere | C. Direct calls in the money path, events after it |
|---|---|---|---|
| Latency of a payment | Lowest | Each step waits for a queue round trip | Low |
| Failure of SMS provider | Payment fails or waits (breaks hard case 5) | Payment unaffected | Payment unaffected |
| Consistency of hold/charge | Same transaction | Hard: every step is a separate message | Same transaction |
| Adding a new listener (e.g. loyalty points) | Edit Payments | Subscribe only | Subscribe only |
| Debugging | Easy (one call stack) | Hard (trace across messages) | Easy where it matters most |

## Decision

Option C.

- Money path (synchronous, in-process): `PaymentService` calls `FeeCalculator`, the fraud chain
  `build_chain().check()`, `accounts.post_transaction()` and the biller adapter directly.
- After the commit, `PaymentService` publishes an event: `payment.completed`, `payment.failed`,
  `payment.processing`. Reconciliation listens to `settlement.received`.
- The publisher never knows the listeners (Observer pattern, `app/shared/events.py`).
- Events are published **after** the database commit, so a listener never sees a payment that was
  rolled back. If publishing fails, the payment is still correct; we log the error.

## Consequences

- Hard case 5 passes: `test_hc5_sms_provider_down_payment_still_completes_sms_marked_undelivered`.
- A failing listener cannot break another listener (`test_a_failing_listener_does_not_stop_the_others`).
- Trade-off accepted: there is a small window where the payment is committed but the event is not
  yet published; if the process dies in that window, the notification is lost. The fix would be the
  *transactional outbox* pattern (write the event to a table in the same transaction). Listed as future work.
