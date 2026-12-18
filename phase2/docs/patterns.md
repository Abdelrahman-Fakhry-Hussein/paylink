# Design patterns in PayLink

Seven patterns are used, each for a real problem from the brief. All examples come from the
Design Patterns lab vocabulary (Gang of Four).

## Pattern map

| # | Pattern | Problem it solves | Folder / file |
|---|---|---|---|
| 1 | Adapter | Each biller speaks a different protocol | `app/modules/billers/electroco_v1.py`, `electroco_v2.py`, `aquaco.py`, `topupnet.py`, interface in `base.py` |
| 2 | Factory | Payments must not know which adapter class to create | `app/modules/billers/factory.py` |
| 3 | Strategy | Several fee rules (fixed, %, tiered, promotion) | `app/modules/fees/strategies.py` |
| 4 | State | Only the transitions of section 2.5 are allowed | `app/modules/payments/states.py`, used in `payments/service.py` `_transition()` |
| 5 | Chain of Responsibility | Fraud checks run in order and stop at the first failure | `app/modules/fraud/rules.py` |
| 6 | Observer | Notifications and Reconciliation react to payments without Payments knowing them | `app/shared/events.py`, `app/wiring.py`, handlers in `notifications/service.py`, `reconciliation/service.py` |
| 7 | Command | Re-query an Unknown payment after 1/5/15 min; retry an SMS 3 times | `app/shared/jobs.py`, `payments/commands.py`, `notifications/service.py` (`RetryNotificationCommand`) |

> **About the AI part.** The brief asks, for each pattern, for the AI refactoring prompt, the AI's
> answer and your critique. Each section below gives a checklist of the wrong or
> risky versions that are easy to get for that pattern (most of them we hit while building this code).
> **Run the prompt yourself, paste the real answer into `docs/prompt-log.md`, and write your critique
> from what the AI really answered.** Do not submit the checklist as if it were the AI's answer.

---

## 1. Adapter (billers)

**Problem.** ElectroCo uses JSON in pounds, AquaCo uses XML with error codes like `E201`, TopUpNet
answers "accepted" and calls back later. If Payments talked to each one directly, it would contain
three protocols, and the ElectroCo v2 change would edit the payment code.

**Before** (first draft, inside the payment service):

```python
if biller == "ELECTROCO":
    r = httpx.post(url + "/electroco/v1/payments", json={"reference": ref, "meter_number": acc, "amount": str(amount)})
    ok = r.json()["status"] == "PAID"
elif biller == "AQUACO":
    xml = f"<Envelope><Body><PayRequest><AccountNo>{acc}</AccountNo>..."
    ok = ET.fromstring(httpx.post(url + "/aquaco/soap", content=xml).text).find(".//ResultCode").text == "0"
```

**Prompt we used (pattern 1).** *"Role: senior Python developer. Context: (code above). Task: refactor so the payment
service does not know any biller protocol. Constraints: one common interface with inquiry, pay and
status; network errors must not lose money. Output: the interface and the ElectroCo and AquaCo adapters."*

**Check the AI answer for these mistakes.** Mapping every network error to "failed" is wrong and risky for money: a **timeout after sending** does not mean "failed", the
biller may have received the payment, so refunding would pay the customer twice (hard case 2).
We separated *connect error* → `REFUSED` (safe to refund) from *timeout / 5xx* → `UNKNOWN` (keep held).
Building the XML with an f-string without escaping is a second trap; the final code uses `xml.sax.saxutils.escape`
(test `test_aquaco_envelope_round_trip_escapes_xml`).

**Final.** `BillerAdapter` with `inquiry()`, `pay()`, `status()` returning `BillerResult(status=CONFIRMED|REFUSED|ACCEPTED|UNKNOWN)`; `_send()` in `base.py` maps network errors safely.

## 2. Factory (biller adapters)

**Problem.** Payments still needs an adapter object for "AQUACO", without importing `AquaCoAdapter`.

**Final.**
```python
_REGISTRY = {"ELECTROCO": ElectroCoV1Adapter, "AQUACO": AquaCoAdapter, "TOPUPNET": TopUpNetAdapter}

def create_adapter(biller_code, timeout):
    if biller_code == "ELECTROCO" and settings.electroco_api_version == "v2":
        return ElectroCoV2Adapter(settings.billers_base_url, timeout)
    return _REGISTRY[biller_code](settings.billers_base_url, timeout)
```

**Check the AI answer for these mistakes.** Automatic "plugin discovery" (scanning the package and importing every module) is often suggested. We rejected it: too clever for 4 billers, and hard to explain; an
explicit dictionary is one line per biller and easy to review. Hard case 8 proves a new biller needs
only `register_adapter("FIBERNET", FiberNetAdapter)` + catalog configuration.

## 3. Strategy (fees)

**Problem.** Fixed 2.50 for electricity and water, 1.5% (min 1.00) for mobile, tiered for internet,
and 0 during a promotion. An `if/elif` grows with every new rule.

**Before.**
```python
if category in ("electricity", "water"): fee = Decimal("2.50")
elif category == "mobile": fee = max(amount * Decimal("0.015"), Decimal("1"))
elif category == "internet": fee = Decimal("2") if amount <= 200 else Decimal("4")
```

**Final.** `FeeStrategy.fee(amount)` with `FixedFee`, `PercentageFee`, `TieredFee`; `FeeCalculator`
picks the strategy from `config/business_rules.json` (`"type": "fixed"`), so an admin can change
numbers at runtime (FR-24).

**Check the AI answer for these mistakes.** A `PercentageFee` that returns `amount * 0.015` (a float) without rounding breaks the money rule. Final: `Decimal` percent and `to_money()` rounding (`ROUND_HALF_UP`). Putting the promotion inside each strategy is a design smell; we keep it to `FeeCalculator`, because promotion is about *which
biller and date*, not about *how* a fee is computed (Single Responsibility, Week 3).

## 4. State (payment life cycle)

**Problem.** A payment must follow exactly the 9 transitions of section 2.5. With a plain `state`
string any code could write `payment.state = "Refunded"` from `Completed`.

**Final.**
```python
class Unknown(PaymentState):
    name = "Unknown"
    transitions = {"biller_confirmed": "Completed", "biller_refused": "Failed"}

state_of("Unknown").next_state("hold_released")   # raises InvalidTransition
```
`PaymentService._transition()` asks the state object for the next state, then runs
`UPDATE payments SET state = :new WHERE id = :id AND state = :old`. If another request already moved
the payment, 0 rows change and we raise `ConcurrentUpdate`. This is how a duplicate TopUpNet
callback is ignored (hard case 6).

**Check the AI answer for these mistakes.** State classes whose methods (`complete()`, `fail()`) move money themselves: money logic spread over 8 classes. Our states only decide *if* a move
is legal and the message to show; the service moves money. An `Unknown → Refunded` "after a timeout" transition must be rejected, because the brief forbids automatic refunds from Unknown.
Test `test_every_other_transition_is_refused` checks all 8 × 9 combinations.

## 5. Chain of Responsibility (fraud checks)

**Problem.** Blocked account, amount range, daily limit, velocity: in order, stop at the first
failure, and new checks will come.

**Final.**
```python
first = BlockedAccountRule()
first.then(AmountRangeRule()).then(DailyLimitRule()).then(VelocityRule())
decision = first.check(ctx)          # Decision(ok, reason, block_minutes)
```
Rules read a `FraudContext` (amount, today's total, recent count) that the payment service prepares,
so the rules never touch the database and are pure unit tests (`tests/unit/test_domain_logic.py`).

**Check the AI answer for these mistakes.** A `VelocityRule` that blocks the 5th payment (`>= 4` previous) is wrong: the brief says *more than* 5 in 60 seconds, so the 6th is blocked; fixed and covered by
`test_velocity_rule_asks_for_10_minute_block_and_5th_payment_is_still_fine`. A rule that writes `blocked_until` to the database itself is harder to test; we return `block_minutes` instead and the
service writes it, keeping the rules pure.

## 6. Observer (events)

**Problem.** After a payment completes, SMS + push must be sent and later more listeners may come.
Payments must not import Notifications, and a broken SMS provider must not fail the payment (hard case 5).

**Final.** `events.publish("payment.completed", payload)` after the commit; `notifications.register(bus)`
subscribes the handlers at start-up (`app/wiring.py`). One interface, two buses: in-memory and Redis (ADR-0004).

**Check the AI answer for these mistakes.** Publishing the event *before* `session.commit()`: If the commit
then failed, the customer would get a "payment complete" SMS for a payment that does not exist.
Moved the publish after the commit. A `dispatch()` that stops at the first failing handler is the second trap; we catch and log each handler's error (`test_a_failing_listener_does_not_stop_the_others`).

## 7. Command (scheduled retries)

**Problem.** "Re-query after 1, 5 and 15 minutes" and "retry the SMS 3 times" must survive a
restart and must be testable without waiting 15 minutes.

**Final.**
```python
@register_command
@dataclass
class RequeryPaymentCommand(Command):
    payment_id: str
    attempt: int
    kind = "requery_payment"
    def execute(self, session): PaymentService(session).requery(self.payment_id, self.attempt)

jobs.schedule(session, RequeryPaymentCommand(payment.id, 1), timedelta(minutes=1))
```
The command is stored in `scheduled_jobs` (kind + payload). The worker calls `run_due_jobs()` every
second. Tests move a fake clock: `clock.advance(minutes=1, seconds=1); run_due_jobs()`.

**Check the AI answer for these mistakes.** `threading.Timer(60, ...)` inside the API process:
the timers are lost on restart or redeploy, and the test would have to sleep 15 minutes. Also check that two workers cannot run the same job; we claim a job with
`UPDATE scheduled_jobs SET status='running' WHERE id=:id AND status='pending'`.

---

## Ready refactoring prompts (patterns 2–7)

Same structure as Lab 2: role, context, task, constraints, output. Paste the "before" code as context.

| Pattern | Prompt |
|---|---|
| Factory | *Role: senior Python developer. Context: PayLink has BillerAdapter classes for ELECTROCO, AQUACO, TOPUPNET. Task: give the payment service one function that returns the right adapter for a biller code. Constraints: the payment service must not import any concrete adapter; adding a biller must not edit the payment service; keep it simple (no plugin discovery). Output: factory.py only.* |
| Strategy | *Context: the if/elif fee code above and the fee rules of section 2.6. Task: refactor with the Strategy pattern. Constraints: Decimal only, round half up to 2 places, rules read from a JSON config, promotion (fee 0 for one biller between two dates) handled once. Output: strategies.py + pytest tests with the brief's numbers.* |
| State | *Context: the transition table of section 2.5 (pasted). Task: implement the payment life cycle with the State pattern in Python. Constraints: any transition not in the table must raise an error; states must not move money; Unknown must never go to Refunded directly. Output: states.py + a test that tries every state × event pair.* |
| Chain of Responsibility | *Context: fraud checks (blocked account, 5–10,000 EGP per payment, daily limit 5,000/30,000, more than 5 payments in 60 s blocks 10 min). Task: implement them as a chain. Constraints: rules are pure (no database), stop at the first failure, return a clear reason. Output: rules.py + unit tests, including the 5th payment (allowed) and the 6th (blocked).* |
| Observer | *Context: after a payment completes, SMS and push must be sent; later more listeners may be added. Task: an event bus so the payment service does not know the listeners. Constraints: publish only after the database commit; one failing listener must not stop the others; same interface for an in-memory bus and a Redis bus. Output: events.py.* |
| Command | *Context: an Unknown payment is re-queried after 1, 5 and 15 minutes; a failed SMS is retried 3 times. Task: model these as Command objects stored in the database and run by a worker. Constraints: must survive a restart; tests must not sleep (use a fake clock); two workers must not run the same job. Output: jobs.py + one command class.* |
