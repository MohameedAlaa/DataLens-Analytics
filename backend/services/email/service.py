"""Email service orchestrating templates and delivery providers."""

from __future__ import annotations

import logging
from typing import Optional

from config import settings as app_settings
from services.email.apps_script_provider import AppsScriptEmailProvider
from services.email.config import EmailSettings, get_email_settings
from services.email.fake_provider import FakeEmailProvider
from services.email.provider import BaseEmailProvider, EmailConfigurationError, EmailDeliveryError
from services.email.smtp_provider import SMTPEmailProvider
from services.email.templates import (
    render_email_verification_template,
    render_password_reset_template,
)

logger = logging.getLogger(__name__)

_global_email_service: Optional[EmailService] = None


class EmailService:
    """High-level transactional email service."""

    def __init__(
        self,
        provider: Optional[BaseEmailProvider] = None,
        settings: Optional[EmailSettings] = None,
    ):
        self.settings = settings or get_email_settings()
        if provider is not None:
            if getattr(app_settings, "is_production", False) and isinstance(provider, FakeEmailProvider):
                raise EmailConfigurationError(
                    "Fake email provider is strictly disallowed in production environment. "
                    "Configure valid SMTP settings."
                )
            self.provider = provider
        elif self.settings.email_provider.lower() == "fake":
            if getattr(app_settings, "is_production", False):
                logger.error("Attempted to initialize FakeEmailProvider in production environment!")
                raise EmailConfigurationError(
                    "Fake email provider is strictly disallowed in production environment. "
                    "Configure valid SMTP settings."
                )
            self.provider = FakeEmailProvider()
        elif self.settings.email_provider.lower() == "apps_script":
            self.provider = AppsScriptEmailProvider(self.settings)
        else:
            self.provider = SMTPEmailProvider(self.settings)

    @property
    def is_configured(self) -> bool:
        """Indicate whether the underlying provider is configured."""
        return self.provider.is_configured

    async def send_verification_email(
        self,
        to_email: str,
        otp: str,
        user_name: Optional[str] = None,
    ) -> None:
        """Send 6-digit email verification code."""
        subject = "Verify your DataLens email address"
        text_body, html_body = render_email_verification_template(otp, user_name=user_name)
        await self.provider.send_otp(
            to_email=to_email,
            otp=otp,
            purpose="email_verification",
            subject=subject,
            text_content=text_body,
            html_content=html_body,
        )

    async def send_password_reset_email(
        self,
        to_email: str,
        otp: str,
        user_name: Optional[str] = None,
    ) -> None:
        """Send 6-digit password reset code."""
        subject = "Reset your DataLens password"
        text_body, html_body = render_password_reset_template(otp, user_name=user_name)
        await self.provider.send_otp(
            to_email=to_email,
            otp=otp,
            purpose="password_reset",
            subject=subject,
            text_content=text_body,
            html_content=html_body,
        )


def get_email_service() -> EmailService:
    """Retrieve or initialize the global EmailService singleton."""
    global _global_email_service
    if _global_email_service is None:
        _global_email_service = EmailService()
    return _global_email_service


def set_email_service(service: Optional[EmailService]) -> None:
    """Override or reset the global EmailService singleton (primarily for tests)."""
    global _global_email_service
    _global_email_service = service
