# DataLens OTP mailer (Google Apps Script)

Render Free blocks SMTP ports 25, 465 and 587, so the backend sends one-time codes over HTTPS to this web app,
which emails them with `MailApp` from the owner's personal Google account. Cost: $0.

**Request.** `POST` JSON `{timestamp, email, otp, purpose, signature}`. `signature` is the hex HMAC-SHA256 of
`timestamp\nemail\notp\npurpose` keyed with `DATALENS_MAILER_TOKEN`; the token itself is never sent.
**Response.** Always HTTP 200 after a redirect: `{"ok":true}` or `{"ok":false,"error":"<code>"}`.

**Button.** Email clients block scripts, so instead of a copy button the message links to the verify or reset page
with the email and code in the URL fragment. The page fills them in, clears the address bar, and waits for the user
to submit. The site address is the `SITE` constant in `Code.gs`.

## Deploy

1. In the `DataLens OTP Mailer` project, replace `Code.gs` and `appsscript.json` with the files in this folder
   (Project Settings → *Show "appsscript.json" manifest file in editor*).
2. Generate a token straight to the clipboard, so it is never displayed (PowerShell):
   `$b=[byte[]]::new(32); [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); -join ($b | % { $_.ToString('x2') }) | Set-Clipboard`
3. Paste it as Script Property `DATALENS_MAILER_TOKEN`, and as `DATALENS_MAILER_TOKEN` in Render → Environment.
4. Deploy → New deployment → Web app, *Execute as: Me*, *Who has access: Anyone*. The only permission requested is
   `script.send_mail` ("Send email as you"). It cannot read Gmail or Drive.
5. In Render set `EMAIL_PROVIDER=apps_script` and `DATALENS_MAILER_URL=<the /exec URL>`.

To change the code later, use Deploy → Manage deployments → Edit → *New version*, which keeps the URL.

## Limits

| Limit | Value |
| :--- | :--- |
| Google, personal account | 100 recipients per 24 h, shared with the owner's other scripts |
| All recipients | 90 per 24 h |
| One recipient | 10 per 24 h, and one per purpose every 45 s (the backend enforces 60 s on resend) |
| Clock skew | ±5 minutes; timestamps must increase per recipient, so requests cannot be replayed |

The counters are kept in Script Properties under `LockService`. Recipients are stored only as truncated SHA-256
hashes and are removed after 24 h.

## Rotate or roll back

- **Rotate:** repeat steps 2 and 3. Mail is refused as `unauthorized` until both sides match.
- **Stop all mail:** delete the Script Property, or Deploy → Manage deployments → Archive.
- **Roll back the backend:** remove `EMAIL_PROVIDER` in Render. Sign-up then reports that the email could not be sent,
  and Google Sign-In keeps working.

Tests: `node --test docs/deployment/apps-script-otp-mailer/Code.test.mjs` and `backend/tests/test_apps_script_email.py`.
