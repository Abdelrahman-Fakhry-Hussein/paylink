"""Connect the pieces: choose the event bus and subscribe the listeners (Observer)."""

from app.config import settings
from app.modules.notifications import service as notifications
from app.modules.payments import commands  # noqa: F401  registers RequeryPaymentCommand
from app.modules.reconciliation import service as reconciliation
from app.shared.events import EventBus, InMemoryEventBus, RedisEventBus, set_bus


def build_bus() -> EventBus:
    bus: EventBus = RedisEventBus(settings.redis_url) if settings.event_bus == "redis" else InMemoryEventBus()
    notifications.register(bus)
    reconciliation.register(bus)
    set_bus(bus)
    return bus
