"""Lessons open one at a time: a participant finishes the earlier lessons before the next one opens."""
import pytest

from apps.assessment import services as quiz
from apps.assessment.models import Assessment
from apps.core.errors import Forbidden
from apps.curriculum.models import Lesson
from apps.learning import services as ls

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _order_on(settings):
    settings.LESSONS_OPEN_IN_ORDER = True


@pytest.fixture
def lessons(version):
    return list(Lesson.objects.filter(curriculum_version=version).order_by("lesson_number"))


def first_ack(lesson):
    return lesson.components.filter(completion_method="acknowledgment").order_by("display_order").first()


def finish(lead, e, lesson):
    ls.override_lesson(lead, e, lesson, "Test: completed in the session")


def test_only_the_first_unfinished_lesson_is_open(lead, enrol, lessons):
    e = enrol("Ann Order")
    assert ls.lesson_unlocked(e, lessons[0])
    assert not ls.lesson_unlocked(e, lessons[1])
    finish(lead, e, lessons[0])
    assert ls.lesson_unlocked(e, lessons[1]) and not ls.lesson_unlocked(e, lessons[2])


def test_saving_work_in_a_locked_lesson_is_refused(enrol, lessons):
    e = enrol("Ben Ahead")
    later = next(lesson for lesson in lessons[1:] if first_ack(lesson))
    with pytest.raises(Forbidden, match="Finish Lesson 1 first"):
        ls.acknowledge(e, first_ack(later))


def test_locked_lesson_page_explains_and_links_to_the_open_one(enrol, lessons, client_for):
    e = enrol("Cara Curious")
    page = client_for(e.participant_user).get(f"/my/{e.pk}/lessons/3/")
    assert page.status_code == 403
    assert b"Lessons open one at a time" in page.content and f"/my/{e.pk}/lessons/1/".encode() in page.content
    assert client_for(e.participant_user).get(f"/my/{e.pk}/lessons/1/").status_code == 200


def test_journey_marks_later_lessons_locked(lead, enrol, lessons, client_for):
    e = enrol("Dan Journey")
    finish(lead, e, lessons[0])
    page = client_for(e.participant_user).get(f"/my/{e.pk}/").content.decode()
    assert page.count('class="journey-row"') == len(lessons) - 2  # lesson 1 done, lesson 2 open, the rest locked
    assert f"/my/{e.pk}/lessons/2/" in page and f"/my/{e.pk}/lessons/3/" not in page


def test_completed_lessons_stay_open_and_finished_programmes_open_everything(lead, enrol, lessons):
    e = enrol("Eve Done")
    finish(lead, e, lessons[0])
    assert ls.lesson_unlocked(e, lessons[0])
    e = ls.confirm_programme_completion(lead, e, override_reason="Test: finished with the group")
    assert all(ls.lesson_unlocked(e, lesson) for lesson in lessons)


def test_career_quiz_opens_with_its_lesson(lead, enrol, lessons, version):
    e = enrol("Fay Quiz")
    assessment = Assessment.objects.get(component__lesson__curriculum_version=version)
    with pytest.raises(Forbidden):
        quiz.open_attempt(e, assessment)
    for lesson in lessons[: assessment.component.lesson.lesson_number - 1]:
        finish(lead, e, lesson)
    assert quiz.open_attempt(e, assessment).pk


def test_facilitator_exception_unblocks_the_next_lesson(lead, enrol, lessons):
    e = enrol("Gus Stuck")
    for lesson in lessons[:10]:
        finish(lead, e, lesson)
    assert not ls.lesson_unlocked(e, lessons[11])  # Lesson 11 needs a project team
    finish(lead, e, lessons[10])  # facilitator marks Lesson 11 complete as an exception
    assert ls.lesson_unlocked(e, lessons[11])


def test_the_rule_can_be_switched_off(settings, enrol, lessons):
    settings.LESSONS_OPEN_IN_ORDER = False
    e = enrol("Hal Free")
    assert ls.lesson_unlocked(e, lessons[-1])
