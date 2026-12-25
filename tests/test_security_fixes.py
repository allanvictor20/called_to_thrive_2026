"""Regression tests for the December 2026 security review."""
import io
import logging
import re

import pytest
from django.core import mail
from django.test import Client, RequestFactory
from PIL import Image

from apps.accounts import services
from apps.accounts.models import User
from apps.core.errors import Throttled, ValidationFailed
from apps.core.logfilters import RedactSecretLinks
from apps.core.ratelimit import client_ip

from .conftest import PASSWORD, make_user

pytestmark = pytest.mark.django_db
OWNER = "boss@example.org"
NEW = "Owner-picked-this-9"


def sign_up(email=OWNER):
    c = Client()
    c.post("/accounts/register/", {"full_name": "Someone", "email": email, "password": PASSWORD})
    return c, re.search(r"/accounts/verify/email/\S+", mail.outbox[-1].body).group()


def sign_in(contact, password=PASSWORD, **extra):
    return Client().post("/accounts/login/", {"contact": contact, "password": password}, **extra).status_code


class TestConfirmingAnEmail:
    @pytest.fixture(autouse=True)
    def _admin_email(self, settings):
        settings.ADMIN_EMAILS = [OWNER]

    def test_opening_the_link_elsewhere_confirms_nothing(self):
        stranger, link = sign_up()
        r = Client().get(link)
        assert r.status_code == 200 and b"I created this account" in r.content
        assert User.objects.get(email=OWNER).email_verified_at is None
        assert stranger.get("/admin-console/").status_code == 403

    def test_owner_takes_the_account_and_the_stranger_is_signed_out(self):
        stranger, link = sign_up()
        owner = Client()
        assert owner.post(link, {"action": "claim", "new_password": NEW, "confirm_password": NEW}).status_code == 302
        assert owner.get("/admin-console/").status_code == 200
        assert stranger.get("/admin-console/").status_code == 302  # back to sign in
        assert sign_in(OWNER) == 401 and sign_in(OWNER, NEW) == 302

    def test_password_confirms_on_another_device(self):
        _, link = sign_up()
        c = Client()
        assert c.post(link, {"action": "password", "password": "wrong"}).status_code == 422
        assert User.objects.get(email=OWNER).email_verified_at is None
        assert c.post(link, {"action": "password", "password": PASSWORD}).status_code == 302
        assert User.objects.get(email=OWNER).email_verified_at is not None
        assert c.get(link).status_code == 400  # single use

    def test_weak_or_mismatched_new_password_keeps_the_link_usable(self):
        _, link = sign_up()
        for one, two in (("123", "123"), (NEW, "different")):
            assert Client().post(link, {"action": "claim", "new_password": one, "confirm_password": two}).status_code == 422
        assert Client().get(link).status_code == 200


def test_next_must_be_a_page_on_this_site(client):
    client.force_login(make_user(email="n@example.org"))
    for bad in ("javascript:alert(1)", "https://evil.example/", "//evil.example"):
        r = client.get("/accounts/verify/", {"next": bad})
        assert b"evil" not in r.content and b"javascript:" not in r.content
    assert b'href="/join/"' in client.get("/accounts/verify/", {"next": "/join/"}).content


def test_every_inline_script_carries_the_policy_nonce(client):
    r = client.get("/accounts/login/")
    policy = r.headers["Content-Security-Policy"]
    nonce = re.search(r"'nonce-([^']+)'", policy).group(1)
    assert "unsafe-inline" not in policy.split("style-src")[0]
    tags = re.findall(r"<script(?![^>]*src=)([^>]*)>", r.content.decode())
    assert tags and all(f'nonce="{nonce}"' in t for t in tags)


def test_templates_have_no_code_the_policy_would_block(settings):
    for path in (settings.BASE_DIR / "templates").rglob("*.html"):
        text = path.read_text()
        assert not re.search(r"\son[a-z]+=[\"']|javascript:|<script>", text), path


class TestLimits:
    def test_visitors_are_told_apart_and_header_is_used_only_when_configured(self, settings):
        request = RequestFactory().get("/", REMOTE_ADDR="127.0.0.1", HTTP_CF_CONNECTING_IP="41.75.1.2", HTTP_X_FORWARDED_FOR="9.9.9.9")
        assert client_ip(request) == "127.0.0.1"
        settings.CLIENT_IP_HEADER = "CF-Connecting-IP"
        assert client_ip(request) == "41.75.1.2"

    def test_one_visitor_cannot_block_another(self, settings):
        settings.CLIENT_IP_HEADER = "CF-Connecting-IP"
        settings.RATE_LIMITS = {**settings.RATE_LIMITS, "login_ip": (3, 300)}
        make_user(email="fine@example.org")
        codes = [sign_in(f"no{i}@example.org", HTTP_CF_CONNECTING_IP="41.0.0.1") for i in range(4)]
        assert codes == [401, 401, 401, 429]
        assert sign_in("fine@example.org", HTTP_CF_CONNECTING_IP="102.0.0.9") == 302

    def test_successful_sign_ins_do_not_count(self, settings):
        settings.RATE_LIMITS = {**settings.RATE_LIMITS, "login_ip": (3, 300), "login": (3, 300)}
        make_user(email="again@example.org")
        assert [sign_in("again@example.org") for _ in range(6)] == [302] * 6

    def test_a_class_can_sign_up_from_one_address(self):
        for i in range(40):
            sign_up(f"pupil{i}@example.org")
        assert User.objects.filter(email__startswith="pupil").count() == 40

    def test_phone_number_spellings_share_one_limit(self):
        spellings = ["0772123456", "+256772123456", "256772123456", "0772 123456", "0772-123456", "00256772123456"]
        codes = [sign_in(s, "wrong") for s in spellings * 2]
        assert codes == [401] * 10 + [429] * 2

    def test_confirmation_emails_are_limited(self, client):
        client.force_login(make_user(email="v@example.org", verified=False))
        codes = [client.post("/accounts/verify/", {"action": "resend_email"}).status_code for _ in range(8)]
        assert len(mail.outbox) == 5 and codes[-1] == 429

    def test_reset_emails_are_limited_per_address(self, client):
        make_user(email="r@example.org")
        for _ in range(6):
            client.post("/accounts/password/reset/", {"email": "R@example.org"})
        assert len(mail.outbox) == 3

    def test_phone_code_guesses_are_limited(self):
        user = make_user(phone="+256700000009", verified=False)
        for _ in range(5):
            services.verify_phone_code(user, "x")
        with pytest.raises(Throttled):
            services.verify_phone_code(user, "x")

    def test_only_the_newest_phone_code_works(self, capsys):
        user = make_user(phone="+256700000008", verified=False)
        services.start_verification(user, "phone")
        services.start_verification(user, "phone")
        old, new = re.findall(r": (\d{6})", capsys.readouterr().out)
        assert old == new or services.verify_phone_code(user, old) is False
        assert services.verify_phone_code(user, new) is True


def test_phone_codes_are_never_printed_in_production(settings, capsys, client):
    settings.PHONE_OTP_BACKEND = ""
    user = make_user(phone="+256700000007", verified=False)
    services.start_verification(user, "phone")
    assert "code" not in capsys.readouterr().out
    client.force_login(user)
    assert b"not available yet" in client.get("/accounts/verify/").content


@pytest.mark.parametrize("path", ["/accounts/verify/email/SECRET/", "/accounts/password/reset/MQ/SECRET/", "/join/SECRET/"])
def test_logs_hide_secret_links(path):
    record = logging.LogRecord("django.request", logging.WARNING, "", 0, "%s: %s", ("Bad Request", path), None)
    RedactSecretLinks().filter(record)
    assert "SECRET" not in record.getMessage() and "<hidden>" in record.getMessage()


def test_access_log_has_no_address(settings):
    scope = {}
    exec((settings.BASE_DIR / "gunicorn.conf.py").read_text(), scope)
    assert not any(f"%({part})s" in scope["access_log_format"] for part in ("r", "U", "q", "f"))


def test_unlisted_picture_formats_are_never_opened():
    data = io.BytesIO()
    Image.new("RGB", (5, 5)).save(data, "GIF")
    data.size = data.tell()
    data.seek(0)
    with pytest.raises(ValidationFailed):
        services.process_photo(data)
