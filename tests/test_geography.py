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
