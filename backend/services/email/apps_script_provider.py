"""OTP delivery over HTTPS through the DataLens Google Apps Script web app.

Render Free blocks SMTP ports. The script (docs/deployment/apps-script-otp-mailer) owns the message
wording, so only the recipient, code and purpose are sent, signed with a shared token.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import time
from typing import Optional

import httpx

from services.email.config import EmailSettings
from services.email.provider import BaseEmailProvider, EmailConfigurationError, EmailDeliveryError

logger = logging.getLogger(__name__)

_WEB_APP_URL = re.compile(r"https://script\.google\.com/macros/s/[\w-]+/exec")
_TIMEOUT_SECONDS = 25.0  # the script itself waits up to 10 s for its lock
_KNOWN_ERRORS = frozenset({
    "unauthorized", "invalid_request", "invalid_email", "invalid_otp", "invalid_purpose",
    "replayed", "rate_limited", "quota_exhausted", "busy", "send_failed",
})


def sign_request(token: str, timestamp: int, email: str, otp: str, purpose: str) -> str:
    """HMAC-SHA256 that Code.gs recomputes; keep both sides in step."""
    message = "\n".join((str(timestamp), email, otp, purpose))
    return hmac.new(token.encode(), message.encode(), hashlib.sha256).hexdigest()


class AppsScriptEmailProvider(BaseEmailProvider):
    """Delivers DataLens one-time codes, and nothing else, through Google Apps Script."""

    def __init__(self, settings: EmailSettings, transport: Optional[httpx.AsyncBaseTransport] = None):
        self.settings = settings
        self._transport = transport

    @property
    def is_configured(self) -> bool:
        return bool(_WEB_APP_URL.fullmatch(self.settings.mailer_url or "")) and len(self.settings.mailer_token or "") >= 32

    async def send_email(self, to_email: str, subject: str, text_content: str, html_content: str) -> None:
        raise EmailDeliveryError("The Apps Script mailer only sends one-time codes.")

    async def send_otp(
        self, to_email: str, otp: str, purpose: str, subject: str, text_content: str, html_content: str
    ) -> None:
        if not self.is_configured:
            logger.error("DATALENS_MAILER_URL or DATALENS_MAILER_TOKEN is missing or invalid.")
            raise EmailConfigurationError("Email delivery is not configured on this server.")

        timestamp = int(time.time() * 1000)
        payload = {
            "timestamp": timestamp,
            "email": to_email,
            "otp": otp,
            "purpose": purpose,
            "signature": sign_request(self.settings.mailer_token, timestamp, to_email, otp, purpose),
        }
        try:
            # Apps Script answers a POST with a redirect to the one-time URL that holds the response.
            async with httpx.AsyncClient(
                timeout=_TIMEOUT_SECONDS, follow_redirects=True, transport=self._transport
            ) as client:
                response = await client.post(self.settings.mailer_url, json=payload)
        except httpx.TimeoutException as exc:
            raise EmailDeliveryError("The Apps Script mailer timed out.") from exc
        except httpx.HTTPError as exc:
            raise EmailDeliveryError(f"Could not reach the Apps Script mailer ({type(exc).__name__}).") from exc

        try:
            body = response.json() if response.status_code == 200 else None
        except ValueError:
            body = None
        if isinstance(body, dict) and body.get("ok") is True:
            return
        error = body.get("error") if isinstance(body, dict) else None
        if not isinstance(error, str) or error not in _KNOWN_ERRORS:
            error = "invalid_response"
        raise EmailDeliveryError(f"The Apps Script mailer refused the message: {error}.")
