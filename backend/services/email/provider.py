"""Abstract base class for email delivery providers."""

from __future__ import annotations

from abc import ABC, abstractmethod


class EmailDeliveryError(Exception):
    """Raised when an email cannot be delivered due to connection, authentication, or SMTP error."""
    pass


class EmailConfigurationError(EmailDeliveryError):
    """Raised when email settings are missing or invalid."""
    pass


class BaseEmailProvider(ABC):
    """Abstract email provider interface."""

    @abstractmethod
    async def send_email(
        self,
        to_email: str,
        subject: str,
        text_content: str,
        html_content: str,
    ) -> None:
        """Deliver an email message asynchronously.

        Args:
            to_email: Recipient email address
            subject: Subject line
            text_content: Plain text body
            html_content: HTML formatted body

        Raises:
            EmailDeliveryError: When delivery fails
            EmailConfigurationError: When provider is improperly configured
        """
        pass

    async def send_otp(
        self, to_email: str, otp: str, purpose: str, subject: str, text_content: str, html_content: str
    ) -> None:
        """Deliver a one-time code; providers that own their wording override this."""
        await self.send_email(to_email, subject, text_content, html_content)

    @property
    @abstractmethod
    def is_configured(self) -> bool:
        """Check whether the provider is configured to send real emails."""
        pass
