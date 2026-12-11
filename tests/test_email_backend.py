"""The Brevo email backend sends over HTTPS, so it works where SMTP ports are blocked (Render free plan)."""
import io
import json
import urllib.error
from unittest import mock

import pytest
from django.core import mail
from django.core.mail import EmailMultiAlternatives

from apps.accounts import services
from apps.core.email_backends import BREVO_URL, BrevoEmailBackend


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_sends_text_email_to_brevo(settings):
    settings.BREVO_API_KEY = "test-key"
    seen = {}

    def fake_urlopen(request, timeout):
        seen["url"], seen["headers"], seen["body"] = request.full_url, dict(request.header_items()), json.loads(request.data)
        return FakeResponse(b'{"messageId": "1"}')

    with mock.patch("urllib.request.urlopen", fake_urlopen):
        n = BrevoEmailBackend().send_messages([mail.EmailMessage("Hi", "Body text", "Called to Thrive <ctt@example.org>", ["Ann <ann@example.org>"])])
    assert n == 1 and seen["url"] == BREVO_URL
    assert seen["headers"]["Api-key"] == "test-key"
    assert seen["body"]["sender"] == {"email": "ctt@example.org", "name": "Called to Thrive"}
    assert seen["body"]["to"] == [{"email": "ann@example.org", "name": "Ann"}]
    assert seen["body"]["textContent"] == "Body text" and "htmlContent" not in seen["body"]


def test_html_alternative_is_sent_as_html(settings):
    settings.BREVO_API_KEY = "test-key"
    msg = EmailMultiAlternatives("Hi", "plain", "ctt@example.org", ["a@example.org"])
    msg.attach_alternative("<p>rich</p>", "text/html")
    payload = BrevoEmailBackend()._payload(msg)
    assert payload["htmlContent"] == "<p>rich</p>" and "textContent" not in payload


def test_missing_key_raises_unless_silent(settings):
    settings.BREVO_API_KEY = ""
    msg = mail.EmailMessage("Hi", "x", "ctt@example.org", ["a@example.org"])
    with pytest.raises(RuntimeError):
        BrevoEmailBackend().send_messages([msg])
    assert BrevoEmailBackend(fail_silently=True).send_messages([msg]) == 0


def test_brevo_error_is_raised(settings):
    settings.BREVO_API_KEY = "bad"
    err = urllib.error.HTTPError(BREVO_URL, 401, "Unauthorized", {}, io.BytesIO(b'{"message":"Key not found"}'))
    with mock.patch("urllib.request.urlopen", side_effect=err), pytest.raises(urllib.error.HTTPError):
        BrevoEmailBackend().send_messages([mail.EmailMessage("Hi", "x", "ctt@example.org", ["a@example.org"])])


@pytest.mark.django_db
def test_sign_up_survives_a_failed_verification_email(settings, client):
    settings.EMAIL_BACKEND = "apps.core.email_backends.BrevoEmailBackend"
    settings.BREVO_API_KEY = ""  # sending fails
    user = services.register_participant(full_name="Nora Nobody", email="nora@example.org", phone=None, password="Long-pass-123!")
    services.start_verification(user, "email")  # must not raise
