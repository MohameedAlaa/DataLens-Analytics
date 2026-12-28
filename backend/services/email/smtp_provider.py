"""Asynchronous SMTP email provider implementation using aiosmtplib."""

from __future__ import annotations

import asyncio
import logging
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr

import aiosmtplib

from services.email.config import EmailSettings
from services.email.provider import BaseEmailProvider, EmailConfigurationError, EmailDeliveryError

logger = logging.getLogger(__name__)


class SMTPEmailProvider(BaseEmailProvider):
    """Production SMTP provider delivering emails via aiosmtplib."""

    def __init__(self, settings: EmailSettings):
        self.settings = settings

    @property
    def is_configured(self) -> bool:
        return self.settings.is_configured

    async def send_email(
        self,
        to_email: str,
        subject: str,
        text_content: str,
        html_content: str,
    ) -> None:
        """Deliver email using configured asynchronous SMTP transport."""
        if not self.is_configured:
            logger.error("SMTP provider called but SMTP_HOST or SMTP_PORT is not configured.")
            raise EmailConfigurationError(
                "SMTP email delivery is not configured on this server."
            )

        # Build multipart/alternative message
        message = MIMEMultipart("alternative")
        message["Subject"] = subject
        message["From"] = formataddr((self.settings.smtp_from_name, self.settings.smtp_from_email))
        message["To"] = to_email

        # Attach text part then HTML part (standard MIME alternative preference order)
        part_text = MIMEText(text_content, "plain", "utf-8")
        part_html = MIMEText(html_content, "html", "utf-8")
        message.attach(part_text)
        message.attach(part_html)

        host = self.settings.smtp_host
        port = self.settings.smtp_port
        use_tls = self.settings.smtp_use_tls
        starttls = self.settings.smtp_starttls
        username = self.settings.smtp_username
        password = self.settings.smtp_password
        timeout = float(self.settings.smtp_timeout_seconds)

        try:
            logger.info(
                "Initiating asynchronous SMTP delivery to %s via %s:%d (TLS=%s, STARTTLS=%s)",
                to_email,
                host,
                port,
                use_tls,
                starttls,
            )

            # aiosmtplib.send handles connection, TLS negotiation, authentication, and QUIT cleanly
            await aiosmtplib.send(
                message,
                hostname=host,
                port=port,
                username=username,
                password=password,
                use_tls=use_tls,
                start_tls=starttls,
                timeout=timeout,
            )
            logger.info("Email delivered successfully to %s", to_email)

        except aiosmtplib.SMTPAuthenticationError as exc:
            logger.error("SMTP authentication failed for user on %s:%d: %s", host, port, exc.message)
            raise EmailDeliveryError("SMTP authentication failed with configured credentials.") from exc

        except (aiosmtplib.SMTPConnectError, aiosmtplib.SMTPServerDisconnected) as exc:
            logger.error("SMTP connection failed to %s:%d: %s", host, port, exc)
            raise EmailDeliveryError(f"Failed to connect to SMTP server {host}:{port}.") from exc

        except (asyncio.TimeoutError, aiosmtplib.SMTPTimeoutError) as exc:
            logger.error("SMTP delivery timed out after %.1fs to %s:%d", timeout, host, port)
            raise EmailDeliveryError(f"SMTP delivery timed out after {timeout} seconds.") from exc

        except aiosmtplib.SMTPException as exc:
            logger.error("SMTP protocol error during delivery: %s", exc)
            raise EmailDeliveryError(f"SMTP delivery failed: {exc.message if hasattr(exc, 'message') else str(exc)}") from exc

        except Exception as exc:
            logger.error("Unexpected error during SMTP delivery: %s", type(exc).__name__)
            raise EmailDeliveryError(f"Unexpected email delivery failure: {type(exc).__name__}") from exc
