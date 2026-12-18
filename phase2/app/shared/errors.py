"""Errors shared by all modules. app/main.py turns them into HTTP status codes."""


class NotFound(Exception):
    """Something the caller asked for does not exist (HTTP 404)."""


class BusinessError(Exception):
    """The request breaks a business rule or has bad input (HTTP 400)."""


class Conflict(Exception):
    """The request clashes with the current state of the data (HTTP 409)."""
