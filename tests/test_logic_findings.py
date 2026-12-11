"""Logic gaps found by the Alloy model in docs/alloy/called_to_thrive.als.

Each test states the rule as it *should* hold. They are marked xfail(strict=True):
they fail today because the code allows the situation. When a gap is fixed the test
starts passing, pytest reports XPASS as a failure, and the xfail mark must be removed,
so a fix can never be forgotten here.
"""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts import services as accounts
from apps.cohorts import services as cs
from apps.cohorts.policies import is_assigned
from apps.core.errors import DomainError
from apps.projects import services as ps
from apps.projects.models import Project

from . import test_projects as tp
from .conftest import make_facilitator

pytestmark = pytest.mark.django_db

GAP = "Logic gap found by the Alloy model; see docs/alloy/README.md"


def evaluation():
    return tp.TestFR29Evaluation().payload()


@pytest.fixture
def project(cohort, lead):
    return ps.create_project(lead, cohort, name="Reading Club", problem_statement="Children cannot read well",
                             idea_summary="Weekly tutoring", community_benefit="Better literacy")


# ---------------------------------------------------------------- facilitators


@pytest.mark.xfail(strict=True, reason=GAP)
def test_A1_suspending_the_lead_does_not_leave_a_cohort_without_a_working_lead(admin, cohort, lead):
    accounts.set_facilitator_status(admin, lead.facilitator_profile, "suspended")
    cohort.refresh_from_db()
    working_lead = cohort.lead
    assert working_lead is not None and working_lead.is_approved_facilitator


@pytest.mark.xfail(strict=True, reason=GAP)
def test_A2_unlinking_a_facilitator_from_the_partner_ends_their_cohort_access(admin, cohort, lead, partner):
    helper = make_facilitator(admin, partner, name="Grace Helper")
    cs.assign_facilitator(lead, cohort, helper, "assistant")
    accounts.set_affiliation(admin, partner, helper, active=False)
    assert not is_assigned(helper, cohort)


# ---------------------------------------------------------------- joining


@pytest.mark.xfail(strict=True, reason=GAP)
def test_A3_a_withdrawn_participant_cannot_rejoin_a_cancelled_cohort(cohort, lead, enrol, invite_code):
    e = enrol("Wendy Withdrawn")
    cs.withdraw_enrollment(e.participant_user, e)
    cs.change_cohort_status(lead, cohort, "cancelled", reason="Venue closed")
    with pytest.raises(DomainError):
        cs.join_cohort(e.participant_user, invite_code)


@pytest.mark.xfail(strict=True, reason=GAP)
def test_A3b_a_withdrawn_code_cannot_be_used_to_rejoin(cohort, lead, enrol):
    invite, code = cs.create_invite(lead, cohort, expires_at=None, max_uses=None)
    e = enrol("Rita Rejoin", code=code)
    cs.withdraw_enrollment(e.participant_user, e)
    cs.revoke_invite(lead, invite)
    with pytest.raises(DomainError):
        cs.join_cohort(e.participant_user, code)


# ---------------------------------------------------------------- sessions


@pytest.mark.xfail(strict=True, reason=GAP)
def test_A4_sessions_cannot_be_scheduled_in_a_cancelled_cohort(cohort, lead):
    cs.change_cohort_status(lead, cohort, "cancelled", reason="Venue closed")
    with pytest.raises(DomainError):
        cs.schedule_session(lead, cohort, title="Week 9", starts_at=timezone.now() + timedelta(days=1), ends_at=None,
                            meeting_type="physical", meet_url=None, venue="Church hall", lesson=None)


@pytest.mark.xfail(strict=True, reason=GAP)
def test_A5_finalized_attendance_cannot_be_changed(cohort, lead, enrol):
    e = enrol("Peter Present")
    s = cs.schedule_session(lead, cohort, title="Week 1", starts_at=timezone.now() - timedelta(hours=2), ends_at=None,
                            meeting_type="physical", meet_url=None, venue="Church hall", lesson=None)
    s = cs.record_attendance(lead, s, {str(e.pk): "present"}, s.revision)
    s = cs.finalize_session(lead, s, s.revision)
    with pytest.raises(DomainError):
        cs.record_attendance(lead, s, {str(e.pk): "absent"}, s.revision)


# ---------------------------------------------------------------- projects


def _completed_project(project, lead, enrol):
    a = enrol("Allan Learner")
    member = ps.add_member(lead, project, a, "secretary")
    tp.planned(project, lead, {"a": member})
    ps.update_project(lead, project, {"stage": "implementation"}, project.revision)
    ps.save_evaluation(a.participant_user, project, evaluation(), 0, submit=True)
    project.refresh_from_db()
    return ps.confirm_completion(lead, project, project.revision), member


@pytest.mark.xfail(strict=True, reason=GAP)
def test_A6_a_completed_project_cannot_be_cancelled(project, lead, enrol):
    done, _ = _completed_project(project, lead, enrol)
    with pytest.raises(DomainError):
        ps.cancel_project(lead, done, done.revision)


@pytest.mark.xfail(strict=True, reason=GAP)
def test_A7_only_the_lead_can_cancel_a_project(admin, cohort, lead, partner, project):
    helper = make_facilitator(admin, partner, name="Grace Helper")
    cs.assign_facilitator(lead, cohort, helper, "assistant")
    with pytest.raises(DomainError):
        ps.cancel_project(helper, project, project.revision)


@pytest.mark.xfail(strict=True, reason=GAP)
def test_A8_completion_needs_an_evaluation_from_a_current_member(project, lead, enrol):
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


@pytest.mark.xfail(strict=True, reason=GAP)
def test_A9_the_team_of_a_completed_project_cannot_change(project, lead, enrol):
    done, member = _completed_project(project, lead, enrol)
    with pytest.raises(DomainError):
        ps.remove_member(lead, done, member)
    assert Project.objects.get(pk=done.pk).members.filter(ended_at__isnull=True).count() == 1
