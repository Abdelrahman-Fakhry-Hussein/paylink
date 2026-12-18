# ADR-0004: Evolve Notifications and Reconciliation to event-driven, through Redis and a worker

- Status: Accepted (Phase 2 step 2, after the monolith worked)
- Date: 2026-11-28

## Context

The brief asks to build the modular monolith first and then move at least Notifications and
Reconciliation to an event-driven or service-based style. Both are slow or unreliable parts:
sending an SMS waits for an outside provider; reconciliation reads a whole settlement file.
Neither should make a customer's payment request slower (Week 6: "telemetry never blocks playback").

## Options

| | A. Keep in-process events | B. Redis list as a queue + a separate worker process | C. RabbitMQ / Kafka broker + worker |
|---|---|---|---|
| Payment latency | SMS call runs inside the request | API only pushes to Redis (< 1 ms) | API only publishes |
| SMS provider down | Retries run in the API process | Retries run in the worker | Same as B |
| Extra infrastructure | None | 1 small container (Redis) | Broker + management, heavier |
| Durability of a message | Lost if the process dies | Lost if Redis restarts without persistence | Durable, acknowledgements |
| Learning/ops cost for 2 students | None | Low | High |

## Decision

Option B.

- `app/shared/events.py` has one `EventBus` interface with two implementations:
  `InMemoryEventBus` (tests, local run) and `RedisEventBus` (docker compose).
- `EVENT_BUS=redis` in `docker-compose.yml`. The API pushes `{"name", "payload"}` to the Redis
  list `paylink:events`. The `worker` service (`python -m app.worker`) pops events and runs the
  Notifications and Reconciliation handlers, and also runs scheduled jobs (re-queries, SMS retries).
- Because both implementations have the same interface, the payment code did not change when we
  switched (Dependency Inversion, Week 3).

Verified: in the running stack the worker log shows `worker started (bus=RedisEventBus)` and then
the SMS for the smoke-test payment; the payment response came back before the SMS was sent.

## Consequences

- Positive: a slow or broken SMS provider no longer touches the API at all.
- Positive: the worker can be scaled separately (`docker compose up --scale worker=2`); jobs are
  claimed with an atomic `UPDATE ... WHERE status = 'pending'`, so two workers never run the same job.
- Negative: a Redis list gives *at-most-once* delivery. If the worker crashes after popping an event
  and before handling it, that event is lost. For notifications this is acceptable (the payment is
  correct and visible in the app). For money it is not, which is why no money movement happens in an
  event handler, except reconciliation, which can be re-run by uploading the file again.
- Revisit when: we need guaranteed delivery → move to Redis Streams with consumer groups, or RabbitMQ.
