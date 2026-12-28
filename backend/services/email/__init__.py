"""Transactional email package for DataLens."""

from services.email.config import EmailSettings, get_email_settings
from services.email.fake_provider import FakeEmailProvider
from services.email.provider import (
    BaseEmailProvider,
    EmailConfigurationError,
    EmailDeliveryError,
)
from services.email.service import EmailService, get_email_service, set_email_service
from services.email.smtp_provider import SMTPEmailProvider

__all__ = [
    "BaseEmailProvider",
    "EmailConfigurationError",
    "EmailDeliveryError",
    "EmailService",
    "EmailSettings",
    "FakeEmailProvider",
    "SMTPEmailProvider",
    "get_email_service",
    "get_email_settings",
    "set_email_service",
]
