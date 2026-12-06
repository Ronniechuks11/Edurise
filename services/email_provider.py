import json
import smtplib
import ssl
from email.message import EmailMessage
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class EmailDeliveryError(RuntimeError):
    pass


def provider_configuration(app):
    provider = (app.config.get("MAIL_PROVIDER") or "").strip().lower()
    if provider not in {"smtp", "resend"}:
        return {"configured": False, "provider": provider or "not configured", "reason": "Choose smtp or resend."}
    if provider == "resend":
        configured = bool(app.config.get("RESEND_API_KEY") and app.config.get("MAIL_DEFAULT_SENDER"))
    else:
        configured = bool(
            app.config.get("SMTP_HOST") and app.config.get("SMTP_USERNAME")
            and app.config.get("SMTP_PASSWORD") and app.config.get("MAIL_DEFAULT_SENDER")
        )
    return {"configured": configured, "provider": provider, "reason": "Ready" if configured else "Missing provider credentials or sender identity."}


def send_email(app, *, to_email, subject, html_body, text_body, sender_name=None, sender_email=None, headers=None, idempotency_key=None):
    """Deliver one message via Resend or SMTP; never silently fall back to fake delivery."""
    state = provider_configuration(app)
    if not state["configured"]:
        raise EmailDeliveryError("Email provider is not configured. Set MAIL_PROVIDER and valid credentials.")

    sender = (sender_email or app.config.get("MAIL_DEFAULT_SENDER") or "").strip()
    display = (sender_name or app.config.get("MAIL_DEFAULT_NAME") or "EduRise").strip()
    if "\n" in sender or "\r" in sender or "\n" in display or "\r" in display:
        raise EmailDeliveryError("Invalid sender identity.")

    provider = state["provider"]
    if provider == "resend":
        payload = {
            "from": f"{display} <{sender}>",
            "to": [to_email],
            "subject": subject,
            "html": html_body,
            "text": text_body,
        }
        if headers:
            payload["headers"] = headers
        request_headers = {
            "Authorization": f"Bearer {app.config['RESEND_API_KEY']}",
            "Content-Type": "application/json",
        }
        if idempotency_key:
            request_headers["Idempotency-Key"] = idempotency_key
        req = Request("https://api.resend.com/emails", data=json.dumps(payload).encode("utf-8"), headers=request_headers, method="POST")
        try:
            with urlopen(req, timeout=25) as response:
                result = json.loads(response.read().decode("utf-8"))
                return str(result.get("id") or "")
        except (HTTPError, URLError, TimeoutError, ValueError) as exc:
            detail = ""
            if isinstance(exc, HTTPError):
                try:
                    detail = exc.read().decode("utf-8", "replace")[:500]
                except Exception:
                    pass
            raise EmailDeliveryError(f"Resend delivery failed: {detail or str(exc)}") from exc

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = f"{display} <{sender}>"
    message["To"] = to_email
    if idempotency_key:
        message["Message-ID"] = f"<{idempotency_key}@edurise.local>"
    if headers:
        for key, value in headers.items():
            if key.lower() not in {"to", "from", "subject", "bcc", "cc"}:
                message[key] = value
    message.set_content(text_body or "Please view this message in an HTML-capable email client.")
    message.add_alternative(html_body, subtype="html")
    host = app.config["SMTP_HOST"]
    port = int(app.config.get("SMTP_PORT") or 587)
    timeout = int(app.config.get("SMTP_TIMEOUT") or 25)
    try:
        if app.config.get("SMTP_USE_SSL"):
            with smtplib.SMTP_SSL(host, port, timeout=timeout, context=ssl.create_default_context()) as smtp:
                smtp.login(app.config["SMTP_USERNAME"], app.config["SMTP_PASSWORD"])
                smtp.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=timeout) as smtp:
                smtp.ehlo()
                if app.config.get("SMTP_USE_TLS", True):
                    smtp.starttls(context=ssl.create_default_context())
                    smtp.ehlo()
                smtp.login(app.config["SMTP_USERNAME"], app.config["SMTP_PASSWORD"])
                smtp.send_message(message)
        return message.get("Message-ID", "")
    except (smtplib.SMTPException, OSError, TimeoutError) as exc:
        raise EmailDeliveryError(f"SMTP delivery failed: {exc}") from exc
