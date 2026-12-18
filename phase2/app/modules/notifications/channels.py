"""Notification channels. Each channel has the same method send(recipient, message)."""

import logging

import httpx

from app.config import settings

log = logging.getLogger("paylink.notifications")


class ChannelError(Exception):
    """The provider did not accept the message."""


class SmsChannel:
    """Calls the SMS provider over HTTP (the mock server can be told to be down)."""

    def send(self, recipient: str, message: str) -> None:
        try:
            response = httpx.post(settings.sms_provider_url, json={"to": recipient, "message": message}, timeout=5)
        except httpx.HTTPError as exc:
            raise ChannelError(f"SMS provider unreachable: {exc}") from exc
        if response.status_code != 200:
            raise ChannelError(f"SMS provider answered HTTP {response.status_code}")


class PushChannel:
    """Simulated push service: writes to the log. Always succeeds."""

    def send(self, recipient: str, message: str) -> None:
        log.info("PUSH to %s: %s", recipient, message)


class EmailChannel:
    """Simulated e-mail: writes to the log. Always succeeds."""

    def send(self, recipient: str, message: str) -> None:
        log.info("EMAIL to %s: %s", recipient, message)


CHANNELS = {"sms": SmsChannel(), "push": PushChannel(), "email": EmailChannel()}
