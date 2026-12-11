"""Send email through Brevo's web API (HTTPS) instead of SMTP.

Some hosts block the SMTP ports (25, 465, 587); Render's free web services do. Web
requests on port 443 are not blocked, so this backend still works there.

Settings:
    EMAIL_BACKEND = "apps.core.email_backends.BrevoEmailBackend"
    BREVO_API_KEY = "<key from Brevo: SMTP & API > API keys>"
    DEFAULT_FROM_EMAIL = "Called to Thrive <a-sender-you-verified-in-brevo@example.org>"
"""
import json
import logging
import urllib.error
import urllib.request
from email.utils import parseaddr

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

logger = logging.getLogger("ctt.email")

BREVO_URL = "https://api.brevo.com/v3/smtp/email"


def _person(address: str) -> dict:
    name, email = parseaddr(address)
    return {"email": email, "name": name} if name else {"email": email}


class BrevoEmailBackend(BaseEmailBackend):
    def __init__(self, fail_silently=False, api_key=None, timeout=15, **kwargs):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.api_key = api_key or getattr(settings, "BREVO_API_KEY", "")
        self.timeout = timeout

    def _payload(self, message) -> dict:
        body = {
            "sender": _person(message.from_email or settings.DEFAULT_FROM_EMAIL),
            "to": [_person(a) for a in message.to],
            "subject": message.subject,
        }
        if message.cc:
            body["cc"] = [_person(a) for a in message.cc]
        if message.bcc:
            body["bcc"] = [_person(a) for a in message.bcc]
        if message.reply_to:
            body["replyTo"] = _person(message.reply_to[0])
        html = next((content for content, mime in getattr(message, "alternatives", []) if mime == "text/html"), None)
        if html is not None:
            body["htmlContent"] = html
        elif message.content_subtype == "html":
            body["htmlContent"] = message.body
        else:
            body["textContent"] = message.body
        return body

    def send_messages(self, email_messages) -> int:
        if not email_messages:
            return 0
        if not self.api_key:
            if self.fail_silently:
                return 0
            raise RuntimeError("BREVO_API_KEY is not set, so email cannot be sent.")
        sent = 0
        for message in email_messages:
            if not message.recipients():
                continue
            request = urllib.request.Request(
                BREVO_URL,
                data=json.dumps(self._payload(message)).encode("utf-8"),
                headers={"api-key": self.api_key, "accept": "application/json", "content-type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310 - fixed https URL
                    response.read()
                sent += 1
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:300]
                logger.error("brevo_send_failed status=%s detail=%s", exc.code, detail)
                if not self.fail_silently:
                    raise
            except (urllib.error.URLError, TimeoutError) as exc:
                logger.error("brevo_send_failed error=%s", exc)
                if not self.fail_silently:
                    raise
        return sent
