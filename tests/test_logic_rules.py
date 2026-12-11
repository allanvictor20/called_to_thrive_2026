"""Rules checked by the Alloy model in docs/alloy/called_to_thrive.als (R1 to R9).

The model found that the code could break each of these rules. The fixes are tested
here against the real code, so a future change cannot quietly bring a gap back.
"""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts import services as accounts
from apps.cohorts import services as cs
from apps.cohorts.policies import is_assigned
from apps.core.errors import DomainError, Forbidden
from apps.projects import services as ps
from apps.projects.models import Project

from . import test_projects as tp
from .conftest import make_facilitator

pytestmark = pytest.mark.django_db


def evaluation():
    return tp.TestFR29Evaluation().payload()


@pytest.fixture
def project(cohort, lead):
    return ps.create_project(lead, cohort, name="Reading Club", problem_statement="Children cannot read well",
                             idea_summary="Weekly tutoring", community_benefit="Better literacy")


# ---------------------------------------------------------------- facilitators


def test_R1_suspension_is_immediate_and_the_cohort_is_flagged_for_a_new_lead(admin, cohort, lead, partner):
    """Suspension must work at once (safety), so the cohort is flagged and an admin can repair it."""
    accounts.set_facilitator_status(admin, lead.facilitator_profile, "suspended")
    lead.refresh_from_db()
    assert not is_assigned(lead, cohort)
    assert cohort in cs.cohorts_needing_lead()
    replacement = make_facilitator(admin, partner, name="Ruth Replacement")
    cs.assign_facilitator(admin, cohort, replacement, "lead")
    cohort.refresh_from_db()
    assert cs.has_working_lead(cohort) and cohort not in cs.cohorts_needing_lead()


def test_R1_admin_cohort_page_assigns_a_new_lead(admin, cohort, lead, partner, client_for):
    accounts.set_facilitator_status(admin, lead.facilitator_profile, "suspended")
    replacement = make_facilitator(admin, partner, name="Ruth Replacement")
    page = client_for(admin).get(f"/admin-console/cohorts/{cohort.pk}/")
    assert b"This cohort has no working lead" in page.content
    client_for(admin).post(f"/admin-console/cohorts/{cohort.pk}/", {"action": "assign_lead", "user": replacement.pk})
    assert cohort.lead == replacement


def test_R2_unlinking_a_facilitator_from_the_partner_ends_their_cohort_access(admin, cohort, lead, partner):
    helper = make_facilitator(admin, partner, name="Grace Helper")
    cs.assign_facilitator(lead, cohort, helper, "assistant")
    accounts.set_affiliation(admin, partner, helper, active=False)
    assert not is_assigned(helper, cohort)
    assert not cohort.facilitator_assignments.filter(facilitator_user=helper, ended_at__isnull=True).exists()


def test_R2_unlinking_the_lead_of_an_open_cohort_is_refused(admin, cohort, lead, partner):
    with pytest.raises(DomainError):
        accounts.set_affiliation(admin, partner, lead, active=False)
    assert is_assigned(lead, cohort)


def test_R2_access_needs_an_active_partner_link(admin, cohort, lead, partner):
    from apps.programme.models import PartnerFacilitator

    PartnerFacilitator.objects.filter(partner=partner, facilitator_user=lead).update(status="inactive")
    assert not is_assigned(lead, cohort)


# ---------------------------------------------------------------- joining


def test_R3_a_withdrawn_participant_cannot_rejoin_a_cancelled_cohort(cohort, lead, enrol, invite_code):
    e = enrol("Wendy Withdrawn")
    cs.withdraw_enrollment(e.participant_user, e)
    cs.change_cohort_status(lead, cohort, "cancelled", reason="Venue closed")
    with pytest.raises(DomainError):
        cs.join_cohort(e.participant_user, invite_code)


def test_R3b_a_withdrawn_code_cannot_be_used_to_rejoin(cohort, lead, enrol):
    invite, code = cs.create_invite(lead, cohort, expires_at=None, max_uses=None)
    e = enrol("Rita Rejoin", code=code)
    cs.withdraw_enrollment(e.participant_user, e)
    cs.revoke_invite(lead, invite)
    with pytest.raises(DomainError):
        cs.join_cohort(e.participant_user, code)


def test_R3_rejoining_with_a_working_code_still_works_and_uses_no_new_seat(cohort, lead, enrol):
    invite, code = cs.create_invite(lead, cohort, expires_at=None, max_uses=1)
    e = enrol("Sam Seat", code=code)
    cs.withdraw_enrollment(e.participant_user, e)
    again, created = cs.join_cohort(e.participant_user, code)  # the only seat is already used, by this person
    assert again.pk == e.pk and not created and again.status == "active"
    invite.refresh_from_db()
    assert invite.use_count == 1


# ---------------------------------------------------------------- sessions


def test_R4_sessions_cannot_be_scheduled_in_a_cancelled_cohort(cohort, lead):
    cs.change_cohort_status(lead, cohort, "cancelled", reason="Venue closed")
    with pytest.raises(DomainError):
        cs.schedule_session(lead, cohort, title="Week 9", starts_at=timezone.now() + timedelta(days=1), ends_at=None,
                            meeting_type="physical", meet_url=None, venue="Church hall", lesson=None)


def test_R5_finalized_attendance_cannot_be_changed(cohort, lead, enrol):
    e = enrol("Peter Present")
    s = cs.schedule_session(lead, cohort, title="Week 1", starts_at=timezone.now() - timedelta(hours=2), ends_at=None,
                            meeting_type="physical", meet_url=None, venue="Church hall", lesson=None)
    s = cs.record_attendance(lead, s, {str(e.pk): "present"}, s.revision)
    s = cs.finalize_session(lead, s, s.revision)
    with pytest.raises(DomainError):
        cs.record_attendance(lead, s, {str(e.pk): "absent"}, s.revision)


def test_R5_the_lead_can_reopen_finalized_attendance_with_a_reason(admin, cohort, lead, partner, enrol):
    e = enrol("Peter Present")
    s = cs.schedule_session(lead, cohort, title="Week 1", starts_at=timezone.now() - timedelta(hours=2), ends_at=None,
                            meeting_type="physical", meet_url=None, venue="Church hall", lesson=None)
    s = cs.finalize_session(lead, s, s.revision)
    helper = make_facilitator(admin, partner, name="Grace Helper")
    cs.assign_facilitator(lead, cohort, helper, "assistant")
    with pytest.raises(Forbidden):
        cs.reopen_attendance(helper, s, "Typo")
    with pytest.raises(DomainError):
        cs.reopen_attendance(lead, s, "")
    s = cs.reopen_attendance(lead, s, "Peter arrived late")
    s = cs.record_attendance(lead, s, {str(e.pk): "present"}, s.revision)
    assert s.status == "scheduled"


# ---------------------------------------------------------------- projects


def _completed_project(project, lead, enrol):
    a = enrol("Allan Learner")
    member = ps.add_member(lead, project, a, "secretary")
    tp.planned(project, lead, {"a": member})
    ps.update_project(lead, project, {"stage": "implementation"}, project.revision)
    ps.save_evaluation(a.participant_user, project, evaluation(), 0, submit=True)
    project.refresh_from_db()
    return ps.confirm_completion(lead, project, project.revision), member


def test_R6_a_completed_project_cannot_be_cancelled(project, lead, enrol):
    done, _ = _completed_project(project, lead, enrol)
    with pytest.raises(DomainError):
        ps.cancel_project(lead, done, done.revision)


def test_R7_only_the_lead_can_cancel_a_project(admin, cohort, lead, partner, project):
    helper = make_facilitator(admin, partner, name="Grace Helper")
    cs.assign_facilitator(lead, cohort, helper, "assistant")
    with pytest.raises(DomainError):
        ps.cancel_project(helper, project, project.revision)


def test_R8_completion_needs_an_evaluation_from_a_current_member(project, lead, enrol):
    a, b = enrol("Ann Leaver"), enrol("Ben Stayer")
    ma = ps.add_member(lead, project, a, "leader")
    mb = ps.add_member(lead, project, b, "secretary")
    tp.planned(project, lead, {"a": mb})
    ps.update_project(lead, project, {"stage": "implementation"}, project.revision)
    ps.save_evaluation(a.participant_user, project, evaluation(), 0, submit=True)
    ps.remove_member(lead, project, ma)  # the only person who evaluated leaves the team
    project.refresh_from_db()
    with pytest.raises(DomainError):
        ps.confirm_completion(lead, project, project.revision)


def test_R9_the_team_of_a_completed_project_cannot_change(project, lead, enrol):
    done, member = _completed_project(project, lead, enrol)
    with pytest.raises(DomainError):
        ps.remove_member(lead, done, member)
    assert Project.objects.get(pk=done.pk).members.filter(ended_at__isnull=True).count() == 1


def test_R1_a_cohort_without_a_working_lead_cannot_be_made_active(admin, partner, geo, version, lead):
    c = cs.create_cohort(lead, partner=partner, district=geo["kampala"], curriculum_version=version, name="Jinja Youth",
                         start_date=timezone.now().date(), end_date=None, default_meeting_type="physical")
    accounts.set_facilitator_status(admin, lead.facilitator_profile, "suspended")
    with pytest.raises(DomainError):
        cs.change_cohort_status(admin, c, "active")


def test_R5_finalized_attendance_page_is_read_only_with_reopen_for_the_lead(cohort, lead, enrol, client_for):
    e = enrol("Peter Present")
    s = cs.schedule_session(lead, cohort, title="Week 1", starts_at=timezone.now() - timedelta(hours=2), ends_at=None,
                            meeting_type="physical", meet_url=None, venue="Church hall", lesson=None)
    s = cs.record_attendance(lead, s, {str(e.pk): "present"}, s.revision)
    cs.finalize_session(lead, s, s.revision)
    page = client_for(lead).get(f"/facilitate/sessions/{s.pk}/attendance/")
    assert page.status_code == 200
    assert b"Attendance is finalized" in page.content and b"reopen-attendance" in page.content
    assert b'value="review"' not in page.content
    r = client_for(lead).post(f"/facilitate/sessions/{s.pk}/attendance/", {"action": "reopen", "reason": "Late arrival"})
    assert r.status_code == 302
    s.refresh_from_db()
    assert s.status == "scheduled"


def test_R1_dashboard_lists_cohorts_that_need_a_new_lead(admin, cohort, lead, client_for):
    accounts.set_facilitator_status(admin, lead.facilitator_profile, "suspended")
    page = client_for(admin).get("/admin-console/")
    assert b"Cohorts that need a new lead" in page.content and cohort.name.encode() in page.content
