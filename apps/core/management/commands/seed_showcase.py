"""A larger set of synthetic demo data, so every page has something realistic to show.

Builds on seed_demo (run automatically first). Adds partners in every region, more
facilitators (approved, waiting, rejected, suspended), cohorts in every status, about
a hundred participants at different points of the programme, sessions with attendance,
career quiz results, projects at every stage and some profile pictures.

All names are fictional and every answer is invented. Never run against production.
Running it twice does nothing the second time.
"""
import io
import random
from datetime import date, timedelta

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts import services as accounts
from apps.accounts.models import FacilitatorProfile, User, UserRole
from apps.assessment import services as quiz
from apps.assessment.models import Assessment
from apps.cohorts import services as cs
from apps.cohorts.models import Cohort, Enrollment
from apps.core.management.commands.seed_demo import PASSWORD, _user
from apps.curriculum.models import CurriculumVersion, Lesson
from apps.learning import services as ls
from apps.learning.models import ComponentResponse
from apps.programme.models import District, Partner, PartnerFacilitator
from apps.projects import services as ps

MARKER_PARTNER = "Living Hope Fellowship"

FIRST = ["Aisha", "Brian", "Catherine", "David", "Esther", "Francis", "Gloria", "Henry", "Irene", "Joel", "Kevin",
         "Lillian", "Mark", "Norah", "Oscar", "Patience", "Quinn", "Rachel", "Simon", "Teddy", "Umar", "Vivian",
         "Winnie", "Yusuf", "Zainab", "Andrew", "Beatrice", "Charles", "Doreen", "Edwin", "Fiona", "George", "Hope",
         "Ivan", "Joan", "Kenneth", "Linda", "Martin", "Nancy", "Peter", "Ritah", "Solomon", "Sharon", "Timothy",
         "Violet", "Wilson", "Agnes", "Benjamin", "Christine", "Denis"]
LAST = ["Nakato", "Okello", "Achieng", "Mugisha", "Namubiru", "Ssali", "Atim", "Tumusiime", "Nansubuga", "Opio",
        "Kyomuhendo", "Wanyama", "Akello", "Byaruhanga", "Nabirye", "Odongo", "Kato", "Auma", "Ssemanda", "Namutebi",
        "Ochieng", "Asiimwe", "Nalwoga", "Ojok", "Kisakye", "Mutebi", "Akot", "Kiiza", "Nambi", "Ogwang"]

ANSWERS = [
    "I learned that I was made on purpose and that my life matters.",
    "I want to be more patient with my younger brothers and sisters.",
    "Helping my mother at the market showed me that small jobs still matter.",
    "I felt encouraged when my friends prayed for me before exams.",
    "I am good at listening, and I can use that to help friends who are struggling.",
    "I would like to start a reading club for children in my village.",
    "I sometimes compare myself with others, but I am learning to be thankful.",
    "Our group worked well when everyone had a clear job.",
    "I will wake up earlier so I have time to read and pray.",
    "Serving at church on Sunday taught me to be on time and prepared.",
    "I can use my drawing skills to make posters for our project.",
    "Next time I will ask for help sooner instead of waiting.",
    "Being honest even when it is hard is part of who I am called to be.",
    "I want to become a nurse so I can care for people in my community.",
    "We should plan our meetings better and keep notes of what we agree.",
]
LIST_ITEMS = ["Pray every morning", "Help at home without being asked", "Finish my homework early", "Encourage a friend",
              "Read one chapter a day", "Save part of my pocket money", "Visit an elderly neighbour", "Speak kindly"]

PROJECTS = [
    ("Clean Water Drive", "Families near the school walk far to fetch clean water.",
     "Collect jerrycans and teach families to boil or filter water.", "Fewer children miss school because of sickness.",
     [("Distribute 40 clean jerrycans", "We have no jerrycans to give out", "Ask local shops to donate jerrycans")]),
    ("Reading Buddies", "Many primary pupils near our church cannot read well.",
     "Older students read with younger pupils every Saturday.", "Children gain confidence and do better in class.",
     [("Run 8 Saturday reading sessions", "We need books for beginners", "Collect storybooks from church members")]),
    ("Plastic-Free Compound", "Plastic bags and bottles litter the school compound.",
     "Set up sorted rubbish points and a monthly clean-up day.", "A cleaner, healthier school that others copy.",
     [("Hold 3 clean-up days this term", "There are no bins for sorting", "Make bins from old paint buckets")]),
    ("Elderly Visits", "Some elderly people in our zone live alone and rarely get visitors.",
     "Visit two homes each week to fetch water, sweep and talk.", "Elderly neighbours feel cared for and less alone.",
     [("Visit 6 homes before the holidays", "We do not know who needs help", "Ask the local council chairperson for a list")]),
    ("Tree Planting Club", "Our hill has lost most of its trees and the soil is washing away.",
     "Plant and care for fruit and shade trees around the church.", "Shade, fruit and less soil erosion for everyone.",
     [("Plant 50 seedlings", "Seedlings cost money", "Ask the district forestry office for free seedlings")]),
]


def avatar_jpeg(rng: random.Random) -> bytes:
    """A simple illustrated head-and-shoulders picture (not a real person)."""
    from PIL import Image, ImageDraw

    size = 320
    bgs = [((255, 214, 170), (247, 147, 74)), ((190, 214, 240), (42, 105, 173)), ((206, 236, 214), (46, 139, 87)),
           ((236, 214, 240), (140, 82, 170)), ((255, 236, 179), (214, 160, 40))]
    skins = [(92, 58, 38), (120, 78, 50), (141, 94, 60), (70, 44, 30), (160, 110, 72)]
    shirts = [(42, 105, 173), (247, 147, 74), (31, 65, 104), (46, 139, 87), (180, 60, 60), (90, 90, 110)]
    top, bottom = rng.choice(bgs)
    img = Image.new("RGB", (size, size), top)
    draw = ImageDraw.Draw(img)
    for y in range(size):  # vertical gradient
        t = y / size
        draw.line([(0, y), (size, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    skin, shirt = rng.choice(skins), rng.choice(shirts)
    draw.ellipse([40, 215, 280, 420], fill=shirt)                   # shoulders
    draw.rectangle([135, 180, 185, 235], fill=skin)                 # neck
    draw.ellipse([95, 70, 225, 210], fill=skin)                     # head
    hair = tuple(max(0, c - 60) for c in skin)
    draw.chord([92, 62, 228, 160], 180, 360, fill=hair)             # hair
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=88)
    return out.getvalue()


class Command(BaseCommand):
    help = "Load a larger set of synthetic demo data (about 100 fictional participants) for development."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Run even when DEBUG is off (staging only).")

    def handle(self, force, **options):
        if not settings.DEBUG and not force:
            raise CommandError("Refusing to seed demo data with DEBUG off. Use --force on staging only.")
        call_command("seed_demo", force=force, stdout=io.StringIO())
        if Partner.objects.filter(name=MARKER_PARTNER).exists():
            self.stdout.write(self.style.WARNING("Showcase data is already loaded. Nothing to do."))
            return
        self.rng = random.Random(2026)
        self.used_emails = set(User.objects.values_list("email", flat=True))
        with transaction.atomic():
            self.build()
        self.stdout.write(self.style.SUCCESS(
            "Showcase data ready. Everyone uses the password " + PASSWORD + ".\n"
            "  Administrator:  admin@example.org\n"
            "  Facilitators:   lead@example.org (Kampala and Jinja cohorts), joseph.ssemanda@example.org, ruth.akello@example.org\n"
            "  Participants:   allan@example.org, or any participant email listed under Admin > Reports."
        ))

    # ------------------------------------------------------------------ helpers

    def say(self, msg):
        self.stdout.write(f"  {msg}")

    def person(self, role):
        while True:
            first, last = self.rng.choice(FIRST), self.rng.choice(LAST)
            email = f"{first.lower()}.{last.lower()}@example.org"
            if email not in self.used_emails:
                self.used_emails.add(email)
                user = _user(f"{first} {last}", email, role)
                if self.rng.random() < 0.4:
                    accounts.set_profile_photo(user, SimpleUploadedFile("p.jpg", avatar_jpeg(self.rng), content_type="image/jpeg"))
                return user

    def facilitator(self, name, status, partners):
        first, last = name.split()
        email = f"{first.lower()}.{last.lower()}@example.org"
        self.used_emails.add(email)
        user = _user(name, email, UserRole.FACILITATOR)
        profile, _ = FacilitatorProfile.objects.get_or_create(user=user)
        profile.approval_status = "approved" if status in {"approved", "suspended"} else status
        if profile.approval_status == "approved":
            profile.approved_by, profile.approved_at = self.admin, timezone.now()
        profile.save()
        for p in partners:
            PartnerFacilitator.objects.get_or_create(partner=p, facilitator_user=user)
        if self.rng.random() < 0.6:
            accounts.set_profile_photo(user, SimpleUploadedFile("p.jpg", avatar_jpeg(self.rng), content_type="image/jpeg"))
        return user

    def payload(self, component):
        out = {}
        for f in component.response_schema.get("fields", []):
            t = f["type"]
            if t in {"text", "textarea"}:
                out[f["key"]] = self.rng.choice(ANSWERS)
            elif t == "list":
                out[f["key"]] = self.rng.sample(LIST_ITEMS, min(int(f["count"]), len(LIST_ITEMS)))
            elif t == "rating":
                out[f["key"]] = self.rng.randint(int(f["min"]), int(f["max"]))
            elif t == "choice":
                out[f["key"]] = self.rng.choice(f["options"])["value"]
            elif t == "multi_choice":
                out[f["key"]] = [o["value"] for o in f["options"] if self.rng.random() < 0.4] or [f["options"][0]["value"]]
        return out

    def work_lesson(self, e, lesson, lead, share=1.0):
        """Complete a share (0..1) of a lesson's components for one enrollment, like a participant would."""
        comps = list(lesson.components.order_by("display_order"))
        stop = len(comps) if share >= 1 else max(1, int(len(comps) * share))
        done = set(ComponentResponse.objects.filter(enrollment=e, status=ComponentResponse.COMPLETED).values_list("component_id", flat=True))
        for c in comps[:stop]:
            if c.pk in done:
                continue
            m = c.completion_method
            if m == "acknowledgment":
                ls.acknowledge(e, c)
            elif m == "submission":
                ls.submit_response(e, c, self.payload(c), 0)
            elif m == "facilitator_confirmation":
                ls.confirm_discussion(lead, e.cohort, c, [e.pk])
            elif m == "assessment":
                a = Assessment.objects.get(component=c)
                attempt = quiz.open_attempt(e, a)
                answers = {q.question_number: self.rng.randint(a.min_answer, a.max_answer) for q in a.questions.all()}
                quiz.submit_attempt(attempt, answers, attempt.revision)
            # project milestones complete themselves when the project work is done

    def progress(self, cohort, lead, lessons, done_counts):
        for e, n in done_counts:
            for lesson in lessons[:n]:
                self.work_lesson(e, lesson, lead)
            if n < len(lessons) and self.rng.random() < 0.7:
                self.work_lesson(e, lessons[n], lead, share=self.rng.uniform(0.3, 0.8))

    def sessions(self, cohort, lead, lessons, past, upcoming=1, cancelled=False, venue="Church hall", mode="physical"):
        start = timezone.now().replace(hour=14, minute=0, second=0, microsecond=0) - timedelta(weeks=past)
        meet = "https://meet.google.com/abc-defg-hij" if mode != "physical" else None
        for i in range(past):
            lesson = lessons[i] if i < len(lessons) else None
            s = cs.schedule_session(lead, cohort, title=f"Week {i + 1}: {lesson.title if lesson else 'Catch-up'}",
                                    starts_at=start + timedelta(weeks=i), ends_at=start + timedelta(weeks=i, hours=2),
                                    meeting_type=mode, meet_url=meet, venue=venue if mode != "online" else None, lesson=lesson)
            statuses = {}
            for e in cs.eligible_enrollments(s):
                r = self.rng.random()
                statuses[str(e.pk)] = "present" if r < 0.76 else ("absent" if r < 0.9 else "excused")
            s = cs.record_attendance(lead, s, statuses, s.revision)
            cs.finalize_session(lead, s, s.revision)
        for j in range(upcoming):
            n = past + j
            lesson = lessons[n] if n < len(lessons) else None
            cs.schedule_session(lead, cohort, title=f"Week {n + 1}: {lesson.title if lesson else 'Next steps'}",
                                starts_at=timezone.now().replace(hour=14, minute=0, second=0, microsecond=0) + timedelta(days=3 + 7 * j),
                                ends_at=None, meeting_type=mode, meet_url=meet, venue=venue if mode != "online" else None, lesson=lesson)
        if cancelled:
            s = cs.schedule_session(lead, cohort, title="Extra session: Exam week", starts_at=timezone.now() + timedelta(days=10),
                                    ends_at=None, meeting_type=mode, meet_url=meet, venue=venue if mode != "online" else None, lesson=None)
            cs.cancel_session(lead, s)

    def project(self, cohort, lead, members, theme, stage):
        """Create a project and move it to `stage`: idea, team, planning, implementation, evaluation or completed."""
        name, problem, idea, benefit, plan = theme
        p = ps.create_project(lead, cohort, name=name, problem_statement=problem, idea_summary=idea, community_benefit=benefit,
                              target_start_date=date.today() - timedelta(days=14), target_end_date=date.today() + timedelta(days=30))
        if stage == "idea":
            return p
        roles = ["leader", "secretary", "spokesperson", "resourcer"]
        team = [ps.add_member(lead, p, e, roles[i] if i < len(roles) else "member") for i, e in enumerate(members)]
        p.refresh_from_db()
        if stage == "team":
            return p
        for goal_text, problem_text, action_text in plan:
            g = ps.add_goal(lead, p, goal_text, p.revision)
            p.refresh_from_db()
            a = ps.add_action(lead, p, problem_to_solve=problem_text, action_required=action_text, goal=g, expected_revision=p.revision)
            for k, desc in enumerate(["Make a list of who to ask", "Visit and explain the project", "Report back to the group"]):
                status = "done" if stage in {"evaluation", "completed"} or k == 0 else ("doing" if k == 1 and stage == "implementation" else "todo")
                ps.add_task(lead, p, a, {"description": desc, "responsible_member": team[k % len(team)], "status": status,
                                         "resources_needed": self.rng.choice(["Airtime", "Transport money", "Notebook", None]),
                                         "others_involved": self.rng.choice(["Pastor", "Head teacher", "Parents", None]),
                                         "start_date": date.today() - timedelta(days=7 - k), "due_date": date.today() + timedelta(days=7 + 3 * k)})
        p.refresh_from_db()
        if stage == "planning":
            ps.update_project(lead, p, {"stage": "planning"}, p.revision)
            return p
        ps.update_project(lead, p, {"stage": "implementation"}, p.revision)
        p.refresh_from_db()
        if stage == "implementation":
            return p
        keys = ["self_role", "self_communication", "self_ideas", "self_teammate", "team_roles", "team_time",
                "team_communication", "team_help", "project_relevant", "project_complete"]
        writers = team if stage == "completed" else team[: max(1, len(team) // 2)]
        for m in writers:
            payload = {k: self.rng.randint(1, 3) for k in keys}
            payload["do_differently"] = self.rng.choice(ANSWERS)
            ps.save_evaluation(m.enrollment.participant_user, p, payload, 0, submit=True)
        p.refresh_from_db()
        if stage == "completed":
            p = ps.confirm_completion(lead, p, p.revision)
        return p

    def cohort(self, lead, partner, district, name, weeks_ago, meeting="physical", assistant=None):
        c = cs.create_cohort(lead, partner=partner, district=district, curriculum_version=self.version, name=name,
                             start_date=timezone.localdate() - timedelta(weeks=weeks_ago), end_date=None,
                             default_meeting_type=meeting,
                             default_meet_url="https://meet.google.com/abc-defg-hij" if meeting != "physical" else None)
        if assistant:
            cs.assign_facilitator(lead, c, assistant, "assistant")
        return c

    def fill(self, c, lead, count):
        _, code = cs.create_invite(lead, c, expires_at=timezone.now() + timedelta(days=60), max_uses=None)
        people = [self.person(UserRole.PARTICIPANT) for _ in range(count)]
        return [cs.join_cohort(u, code)[0] for u in people], code

    # ------------------------------------------------------------------ the data

    def build(self):
        rng = self.rng
        self.version = CurriculumVersion.objects.get(code="UG-WORKBOOK-V1")
        lessons = list(Lesson.objects.filter(curriculum_version=self.version).order_by("lesson_number"))
        d = {x.name: x for x in District.objects.all()}
        self.admin = User.objects.get(email="admin@example.org")
        lead_demo = User.objects.get(email="lead@example.org")

        self.say("Partners")
        P = {}
        for name, kind, dist in [(MARKER_PARTNER, "church", "Wakiso"), ("St. Mary's Girls School", "school", "Mukono"),
                                 ("Gulu Youth Ministry", "ministry", "Gulu"), ("Mbarara Baptist Church", "church", "Mbarara"),
                                 ("Lira Community School", "school", "Lira"), ("Mbale Christian Fellowship", "church", "Mbale"),
                                 ("Fort Portal Youth Network", "ministry", "Fort Portal")]:
            P[name], _ = Partner.objects.get_or_create(name=name, defaults={"organisation_type": kind, "district": d[dist]})
        church = Partner.objects.get(name="Grace Community Church")
        school = Partner.objects.get(name="Hillside Secondary School")

        self.say("Facilitators")
        joseph = self.facilitator("Joseph Ssemanda", "approved", [P[MARKER_PARTNER], church])
        ruth = self.facilitator("Ruth Akello", "approved", [P["Gulu Youth Ministry"]])
        samuel = self.facilitator("Samuel Opio", "approved", [P["Gulu Youth Ministry"], P["Lira Community School"]])
        esther = self.facilitator("Esther Nansubuga", "approved", [P["St. Mary's Girls School"]])
        moses = self.facilitator("Moses Tumusiime", "approved", [P["Mbarara Baptist Church"]])
        agnes = self.facilitator("Agnes Atim", "approved", [P["Lira Community School"]])
        isaac = self.facilitator("Isaac Wanyama", "approved", [P["Mbale Christian Fellowship"]])
        lydia = self.facilitator("Lydia Kyomuhendo", "approved", [P["Mbarara Baptist Church"], P["St. Mary's Girls School"]])
        for n in ["Brian Kato", "Prossy Nabirye", "Ivan Byaruhanga"]:
            self.facilitator(n, "pending", [])
        self.facilitator("Henry Odongo", "rejected", [])
        mercy = self.facilitator("Mercy Auma", "approved", [P["Fort Portal Youth Network"]])
        accounts.set_facilitator_status(self.admin, mercy.facilitator_profile, "suspended")

        # 1. Active cohort far into the programme, with two projects.
        self.say("Wakiso Youth — Term 3 2026 (active, lesson 10)")
        c = self.cohort(joseph, P[MARKER_PARTNER], d["Wakiso"], "Wakiso Youth — Term 3 2026", 10, "hybrid", assistant=None)
        cs.change_cohort_status(joseph, c, "active")
        es, _ = self.fill(c, joseph, 16)
        cs.withdraw_enrollment(es[-1].participant_user, es[-1])
        live = es[:-1]
        self.progress(c, joseph, lessons, [(e, max(3, min(10, int(rng.gauss(8, 2))))) for e in live])
        self.sessions(c, joseph, lessons, past=9, upcoming=2, cancelled=True, mode="hybrid")
        cs.set_current_lesson(joseph, c, lessons[9])
        self.project(c, joseph, live[:5], PROJECTS[0], "implementation")
        self.project(c, joseph, live[5:10], PROJECTS[4], "planning")
        for e in live[:10]:
            ls.sync_milestones(e)

        # 2. Active school cohort in the early lessons.
        self.say("St. Mary's S.4 Class (active, lesson 5)")
        c = self.cohort(esther, P["St. Mary's Girls School"], d["Mukono"], "St. Mary's S.4 Class", 5, "physical", assistant=lydia)
        cs.change_cohort_status(esther, c, "active")
        es, _ = self.fill(c, esther, 20)
        self.progress(c, esther, lessons, [(e, max(0, min(5, int(rng.gauss(4, 1.3))))) for e in es])
        self.sessions(c, esther, lessons, past=4, upcoming=1, venue="Classroom S.4 East")
        cs.set_current_lesson(esther, c, lessons[4])
        self.project(c, esther, es[:4], PROJECTS[2], "idea")

        # 3. Completed cohort: everyone finished, projects confirmed, completion confirmed.
        self.say("Gulu Young Leaders (completed)")
        c = self.cohort(ruth, P["Gulu Youth Ministry"], d["Gulu"], "Gulu Young Leaders", 18, "physical", assistant=samuel)
        cs.change_cohort_status(ruth, c, "active")
        es, _ = self.fill(c, ruth, 13)
        cs.withdraw_enrollment(es[-1].participant_user, es[-1])
        live = es[:-1]
        self.sessions(c, ruth, lessons, past=16, upcoming=0, venue="Ministry hall")
        self.progress(c, ruth, lessons[:10], [(e, 10) for e in live])
        self.project(c, ruth, live[:6], PROJECTS[1], "completed")
        self.project(c, ruth, live[6:], PROJECTS[3], "completed")
        finishers = live[:-2]
        self.progress(c, ruth, lessons, [(e, 16) for e in finishers])
        self.progress(c, ruth, lessons, [(e, 13) for e in live[-2:]])
        for e in finishers:
            ls.confirm_programme_completion(ruth, Enrollment.objects.get(pk=e.pk))
        cs.set_current_lesson(ruth, c, lessons[15])
        cs.change_cohort_status(ruth, c, "completed", reviewed=True)

        # 4. Archived cohort from last year.
        self.say("Mbarara Teens 2025 (archived)")
        c = self.cohort(moses, P["Mbarara Baptist Church"], d["Mbarara"], "Mbarara Teens 2025", 52, "physical")
        cs.change_cohort_status(moses, c, "active")
        es, _ = self.fill(c, moses, 9)
        self.sessions(c, moses, lessons, past=6, upcoming=0)
        self.progress(c, moses, lessons[:10], [(e, 10) for e in es])
        self.project(c, moses, es, PROJECTS[4], "completed")
        self.progress(c, moses, lessons, [(e, 16) for e in es])
        for e in es:
            ls.confirm_programme_completion(moses, Enrollment.objects.get(pk=e.pk))
        cs.change_cohort_status(moses, c, "completed", reviewed=True)
        cs.change_cohort_status(moses, c, "archived")

        # 5. Cancelled cohort.
        self.say("Lira Holiday Camp (cancelled)")
        c = self.cohort(agnes, P["Lira Community School"], d["Lira"], "Lira Holiday Camp", 3, "physical")
        self.fill(c, agnes, 3)
        cs.change_cohort_status(agnes, c, "cancelled", reason="The school hall was booked for exams; the camp moves to next holidays.")

        # 6. Planned cohort starting soon.
        self.say("Mbale Bible Club — Term 1 2027 (planned)")
        c = self.cohort(isaac, P["Mbale Christian Fellowship"], d["Mbale"], "Mbale Bible Club — Term 1 2027", -3, "online")
        self.fill(c, isaac, 5)
        cs.schedule_session(isaac, c, title="Orientation and welcome", starts_at=timezone.now() + timedelta(days=21), ends_at=None,
                            meeting_type="online", meet_url="https://meet.google.com/abc-defg-hij", venue=None, lesson=None)

        # 7. A second cohort for the demo lead, so lead@example.org sees a list.
        self.say("Hillside S.3 — Jinja (active, lesson 3, led by lead@example.org)")
        c = self.cohort(lead_demo, school, d["Jinja"], "Hillside S.3 — Jinja", 3, "physical")
        cs.change_cohort_status(lead_demo, c, "active")
        es, _ = self.fill(c, lead_demo, 12)
        self.progress(c, lead_demo, lessons, [(e, rng.choice([1, 2, 2, 3, 3])) for e in es])
        self.sessions(c, lead_demo, lessons, past=2, upcoming=1, venue="Science lab")
        cs.set_current_lesson(lead_demo, c, lessons[2])

        # 8. Fill out the original demo cohort.
        self.say("Kampala Youth — Demo (more people, progress and a project)")
        demo = Cohort.objects.get(name="Kampala Youth — Demo")
        more, _ = self.fill(demo, lead_demo, 8)
        everyone = list(demo.enrollments.exclude(status=Enrollment.WITHDRAWN).select_related("participant_user"))
        allan = next(e for e in everyone if e.participant_user.email == "allan@example.org")
        counts = [(allan, 3)] + [(e, rng.choice([1, 2, 2, 3, 3, 4])) for e in everyone if e.pk != allan.pk]
        self.progress(demo, lead_demo, lessons, counts)
        # Projects start around Lesson 11, so this group only has an idea written down so far.
        self.project(demo, lead_demo, [], PROJECTS[0], "idea")
        quitter = more[-1]
        cs.withdraw_enrollment(quitter.participant_user, quitter)

        total = Enrollment.objects.count()
        self.say(f"Done: {Cohort.objects.count()} cohorts, {total} enrollments, {Partner.objects.count()} partners.")
