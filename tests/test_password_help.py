"""Administrators help people back into their accounts, and sign-up problems leave a safe trace in the log."""
import logging

import pytest

from apps.accounts import services
from apps.accounts.models import UserRole
from apps.core.errors import Forbidden

from .conftest import PASSWORD, make_user

pytestmark = pytest.mark.django_db
NEW = "Fresh-mango-basket-77"


def url(person):
    return f"/admin-console/accounts/{person.pk}/password/"


def test_only_admins_reach_accounts_and_password_help(client, client_for):
    plain, other = make_user("Plain Person"), make_user("Other Person")
    c = client_for(plain)
    assert c.get("/admin-console/accounts/").status_code in {403, 404}
    assert c.post(url(other), {"action": "link"}).status_code in {403, 404}
    assert c.post(url(other), {"action": "set", "new_password": NEW, "confirm_password": NEW}).status_code in {403, 404}
    assert client.get("/admin-console/accounts/").status_code == 302
    other.refresh_from_db()
    assert other.check_password(PASSWORD)
    with pytest.raises(Forbidden):
        services.set_password_for(plain, other, NEW, NEW)


def test_search_by_name_email_and_local_phone(admin, client_for):
    make_user("Mary Search", phone="+256772123456")
    make_user("Peter Hidden", email="peter@example.org")
    c = client_for(admin)
    for q in ("mary", "0772 123456"):
        body = c.get("/admin-console/accounts/", {"q": q}).content.decode()
        assert "Mary Search" in body and "Peter Hidden" not in body
    assert "Peter Hidden" in c.get("/admin-console/accounts/", {"q": "peter@"}).content.decode()


def test_link_works_once_for_an_unverified_person(admin, client_for, client):
    person = make_user("Unverified", verified=False)
    link = client_for(admin).post(url(person), {"action": "link"}).context["reset_link"]
    path = link.replace("http://testserver", "")
    form = client.get(path, follow=True)
    client.post(form.redirect_chain[-1][0], {"new_password1": NEW, "new_password2": NEW})
    person.refresh_from_db()
    assert person.check_password(NEW) and person.email_verified_at is None
    assert b"not valid or has expired" in client.get(path, follow=True).content


def test_admin_sets_password_and_person_is_signed_out(admin, client_for):
    person = make_user("Set Forme")
    theirs = client_for(person)
    assert theirs.get("/accounts/profile/").status_code == 200
    r = client_for(admin).post(url(person), {"action": "set", "new_password": NEW, "confirm_password": NEW})
    assert r.status_code == 302
    person.refresh_from_db()
    assert person.check_password(NEW)
    assert theirs.get("/accounts/profile/").status_code == 302


@pytest.mark.parametrize("pw,again,field", [("short", "short", "new_password"), (NEW, "different", "confirm_password")])
def test_bad_new_password_is_refused(admin, client_for, pw, again, field):
    person = make_user()
    r = client_for(admin).post(url(person), {"action": "set", "new_password": pw, "confirm_password": again})
    assert r.status_code == 422 and field in r.context["errors"]
    person.refresh_from_db()
    assert person.check_password(PASSWORD)


def test_not_for_administrators_or_inactive_accounts(admin, client_for):
    boss = make_user("Second Boss", UserRole.ADMIN)
    gone = make_user("Gone")
    gone.status = "suspended"
    gone.save()
    c = client_for(admin)
    for target in (admin, boss, gone):
        r = c.post(url(target), {"action": "link"})
        assert r.status_code == 422 and "reset_link" not in r.context
        assert c.post(url(target), {"action": "set", "new_password": NEW, "confirm_password": NEW}).status_code == 422


def test_logs_name_the_fields_but_never_secrets(admin, client, client_for, monkeypatch):
    lines = []
    log = logging.getLogger("ctt.accounts")
    monkeypatch.setattr(log, "info", lambda msg, *a: lines.append(msg % a))
    make_user(email="taken@example.org")
    client.post("/accounts/register/", {"full_name": "A B", "email": "taken@example.org", "password": "12345"})
    person = make_user()
    c = client_for(admin)
    link = c.post(url(person), {"action": "link"}).context["reset_link"]
    c.post(url(person), {"action": "set", "new_password": NEW, "confirm_password": NEW})
    text = "\n".join(lines)
    assert "registration_rejected fields=email,password" in text
    assert "password_reset_link_created" in text and "password_changed" in text
    for secret in ("12345\n", "taken@example.org", NEW, link):
        assert secret not in text
