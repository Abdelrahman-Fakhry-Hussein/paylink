"""Import every table model so Base.metadata knows all tables (used by Alembic and tests)."""

from app.modules.accounts.models import LedgerEntry, User, Wallet  # noqa: F401
from app.modules.catalog.models import Biller, BillerService  # noqa: F401
from app.modules.notifications.models import Notification  # noqa: F401
from app.modules.payments.models import Payment, PaymentEvent, RefundRequest  # noqa: F401
from app.modules.reconciliation.models import ReconciliationItem, ReconciliationReport  # noqa: F401
from app.shared.models import AuditLog, ScheduledJob, Setting  # noqa: F401
