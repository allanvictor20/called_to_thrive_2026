"""Regions and districts: add, rename, move and delete.

A district that a partner, cohort or participant points to can be renamed or moved to
another region (everything that uses it follows), but not deleted. A region can only be
deleted once it has no districts.
"""
import logging

from django.db import IntegrityError, transaction

from apps.core.errors import Forbidden, NotFound, ValidationFailed

from .models import District, Region

logger = logging.getLogger("ctt.programme")


def _require_admin(actor):
    if not actor.is_admin:
        raise Forbidden("Only administrators can change regions and districts.")


def _clean_name(name: str, what: str) -> str:
    name = " ".join((name or "").split())
    if not name:
        raise ValidationFailed(f"Enter the {what} name.", fields={"name": "Enter a name."})
    if len(name) > 100:
        raise ValidationFailed("Keep the name under 100 characters.", fields={"name": "Too long."})
    return name


def district_usage(district: District) -> dict:
    from apps.accounts.models import ParticipantProfile
    from apps.cohorts.models import Cohort

    return {
        "partners": district.partners.count(),
        "cohorts": Cohort.objects.filter(district=district).count(),
        "participants": ParticipantProfile.objects.filter(district=district).count(),
    }


def usage_text(usage: dict) -> str:
    parts = [f"{n} {label if n != 1 else label[:-1]}" for label, n in usage.items() if n]
    return ", ".join(parts)


@transaction.atomic
def add_region(actor, name: str) -> Region:
    _require_admin(actor)
    name = _clean_name(name, "region")
    if Region.objects.filter(name__iexact=name).exists():
        raise ValidationFailed(f"There is already a region called {name}.", fields={"name": "Already exists."})
    return Region.objects.create(name=name)


@transaction.atomic
def rename_region(actor, region: Region, name: str) -> Region:
    _require_admin(actor)
    name = _clean_name(name, "region")
    if Region.objects.filter(name__iexact=name).exclude(pk=region.pk).exists():
        raise ValidationFailed(f"There is already a region called {name}.", fields={"name": "Already exists."})
    region.name = name
    region.save(update_fields=["name", "updated_at"])
    logger.info("region_renamed region=%s by=%s", region.pk, actor.pk)
    return region


@transaction.atomic
def delete_region(actor, region: Region) -> None:
    _require_admin(actor)
    if region.districts.exists():
        raise ValidationFailed(f"{region.name} still has districts. Move them to another region or delete them first.")
    region.delete()
    logger.info("region_deleted region=%s by=%s", region.pk, actor.pk)


@transaction.atomic
def add_district(actor, region: Region | None, name: str) -> District:
    _require_admin(actor)
    if region is None:
        raise ValidationFailed("Choose a region.", fields={"region": "Choose a region."})
    name = _clean_name(name, "district")
    if District.objects.filter(name__iexact=name).exists():
        raise ValidationFailed(f"There is already a district called {name}.", fields={"name": "Already exists."})
    return District.objects.create(region=region, name=name)


@transaction.atomic
def update_district(actor, district: District, name: str, region: Region | None) -> District:
    """Rename a district or move it to another region. Partners, cohorts and reports follow automatically."""
    _require_admin(actor)
    if region is None:
        raise ValidationFailed("Choose a region.", fields={"region": "Choose a region."})
    name = _clean_name(name, "district")
    if District.objects.filter(name__iexact=name).exclude(pk=district.pk).exists():
        raise ValidationFailed(f"There is already a district called {name}.", fields={"name": "Already exists."})
    district.name, district.region = name, region
    try:
        district.save(update_fields=["name", "region", "updated_at"])
    except IntegrityError as exc:
        raise ValidationFailed(f"There is already a district called {name} in {region.name}.") from exc
    logger.info("district_updated district=%s by=%s", district.pk, actor.pk)
    return district


@transaction.atomic
def delete_district(actor, district: District) -> None:
    _require_admin(actor)
    used = usage_text(district_usage(district))
    if used:
        raise ValidationFailed(f"{district.name} is used by {used}, so it cannot be deleted. You can rename it or move it instead.")
    district.delete()
    logger.info("district_deleted district=%s by=%s", district.pk, actor.pk)


def get_region(pk) -> Region:
    region = Region.objects.filter(pk=pk).first() if pk else None
    if region is None:
        raise NotFound("Region not found.")
    return region


def get_district(pk) -> District:
    district = District.objects.filter(pk=pk).select_related("region").first() if pk else None
    if district is None:
        raise NotFound("District not found.")
    return district


# --------------------------------------------------------------------------- partners

PARTNER_TYPES = {"church", "school", "ministry", "other"}


def _partner_fields(name, organisation_type, district_id, exclude_pk=None):
    from .models import Partner

    errors = {}
    name = " ".join((name or "").split())
    if not name:
        errors["name"] = "Enter the partner's name."
    elif len(name) > 200:
        errors["name"] = "Keep the name under 200 characters."
    elif Partner.objects.filter(name__iexact=name).exclude(pk=exclude_pk).exists():
        errors["name"] = "There is already a partner with this name."
    if organisation_type not in PARTNER_TYPES:
        errors["organisation_type"] = "Choose a type."
    district = District.objects.filter(pk=district_id).first() if district_id else None
    if district_id and district is None:
        errors["district"] = "Choose a district from the list."
    if errors:
        raise ValidationFailed("Please correct the highlighted fields.", fields=errors)
    return name, organisation_type, district


@transaction.atomic
def add_partner(actor, name, organisation_type, district_id):
    from .models import Partner

    _require_admin(actor)
    name, organisation_type, district = _partner_fields(name, organisation_type, district_id)
    return Partner.objects.create(name=name, organisation_type=organisation_type, district=district)


@transaction.atomic
def update_partner(actor, partner, name, organisation_type, district_id):
    """Change a partner's name, type or headquarters district. Cohorts and reports follow automatically."""
    _require_admin(actor)
    partner.name, partner.organisation_type, partner.district = _partner_fields(
        name, organisation_type, district_id, exclude_pk=partner.pk
    )
    partner.save(update_fields=["name", "organisation_type", "district", "updated_at"])
    logger.info("partner_updated partner=%s by=%s", partner.pk, actor.pk)
    return partner


@transaction.atomic
def set_partner_status(actor, partner, status):
    _require_admin(actor)
    if status not in {"active", "archived"}:
        raise ValidationFailed("Unknown partner status.")
    partner.status = status
    partner.save(update_fields=["status", "updated_at"])
    logger.info("partner_status partner=%s status=%s by=%s", partner.pk, status, actor.pk)
    return partner


@transaction.atomic
def delete_partner(actor, partner):
    """Only for a partner added by mistake: one with no cohorts. Its facilitator links go with it."""
    from .models import PartnerFacilitator

    _require_admin(actor)
    n = partner.cohorts.count()
    if n:
        raise ValidationFailed(
            f"{partner.name} has {n} cohort{'s' if n != 1 else ''}, so it cannot be deleted. Archive it instead."
        )
    PartnerFacilitator.objects.filter(partner=partner).delete()
    partner.delete()
    logger.info("partner_deleted partner=%s by=%s", partner.pk, actor.pk)
