from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field


@dataclass
class Config:
    DATABASE_URL: str = field(default_factory=lambda: os.getenv(
        "DATABASE_URL", "sqlite:///wandersync.db"))
    SECRET_KEY: str = field(default_factory=lambda: os.getenv(
        "SECRET_KEY", secrets.token_hex(32)))
    TOKEN_TTL_MINUTES: int = int(os.getenv("TOKEN_TTL_MINUTES", "120"))
    FX_API_KEY: str = os.getenv("FX_API_KEY", "")
    FX_MAX_AGE_HOURS: float = float(os.getenv("FX_MAX_AGE_HOURS", "168"))
    CORS_ORIGIN: str = os.getenv("CORS_ORIGIN", "http://localhost:5173")
    PUBLIC_URL: str = os.getenv("PUBLIC_URL", "http://localhost:5173")
    SMTP_HOST: str = os.getenv("SMTP_HOST", "")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER: str = os.getenv("SMTP_USER", "")
    SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")
    SMTP_FROM: str = os.getenv("SMTP_FROM", "no-reply@wandersync.local")
    FCM_PROJECT_ID: str = os.getenv("FCM_PROJECT_ID", "")
    FCM_TOKEN: str = os.getenv("FCM_TOKEN", "")
    LOGIN_ATTEMPTS_PER_MINUTE: int = 10
    TESTING: bool = False
