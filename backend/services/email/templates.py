"""Transactional email templates for DataLens with safe HTML escaping."""

from __future__ import annotations

import html
from typing import Optional, Tuple


def render_email_verification_template(
    otp: str, user_name: Optional[str] = None
) -> Tuple[str, str]:
    """Render plain-text and HTML templates for email verification.

    Returns:
        Tuple[str, str]: (plain_text, html_content)
    """
    safe_name = html.escape(user_name) if user_name else "there"
    safe_otp = html.escape(otp.strip())

    plain_text = f"""Hello {user_name or 'there'},

Welcome to DataLens Analytics!

Your email verification code is: {otp.strip()}

This code will expire in 10 minutes. For your security, do not share this code with anyone.

If you did not request this verification, please safely ignore this email.

— The DataLens Team
"""

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Verify your DataLens Email</title>
  <style>
    body {{
      margin: 0;
      padding: 0;
      background-color: #0c0d0e;
      color: #e6e8ec;
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
    }}
    .container {{
      max-width: 520px;
      margin: 40px auto;
      padding: 32px;
      background-color: #141618;
      border: 1px solid #23272d;
      border-radius: 16px;
    }}
    .brand {{
      display: flex;
      align-items: center;
      gap: 10px;
      margin-bottom: 24px;
    }}
    .brand-title {{
      font-size: 20px;
      font-weight: 700;
      color: #ffffff;
      letter-spacing: -0.02em;
    }}
    .brand-accent {{
      color: #00d084;
    }}
    .heading {{
      font-size: 22px;
      font-weight: 600;
      color: #f3f4f6;
      margin: 0 0 12px 0;
    }}
    .paragraph {{
      font-size: 14px;
      line-height: 1.6;
      color: #9ca3af;
      margin: 0 0 24px 0;
    }}
    .code-box {{
      background-color: #1b1e22;
      border: 1px solid #2d333b;
      border-radius: 12px;
      padding: 20px;
      text-align: center;
      margin: 24px 0;
    }}
    .code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 32px;
      font-weight: 800;
      letter-spacing: 8px;
      color: #00d084;
      margin: 0;
    }}
    .expiry {{
      font-size: 12px;
      color: #6b7280;
      margin-top: 8px;
    }}
    .footer {{
      margin-top: 32px;
      padding-top: 20px;
      border-top: 1px solid #23272d;
      font-size: 12px;
      color: #6b7280;
      line-height: 1.5;
    }}
  </style>
</head>
<body>
  <div class="container">
    <div class="brand">
      <span class="brand-title">DataLens<span class="brand-accent">.</span></span>
    </div>
    <h1 class="heading">Verify your email address</h1>
    <p class="paragraph">Hello {safe_name},</p>
    <p class="paragraph">Thank you for joining DataLens Analytics. Use the verification code below to confirm your email and activate your account:</p>
    <div class="code-box">
      <div class="code">{safe_otp}</div>
      <div class="expiry">Expires in 10 minutes • Single-use code</div>
    </div>
    <p class="paragraph">For your security, never share this code with anyone. If you didn't create an account with DataLens, you can safely ignore this email.</p>
    <div class="footer">
      DataLens Analytics — Deterministic Analysis & AI Data Intelligence<br>
      This is an automated security notification.
    </div>
  </div>
</body>
</html>
"""
    return plain_text, html_content


def render_password_reset_template(
    otp: str, user_name: Optional[str] = None
) -> Tuple[str, str]:
    """Render plain-text and HTML templates for password reset.

    Returns:
        Tuple[str, str]: (plain_text, html_content)
    """
    safe_name = html.escape(user_name) if user_name else "there"
    safe_otp = html.escape(otp.strip())

    plain_text = f"""Hello {user_name or 'there'},

We received a request to reset your DataLens password.

Your password reset code is: {otp.strip()}

This code will expire in 10 minutes. For your security, do not share this code with anyone.

If you did not request a password reset, please secure your account immediately or ignore this email.

— The DataLens Team
"""

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Reset your DataLens Password</title>
  <style>
    body {{
      margin: 0;
      padding: 0;
      background-color: #0c0d0e;
      color: #e6e8ec;
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
    }}
    .container {{
      max-width: 520px;
      margin: 40px auto;
      padding: 32px;
      background-color: #141618;
      border: 1px solid #23272d;
      border-radius: 16px;
    }}
    .brand {{
      display: flex;
      align-items: center;
      gap: 10px;
      margin-bottom: 24px;
    }}
    .brand-title {{
      font-size: 20px;
      font-weight: 700;
      color: #ffffff;
      letter-spacing: -0.02em;
    }}
    .brand-accent {{
      color: #00d084;
    }}
    .heading {{
      font-size: 22px;
      font-weight: 600;
      color: #f3f4f6;
      margin: 0 0 12px 0;
    }}
    .paragraph {{
      font-size: 14px;
      line-height: 1.6;
      color: #9ca3af;
      margin: 0 0 24px 0;
    }}
    .code-box {{
      background-color: #1b1e22;
      border: 1px solid #2d333b;
      border-radius: 12px;
      padding: 20px;
      text-align: center;
      margin: 24px 0;
    }}
    .code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 32px;
      font-weight: 800;
      letter-spacing: 8px;
      color: #00d084;
      margin: 0;
    }}
    .expiry {{
      font-size: 12px;
      color: #6b7280;
      margin-top: 8px;
    }}
    .footer {{
      margin-top: 32px;
      padding-top: 20px;
      border-top: 1px solid #23272d;
      font-size: 12px;
      color: #6b7280;
      line-height: 1.5;
    }}
  </style>
</head>
<body>
  <div class="container">
    <div class="brand">
      <span class="brand-title">DataLens<span class="brand-accent">.</span></span>
    </div>
    <h1 class="heading">Reset your password</h1>
    <p class="paragraph">Hello {safe_name},</p>
    <p class="paragraph">We received a request to reset your password for DataLens Analytics. Use the verification code below to authorize the reset:</p>
    <div class="code-box">
      <div class="code">{safe_otp}</div>
      <div class="expiry">Expires in 10 minutes • Single-use code</div>
    </div>
    <p class="paragraph">If you did not initiate this request, your password has not been changed. You can safely ignore this message.</p>
    <div class="footer">
      DataLens Analytics — Deterministic Analysis & AI Data Intelligence<br>
      This is an automated security notification.
    </div>
  </div>
</body>
</html>
"""
    return plain_text, html_content
