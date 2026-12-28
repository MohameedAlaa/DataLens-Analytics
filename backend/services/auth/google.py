"""Google ID token verification service and identity payload modeling."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from core.auth.config import auth_settings

logger = logging.getLogger(__name__)

ALLOWED_GOOGLE_ISSUERS = ["accounts.google.com", "https://accounts.google.com"]


class GoogleAuthError(Exception):
    """Raised when Google ID token verification fails."""
    pass


class GoogleUserInfo(BaseModel):
    """Verified Google identity payload."""

    sub: str = Field(..., description="Stable Google subject identifier")
    email: str = Field(..., description="Normalized email address from Google token")
    email_verified: bool = Field(..., description="Whether Google verified this email")
    name: Optional[str] = Field(default=None, description="Display name from Google")
    picture: Optional[str] = Field(default=None, description="Profile avatar URL")


class GoogleTokenVerifier:
    """Verifies Google ID tokens using google-auth library."""

    def __init__(self, client_id: Optional[str] = None):
        self.client_id = client_id or auth_settings.google_client_id

    @property
    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_id.strip())

    def verify(self, id_token_str: str) -> GoogleUserInfo:
        """Verify Google ID token cryptographically and validate claims."""
        if not id_token_str or not isinstance(id_token_str, str):
            raise GoogleAuthError("Missing or malformed Google ID token.")

        if not self.is_configured:
            raise GoogleAuthError("Google Sign-In is not configured on this server.")

        from google.auth.transport import requests as google_requests
        from google.oauth2 import id_token

        try:
            request = google_requests.Request()
            payload: Dict[str, Any] = id_token.verify_oauth2_token(
                id_token_str,
                request,
                audience=self.client_id,
            )
        except Exception as exc:
            logger.warning("Google ID token verification failed: %s", type(exc).__name__)
            raise GoogleAuthError(f"Google token verification failed: {str(exc)}") from exc

        # Verify issuer
        issuer = payload.get("iss")
        if issuer not in ALLOWED_GOOGLE_ISSUERS:
            raise GoogleAuthError(f"Untrusted Google token issuer: {issuer}")

        # Verify sub
        sub = payload.get("sub")
        if not sub:
            raise GoogleAuthError("Google token missing 'sub' claim.")

        # Verify email and email_verified
        email = payload.get("email")
        if not email:
            raise GoogleAuthError("Google token missing 'email' claim.")

        email_verified = payload.get("email_verified", False)
        if not email_verified:
            raise GoogleAuthError("Google email is not verified by Google.")

        return GoogleUserInfo(
            sub=str(sub),
            email=str(email).strip().lower(),
            email_verified=bool(email_verified),
            name=payload.get("name"),
            picture=payload.get("picture"),
        )


class FakeGoogleTokenVerifier(GoogleTokenVerifier):
    """Deterministic in-memory fixture verifier for tests."""

    def __init__(self, fixtures: Optional[Dict[str, GoogleUserInfo]] = None):
        super().__init__(client_id="test-google-client-id")
        self.fixtures: Dict[str, GoogleUserInfo] = fixtures or {}
        self.fail_all: bool = False

    def add_fixture(self, token: str, user_info: GoogleUserInfo) -> None:
        self.fixtures[token] = user_info

    def verify(self, id_token_str: str) -> GoogleUserInfo:
        if self.fail_all:
            raise GoogleAuthError("Simulated Google token verification failure.")
        if id_token_str not in self.fixtures:
            raise GoogleAuthError(f"Unrecognized test Google ID token: {id_token_str}")
        return self.fixtures[id_token_str]


_verifier_instance: Optional[GoogleTokenVerifier] = None


def get_google_verifier() -> GoogleTokenVerifier:
    """Retrieve the active GoogleTokenVerifier instance."""
    global _verifier_instance
    if _verifier_instance is None:
        _verifier_instance = GoogleTokenVerifier()
    return _verifier_instance


def set_google_verifier(verifier: Optional[GoogleTokenVerifier]) -> None:
    """Override the active GoogleTokenVerifier (for testing)."""
    global _verifier_instance
    _verifier_instance = verifier
