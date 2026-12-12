"""Ways to become an administrator without the database connection string."""
import io

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.accounts import services
from apps.accounts.models import User, UserRole
from apps.core.errors import DomainError, Forbidden

pytestmark = pytest.mark.django_db
PASSWORD = "Long-test-pass-123!"


def person(email, verified=True):
    u = services.register_participant(full_name=email.split("@")[0].title(), email=email, phone=None, password=PASSWORD)
    if verified:
        u.email_verified_at = timezone.now()
        u.save(update_fields=["email_verified_at"])
    return User.objects.get(pk=u.pk)


def test_listed_verified_email_becomes_admin_on_sign_in(settings, client):
    settings.ADMIN_EMAILS = ["boss@example.org"]
    boss = person("boss@example.org")
    client.post("/accounts/login/", {"contact": "boss@example.org", "password": PASSWORD})
    assert User.objects.get(pk=boss.pk).is_admin
    assert client.get("/admin-console/").status_code == 200


def test_listed_but_unverified_email_does_not_become_admin(settings, client):
    settings.ADMIN_EMAILS = ["boss@example.org"]
    boss = person("boss@example.org", verified=False)
    client.post("/accounts/login/", {"contact": "boss@example.org", "password": PASSWORD})
    assert not User.objects.get(pk=boss.pk).is_admin


def test_unlisted_email_never_becomes_admin(settings, client):
    settings.ADMIN_EMAILS = ["boss@example.org"]
    other = person("other@example.org")
    client.post("/accounts/login/", {"contact": "other@example.org", "password": PASSWORD})
    assert not User.objects.get(pk=other.pk).is_admin


def test_sync_admins_command_grants_listed_verified_accounts(settings):
    settings.ADMIN_EMAILS = ["boss@example.org", "nobody@example.org"]
    boss = person("boss@example.org")
    call_command("sync_admins", stdout=io.StringIO())
    assert User.objects.get(pk=boss.pk).is_admin


def test_admin_adds_and_removes_an_administrator_from_the_page(admin, client_for):
    helper = person("helper@example.org")
    c = client_for(admin)
    assert c.get("/admin-console/administrators/").status_code == 200
    c.post("/admin-console/administrators/", {"action": "add", "email": "helper@example.org"})
    assert User.objects.get(pk=helper.pk).is_admin
    c.post("/admin-console/administrators/", {"action": "remove", "user": helper.pk})
    assert not User.objects.get(pk=helper.pk).is_admin


def test_adding_needs_an_existing_confirmed_account(admin):
    person("unconfirmed@example.org", verified=False)
    with pytest.raises(DomainError):
        services.grant_admin_by_email(admin, "unconfirmed@example.org")
    with pytest.raises(DomainError):
        services.grant_admin_by_email(admin, "missing@example.org")


def test_only_admins_can_add_admins_and_the_last_admin_stays(admin):
    plain = person("plain@example.org")
    with pytest.raises(Forbidden):
        services.grant_admin_by_email(plain, "plain@example.org")
    with pytest.raises(DomainError):
        services.revoke_admin(admin, admin)  # not yourself
    other = person("other@example.org")
    UserRole.objects.get_or_create(user=other, role="admin")
    UserRole.objects.filter(role="admin").exclude(user=other).delete()  # other is now the only admin
    other = User.objects.get(pk=other.pk)
    with pytest.raises(DomainError):
        services.revoke_admin(other, User.objects.get(pk=admin.pk))  # admin has no role any more; other is last


def test_render_listed_admin_cannot_be_removed_from_the_page(settings, admin):
    settings.ADMIN_EMAILS = ["boss@example.org"]
    boss = person("boss@example.org")
    services.apply_configured_admin(boss)
    with pytest.raises(DomainError):
        services.revoke_admin(admin, User.objects.get(pk=boss.pk))


def test_non_admins_cannot_open_the_page(client_for):
    plain = person("plain@example.org")
    assert client_for(plain).get("/admin-console/administrators/").status_code in {403, 404}
