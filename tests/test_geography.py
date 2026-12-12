"""Administrators can add, rename, move and delete regions and districts, without breaking anything that uses them."""
import pytest

from apps.core.errors import DomainError, Forbidden
from apps.programme import services as geo_services
from apps.programme.models import District, Region

pytestmark = pytest.mark.django_db


def test_renaming_and_moving_a_used_district_keeps_its_cohort(admin, geo, cohort):
    kampala = geo["kampala"]
    geo_services.update_district(admin, kampala, "Kampala Capital City", geo["eastern"])
    cohort.refresh_from_db()
    assert cohort.district.name == "Kampala Capital City" and cohort.district.region == geo["eastern"]


def test_a_used_district_cannot_be_deleted(admin, geo, cohort):
    with pytest.raises(DomainError, match="cannot be deleted"):
        geo_services.delete_district(admin, geo["kampala"])
    assert District.objects.filter(pk=geo["kampala"].pk).exists()


def test_an_unused_district_can_be_deleted(admin, geo):
    spare = geo_services.add_district(admin, geo["central"], "Mpigi")
    geo_services.delete_district(admin, spare)
    assert not District.objects.filter(pk=spare.pk).exists()


def test_a_region_with_districts_cannot_be_deleted_until_it_is_empty(admin, geo):
    with pytest.raises(DomainError):
        geo_services.delete_region(admin, geo["eastern"])
    geo_services.update_district(admin, geo["jinja"], "Jinja", geo["central"])  # move its only district out
    geo_services.delete_region(admin, Region.objects.get(pk=geo["eastern"].pk))
    assert not Region.objects.filter(name="Eastern").exists()


def test_duplicate_and_blank_names_are_refused(admin, geo):
    with pytest.raises(DomainError):
        geo_services.rename_region(admin, geo["eastern"], "central")
    with pytest.raises(DomainError):
        geo_services.add_district(admin, geo["eastern"], "KAMPALA")
    with pytest.raises(DomainError):
        geo_services.rename_region(admin, geo["eastern"], "   ")


def test_only_admins_can_change_geography(geo, lead):
    with pytest.raises(Forbidden):
        geo_services.rename_region(lead, geo["central"], "Middle")


def test_regions_page_edits_through_the_dialogs(admin, geo, client_for):
    c = client_for(admin)
    page = c.get("/admin-console/geography/")
    assert page.status_code == 200 and f'edit-district-{geo["kampala"].pk}'.encode() in page.content
    c.post("/admin-console/geography/", {"action": "rename_region", "region": geo["central"].pk, "name": "Central Region"})
    assert Region.objects.get(pk=geo["central"].pk).name == "Central Region"
    c.post("/admin-console/geography/", {"action": "update_district", "district": geo["jinja"].pk, "name": "Jinja City",
                                          "region": geo["eastern"].pk})
    assert District.objects.get(pk=geo["jinja"].pk).name == "Jinja City"


# ----------------------------------------------------------------- partners

from apps.programme.models import Partner  # noqa: E402


def test_admin_edits_a_partner_and_its_cohorts_follow(admin, geo, partner, cohort, client_for):
    c = client_for(admin)
    page = c.get(f"/admin-console/partners/{partner.pk}/")
    assert b"Edit partner details" in page.content
    c.post(f"/admin-console/partners/{partner.pk}/", {"action": "edit", "name": "Grace Church Ntinda",
                                                      "organisation_type": "church", "district": geo["jinja"].pk})
    partner.refresh_from_db()
    cohort.refresh_from_db()
    assert partner.name == "Grace Church Ntinda" and partner.district == geo["jinja"] and cohort.partner.name == "Grace Church Ntinda"


def test_partner_edit_errors_reopen_the_dialog(admin, partner, client_for):
    Partner.objects.create(name="Hillside School", organisation_type="school")
    page = client_for(admin).post(f"/admin-console/partners/{partner.pk}/", {"action": "edit", "name": "hillside school",
                                                                             "organisation_type": "church", "district": ""})
    assert page.status_code == 200 and b"already a partner with this name" in page.content and b"data-open" in page.content
    partner.refresh_from_db()
    assert partner.name == "Grace Community Church"


def test_partner_with_cohorts_cannot_be_deleted_but_can_be_archived(admin, partner, cohort):
    with pytest.raises(DomainError):
        geo_services.delete_partner(admin, partner)
    geo_services.set_partner_status(admin, partner, "archived")
    partner.refresh_from_db()
    assert partner.status == "archived"


def test_partner_added_by_mistake_can_be_deleted(admin, geo, client_for):
    spare = geo_services.add_partner(admin, "Typo Chruch", "church", geo["kampala"].pk)
    r = client_for(admin).post(f"/admin-console/partners/{spare.pk}/", {"action": "delete"})
    assert r.status_code == 302 and not Partner.objects.filter(pk=spare.pk).exists()


def test_duplicate_partner_names_are_refused_when_adding(admin, partner):
    with pytest.raises(DomainError):
        geo_services.add_partner(admin, "grace community church", "church", None)
