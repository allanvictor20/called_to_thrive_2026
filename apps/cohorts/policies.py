"""Authorization policies (NFR01): identity, approved role, assigned cohort, own enrollment.

A role alone never grants access to every cohort. Out-of-scope lookups raise
NotFound so that foreign identifiers are consistently concealed.
"""
from apps.accounts.models import UserRole
from apps.core.errors import Forbidden, NotFound
from apps.programme.models import PartnerFacilitator

from .models import Cohort, CohortFacilitator, Enrollment


def active_assignment(user, cohort) -> CohortFacilitator | None:
    """An approved facilitator's active role in a cohort. Access also needs an active link to the
    cohort's partner: facilitators only run cohorts for partners they are linked to."""
    if not user.is_authenticated or not user.is_approved_facilitator:
        return None
    if not PartnerFacilitator.objects.filter(partner_id=cohort.partner_id, facilitator_user=user, status="active").exists():
        return None
    return CohortFacilitator.objects.filter(cohort=cohort, facilitator_user=user, ended_at__isnull=True).first()


def is_assigned(user, cohort) -> bool:
    return active_assignment(user, cohort) is not None


def is_lead(user, cohort) -> bool:
    a = active_assignment(user, cohort)
    return a is not None and a.assignment_role == "lead"


def facilitator_cohorts(user):
    if not user.is_authenticated or not user.is_approved_facilitator:
        return Cohort.objects.none()
    linked_partners = PartnerFacilitator.objects.filter(facilitator_user=user, status="active").values("partner_id")
    return Cohort.objects.filter(
        facilitator_assignments__facilitator_user=user, facilitator_assignments__ended_at__isnull=True,
        partner_id__in=linked_partners,
    ).distinct()


def require_approved_facilitator(user):
    if not user.is_authenticated or not user.has_role(UserRole.FACILITATOR):
        raise Forbidden("This action is for facilitators.")
    if not user.is_approved_facilitator:
        raise Forbidden("Your facilitator account is waiting for administrator approval.")


def require_admin(user):
    if not user.is_authenticated or not user.is_admin:
        raise Forbidden("This action is for administrators.")


def cohort_for_facilitator(user, cohort_id, *, lead=False) -> Cohort:
    """Return a cohort the user facilitates. Unassigned cohorts are concealed as 404."""
    require_approved_facilitator(user)
    try:
        cohort = Cohort.objects.select_related("partner", "district", "curriculum_version").get(pk=cohort_id)
    except (Cohort.DoesNotExist, ValueError):
        raise NotFound("Cohort not found.")
    assignment = active_assignment(user, cohort)
    if assignment is None:
        raise NotFound("Cohort not found.")
    if lead and assignment.assignment_role != "lead":
        raise Forbidden("Only the lead facilitator can do this.")
    return cohort


def cohort_for_viewer(user, cohort_id) -> Cohort:
    """Facilitator (assigned) or administrator oversight. Admins see programme state, not private payloads."""
    try:
        cohort = Cohort.objects.select_related("partner", "district", "curriculum_version").get(pk=cohort_id)
    except (Cohort.DoesNotExist, ValueError):
        raise NotFound("Cohort not found.")
    if user.is_authenticated and (user.is_admin or is_assigned(user, cohort)):
        return cohort
    raise NotFound("Cohort not found.")


def own_enrollment(user, enrollment_id) -> Enrollment:
    try:
        enrollment = Enrollment.objects.select_related("cohort", "cohort__curriculum_version").get(pk=enrollment_id)
    except (Enrollment.DoesNotExist, ValueError):
        raise NotFound("Enrollment not found.")
    if enrollment.participant_user_id != user.pk:
        raise NotFound("Enrollment not found.")
    return enrollment


def enrollment_for_facilitator(user, enrollment_id, *, lead=False) -> Enrollment:
    try:
        enrollment = Enrollment.objects.select_related("cohort", "participant_user").get(pk=enrollment_id)
    except (Enrollment.DoesNotExist, ValueError):
        raise NotFound("Enrollment not found.")
    cohort_for_facilitator(user, enrollment.cohort_id, lead=lead)
    return enrollment


def can_view_photo(viewer, owner) -> bool:
    """Who may see a profile photo: the owner, administrators, and people who share a cohort with the owner
    (fellow participants and the cohort's current facilitators)."""
    if not viewer.is_authenticated:
        return False
    if viewer.pk == owner.pk or viewer.is_admin:
        return True

    def cohort_ids(user):
        enrolled = Enrollment.objects.filter(participant_user=user).values_list("cohort_id", flat=True)
        leading = CohortFacilitator.objects.filter(facilitator_user=user, ended_at__isnull=True).values_list("cohort_id", flat=True)
        return set(enrolled) | set(leading)

    return bool(cohort_ids(viewer) & cohort_ids(owner))
