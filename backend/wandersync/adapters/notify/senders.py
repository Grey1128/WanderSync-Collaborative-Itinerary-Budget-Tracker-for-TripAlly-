"""Notification adapters implementing the NotificationSender port."""
from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from typing import Any

import requests

from ...domain.entities import Notification, User

log = logging.getLogger(__name__)


class SmtpEmailSender:
    channel = "email"

    def __init__(self, host: str, port: int, sender: str, username: str = "",
                 password: str = "", use_tls: bool = True,
                 smtp_factory: Any = smtplib.SMTP) -> None:
        self.host, self.port, self.sender = host, port, sender
        self.username, self.password, self.use_tls = username, password, use_tls
        self.smtp_factory = smtp_factory

    def send(self, user: User, n: Notification) -> bool:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.sender, user.email, n.subject
        msg.set_content(n.body)
        try:
            with self.smtp_factory(self.host, self.port, timeout=5) as smtp:
                if self.use_tls:
                    smtp.starttls()
                if self.username:
                    smtp.login(self.username, self.password)
                smtp.send_message(msg)
            return True
        except (OSError, smtplib.SMTPException) as exc:
            log.warning("Email to %s failed: %s", user.id, exc)
            return False


class FcmPushSender:
    """Firebase Cloud Messaging HTTP v1. ``token_lookup`` maps a user to their
    device token (stored client-side registration); ``auth_token`` is an
    OAuth2 access token for the service account."""
    channel = "push"

    def __init__(self, project_id: str, auth_token: str,
                 token_lookup: Any, http: Any = requests) -> None:
        self.url = f"https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"
        self.auth_token = auth_token
        self.token_lookup = token_lookup
        self.http = http

    def send(self, user: User, n: Notification) -> bool:
        token = self.token_lookup(user.id)
        if not token:
            return False
        body = {"message": {"token": token,
                            "notification": {"title": n.subject, "body": n.body}}}
        try:
            r = self.http.post(self.url, json=body, timeout=5,
                               headers={"Authorization": f"Bearer {self.auth_token}"})
            return bool(r.status_code == 200)
        except requests.RequestException as exc:
            log.warning("Push to %s failed: %s", user.id, exc)
            return False


class InMemorySender:
    """Records messages instead of sending; default in dev and tests."""

    def __init__(self, channel: str) -> None:
        self.channel = channel
        self.outbox: list[tuple[str, str, str]] = []

    def send(self, user: User, n: Notification) -> bool:
        self.outbox.append((user.email, n.subject, n.body))
        return True
