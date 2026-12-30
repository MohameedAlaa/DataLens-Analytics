"""Google Apps Script OTP mailer: signed request, failure mapping, and auth-flow behaviour."""

from __future__ import annotations

import json
import logging

import httpx
import pytest

from services.email import EmailConfigurationError, EmailDeliveryError, EmailService
from services.email.apps_script_provider import AppsScriptEmailProvider, sign_request
from services.email.config import EmailSettings, get_email_settings

URL = "https://script.google.com/macros/s/AKfycbTEST/exec"
TOKEN = "unit-test-mailer-token-0123456789abcdef"
OTP = "048213"


def _settings(**overrides) -> EmailSettings:
    return EmailSettings(**{"email_provider": "apps_script", "mailer_url": URL, "mailer_token": TOKEN, **overrides})


def _service(handler) -> EmailService:
    settings = _settings()
    provider = AppsScriptEmailProvider(settings, transport=httpx.MockTransport(handler))
    return EmailService(provider=provider, settings=settings)


def test_signature_matches_the_apps_script_implementation():
    # The same vector is asserted against Code.gs in docs/deployment/apps-script-otp-mailer/Code.test.mjs.
    assert sign_request(TOKEN, 1798600000000, "user@example.com", OTP, "email_verification") == VECTOR


VECTOR = "5100761c8b7344ad3fa353c6e3747bbf82d44fef301d2e25ae16090e725ebb91"


def test_environment_selects_the_apps_script_provider(monkeypatch):
    monkeypatch.setenv("EMAIL_PROVIDER", "apps_script")
    monkeypatch.setenv("DATALENS_MAILER_URL", URL)
    monkeypatch.setenv("DATALENS_MAILER_TOKEN", TOKEN)
    service = EmailService(settings=get_email_settings())
    assert isinstance(service.provider, AppsScriptEmailProvider)
    assert service.is_configured is True
    assert TOKEN not in repr(service.settings)


@pytest.mark.parametrize(
    "overrides",
    [
        {"mailer_url": None},
        {"mailer_token": None},
        {"mailer_token": "too-short"},
        {"mailer_url": URL.replace("https", "http")},
        {"mailer_url": "https://script.google.com.evil.test/macros/s/x/exec"},
        {"mailer_url": URL.replace("/exec", "/dev")},
    ],
)
@pytest.mark.asyncio
async def test_incomplete_or_unsafe_configuration_fails_closed(overrides):
    provider = AppsScriptEmailProvider(_settings(**overrides))
    assert provider.is_configured is False
    with pytest.raises(EmailConfigurationError):
        await provider.send_otp("user@example.com", OTP, "email_verification", "s", "t", "h")


@pytest.mark.parametrize(
    "method, purpose",
    [("send_verification_email", "email_verification"), ("send_password_reset_email", "password_reset")],
)
@pytest.mark.asyncio
async def test_sends_only_signed_minimal_fields_and_follows_googles_redirect(method, purpose, caplog):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "script.google.com":
            return httpx.Response(302, headers={"location": "https://script.googleusercontent.com/macros/echo?k=1"})
        return httpx.Response(200, json={"ok": True})

    with caplog.at_level(logging.DEBUG):
        await getattr(_service(handler), method)("user@example.com", OTP, user_name="<b>Name</b>")

    body = json.loads(seen[0].content)
    assert set(body) == {"timestamp", "email", "otp", "purpose", "signature"}
    assert body["purpose"] == purpose
    assert body["signature"] == sign_request(TOKEN, body["timestamp"], "user@example.com", OTP, purpose)
    assert TOKEN not in seen[0].content.decode() + str(seen[0].url) + str(seen[0].headers)
    assert seen[1].method == "GET" and seen[1].content == b""
    assert OTP not in caplog.text and TOKEN not in caplog.text


def _raise(exc):
    def handler(request):
        raise exc

    return handler


@pytest.mark.parametrize(
    "handler, expected",
    [
        (_raise(httpx.ReadTimeout("slow")), "timed out"),
        (_raise(httpx.ConnectError("down")), "could not reach"),
        (lambda r: httpx.Response(200, json={"ok": False, "error": "unauthorized"}), "unauthorized"),
        (lambda r: httpx.Response(200, json={"ok": False, "error": "rate_limited"}), "rate_limited"),
        (lambda r: httpx.Response(200, json={"ok": False, "error": "quota_exhausted"}), "quota_exhausted"),
        (lambda r: httpx.Response(200, json={"ok": False, "error": f"echo {OTP}"}), "invalid_response"),
        (lambda r: httpx.Response(200, json={"ok": "true"}), "invalid_response"),
        (lambda r: httpx.Response(200, json=[True]), "invalid_response"),
        (lambda r: httpx.Response(200, text="<html>Sign in</html>"), "invalid_response"),
        (lambda r: httpx.Response(500, json={"ok": True}), "invalid_response"),
    ],
)
@pytest.mark.asyncio
async def test_every_failure_raises_and_never_leaks_the_code(handler, expected, caplog):
    with caplog.at_level(logging.DEBUG), pytest.raises(EmailDeliveryError, match=f"(?i){expected}") as err:
        await _service(handler).send_verification_email("user@example.com", OTP)
    assert OTP not in str(err.value) + caplog.text


@pytest.mark.asyncio
async def test_generic_email_is_refused():
    with pytest.raises(EmailDeliveryError):
        await AppsScriptEmailProvider(_settings()).send_email("user@example.com", "s", "t", "h")
