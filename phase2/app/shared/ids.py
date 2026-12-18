import uuid


def new_id() -> str:
    return uuid.uuid4().hex


def new_reference() -> str:
    """Payment reference shown to customers and sent to billers, e.g. PL3F9A0C21B7."""
    return "PL" + uuid.uuid4().hex[:10].upper()
