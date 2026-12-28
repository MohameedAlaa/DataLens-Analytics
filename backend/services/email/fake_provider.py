"""Deterministic in-memory FakeEmailProvider for automated testing and local development."""

from __future__ import annotations

import asyncio
import re
from typing import Any, Dict, List, Optional

from services.email.provider import BaseEmailProvider, EmailDeliveryError


class FakeEmailProvider(BaseEmailProvider):
    """In-memory test email provider capturing messages for test verification."""

    def __init__(self):
        self.sent_messages: List[Dict[str, Any]] = []
        self.simulate_failure: bool = False
        self.simulate_timeout: bool = False

    @property
    def is_configured(self) -> bool:
        return True

    async def send_email(
        self,
        to_email: str,
        subject: str,
        text_content: str,
        html_content: str,
    ) -> None:
        """Simulate email delivery by capturing the payload in memory."""
        if self.simulate_timeout:
            await asyncio.sleep(0.05)
            raise EmailDeliveryError("Simulated email delivery timeout.")

        if self.simulate_failure:
            raise EmailDeliveryError("Simulated email delivery network failure.")

        message_record = {
            "to_email": to_email,
            "subject": subject,
            "text_content": text_content,
            "html_content": html_content,
        }
        self.sent_messages.append(message_record)

    def get_messages_for(self, email: str) -> List[Dict[str, Any]]:
        """Retrieve all sent messages addressed to a specific recipient."""
        norm_email = email.strip().lower()
        return [
            msg for msg in self.sent_messages
            if msg["to_email"].strip().lower() == norm_email
        ]

    def get_latest_otp(self, email: str) -> Optional[str]:
        """Extract the 6-digit OTP code from the most recent message to this recipient."""
        messages = self.get_messages_for(email)
        if not messages:
            return None
        last_message = messages[-1]
        # Match 6-digit numeric code in text or html content
        match = re.search(r"\b(\d{6})\b", last_message["text_content"])
        if match:
            return match.group(1)
        return None

    def clear(self) -> None:
        """Clear all in-memory captured messages."""
        self.sent_messages.clear()
        self.simulate_failure = False
        self.simulate_timeout = False
