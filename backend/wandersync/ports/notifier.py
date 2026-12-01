"""Outbound port for notifications (email / push)."""
from __future__ import annotations

from typing import Protocol

from ..domain.entities import Notification, User


class NotificationSender(Protocol):
    channel: str

    def send(self, user: User, notification: Notification) -> bool:
        """Deliver; return True on success. Must not raise for delivery errors."""
        ...
