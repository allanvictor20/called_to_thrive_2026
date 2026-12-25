# Implementation notes

What was built against the documentation pack in `docs/requirements/`, where it differs from the pack, and what is still open. Read this before a review with the programme owner or curriculum owner.

## Decisions taken during implementation

| Topic | Decision | Why |
|---|---|---|
| Framework (D01) | **Django 5.2 LTS + PostgreSQL 16**, server-rendered templates, one deployable app | The SDD names Laravel + Blade as a *candidate* and allows "an equivalent framework". Django gives the same modular monolith, migrations, CSRF, session auth and transactions. The build environment could not reach Packagist, so Laravel could not be installed. |
| Lesson count | **16 lessons** imported | The workbook (`Called_to_Thrive.pdf`) contains Lesson 16 *Putting it all Together*. The pack says 15. The schema never hard-codes the number. **Curriculum owner to confirm.** |
| Composite primary keys | Surrogate `id` + `UNIQUE(...)` on the same columns for `user_roles`, `partner_facilitators`, `cohort_facilitators`, `assessment_answers`, `assessment_scores` | Same integrity as the composite PKs in `08_Database_Design.md`. It also avoids a migration-ordering limitation in Django's new composite-key support. |
| Cross-scope invariants (NFR02) | PostgreSQL triggers in `apps/core/migrations/0001_integrity_triggers.py` | Covers all ten §9 invariants plus: published curriculum is immutable; history rows are immutable; scores are immutable; facilitator assignments must be approved and affiliated. |
| Join codes | 12 characters from an unambiguous alphabet, shown once; only a SHA-256 digest is stored | Follows the DB design ("store a digest"). Facilitators rotate codes by creating a new one. |
| Contact verification (D10) | Email link implemented. Phone OTP built behind a backend switch; **development prints the code to the console**; production refuses until an SMS provider is chosen | The decision register says to confirm phone OTP cost before promising both channels. |
| Completion policy | Proposed default from the SRS: all lessons + facilitator-confirmed project + own submitted evaluation. Attendance is *not* a criterion. | Stored in the curriculum version (`completion_policy`). Marked `status: proposed`. |
| Required components (proposal) | Scripture readings use an acknowledgement; written activities and all Life Work need a submission; discussions are facilitator-confirmed and **not** required; fill-in-the-blank activities with no answer key in the source are optional | Pending curriculum-owner approval. To change it, edit the manifest and publish a new version. |
| Visibility (D05) | Private by default. Lesson 9 brainstorm and Lesson 10 pitch are facilitator-visible; Lesson 16 presentation is team-visible | Group-oriented activities. Everything else, including every Life Work, is private. |
| Project milestones | Lesson 11 roles, Lesson 12 planning sheet and Lesson 15 evaluation complete automatically from project records | No double entry: the workbook's planning sheet *is* the project page. |
| Multiple teams (D07) | A participant can be in several teams | The decision belongs to the programme owner. It is easy to restrict later. |
| Retries (NFR06) | Joins, draft saves, submissions, quiz submissions and attendance batches are replay-safe | A retry of a save whose reply was lost returns the saved draft instead of a conflict. |

## Content review items for the curriculum owner

These are also stored in `content/uganda-workbook-v1.json` → `review_notes`:

1. The workbook has 16 lessons; the pack says 15.
2. The Lesson 3 title is printed as "Called to a Image" and was transcribed as printed.
3. The Lesson 1 prompt spells "Mikalya" while the story uses "Mikayla". Kept as printed.
4. Lessons 6, 8 and 11 have fill-in-the-blank activities, and the source includes no answer key.
5. Scripture wording was transcribed verbatim and needs a manual check against the print copy.

## Interface conventions

Every page is built from the same few pieces in `static/css/app.css`, so similar things look and behave the same:

- **Buttons vs links.** Anything that does something (save, add, approve, remove) is a `<button>`. Moving to another page from a card or a page header is a button-styled link (`.btn`, `.btn-secondary`). The back button at the top of a page (`.crumb`) is also styled as a small secondary button. Plain text links appear only inside sentences and as names in lists that already have a button beside them.
- **Add forms open in a dialog.** A page never shows an "Add…" form beside its list. The page header (or the card header) has the button, and the form opens in a `<dialog class="modal">` (opened with `data-dialog-open="id"`, closed with `data-dialog-close`). If the server sends the form back with errors, the dialog has `data-open` so it opens again showing the errors. On phones the dialog slides up from the bottom. Without JavaScript the dialog shows as a normal card.
- **Harmful actions ask first.** Reject, suspend, cancel a project and leave a cohort open a confirm panel or dialog with a plain "Yes, …" button.
- **Forms.** Long forms are split into numbered sections (`fieldset.form-block` with `legend.fs-title`). Required labels show a red star (`.req`); optional ones show a small "optional" tag (`.opt`, added automatically by `partials/field.html` when a label ends in "(optional)"). Hints sit between the label and the box. Page forms end with `.form-foot`: Cancel on the left of the main button. Fields that only matter for some choices use `data-show-if="field:value1,value2"`.
- **Button roles.** `.btn` is the main action on a screen; `.btn-secondary` is everything else; `.btn-danger` is for removing or cancelling; `.btn-accent` (orange) is the single "continue where you left off" call to action; `.btn-teal` (navy) is only for opening Google Meet.
- **Page header** (`.page-head`): eyebrow, title, one line of context (`.ph-sub`), actions on the right (`.ph-actions`).
- **Card header** (`.card-head` with an icon tile `.ci`), **tabs** (`.tabs` / `.tab`), **item lists** (`.item-list`: avatar or icon, title, details, actions), **forms** (`.form-actions`, `.inline-form`, `.form-grid`, `details.disclosure` for "Add…" forms).
- **Statuses** always use `{% status_badge code label %}` (one colour per meaning) and empty lists use `{% empty_state icon title text %}` (both in `apps/core/templatetags/ctt.py`).
- Font: Plus Jakarta Sans, served from `static/fonts/` (SIL Open Font License).

## Profile photos (added after V1)

- Users can upload a profile photo on their Profile page (JPEG, PNG or WebP, up to 5 MB).
- The server re-encodes every photo as a 320 × 320 JPEG, so camera metadata such as GPS location is never stored.
- Photos are stored in the database (`profile_photos` table), not on disk, so they survive redeploys on hosts with temporary file systems. `users.photo_updated_at` records whether a user has one.
- Who can see a photo: the owner, administrators, and people who share a cohort with the owner (fellow participants and its current facilitators). Everyone else gets "not found". Like other signed-in pages, photos are served `no-store` (D06).
- **Policy to confirm:** the programme may include minors. OneHope should confirm that participant photos are acceptable under its safeguarding and consent policy, or ask for photos to be limited to facilitators and admins.

## Not done yet (needs people, hardware or policy, not code)

- **NFR04 load target** (p95 ≤ 1 s at 50 users): needs agreed staging hardware. Page weight is measured: a participant lesson page is about 3 KB of gzipped HTML, plus about 6 KB of CSS and JS. The budget is 500 KB.
- **NFR05 restore on staging**: `scripts/backup.sh` and `scripts/restore_check.sh` have been rehearsed on development data. Repeat the rehearsal on staging and record the timing.
- **SMTP and SMS providers**: configure through environment variables (see `.env.example`).
- **Programme policies** listed in `06_Decisions_and_User_Guide`: minors and consent, retention and purge, withdrawn-participant denominators, and the facilitator response-sharing policy.
- **UAT with a pilot cohort**, curriculum sign-off, and the release record (see `04_Test_and_Acceptance_Plan`).

## Requirement coverage

`docs/traceability.csv` extends the original matrix with the implementing module and the automated test for each of the 42 requirements.

## Lessons open in order

A participant can only open a lesson once every earlier lesson is complete (`learning.services.lesson_unlocked`). Lesson 1 is always open. Completed lessons stay open for reading, and everything opens once the programme is confirmed complete. The rule is enforced in the services (saving drafts, submitting, acknowledging, starting the career quiz), not only in the pages; a locked lesson page explains which lesson to finish and links to it. Lessons whose required parts depend on the facilitator (Lesson 11 needs a project team, Lesson 12 a project plan, Lesson 15 a project evaluation) can block someone; the facilitator unblocks them with **Mark complete (exception)** on the participant's page. The rule can be switched off with `CTT_LESSONS_OPEN_IN_ORDER=0`. Most older tests switch it off in `conftest.py` because they jump straight to later lessons; `tests/test_lesson_order.py` tests the rule itself.

## Security measures (December 2026 review)

- **Confirming an email** needs the link and the account's password, or an existing sign-in to that account. The owner of the inbox can instead choose a new password, which signs everyone else out. This stops a stranger from signing up with someone else's address and waiting for them to click.
- **`?next=`** is only ever read through `_next_param()` in `apps/accounts/views.py`, which refuses anything but a page on this site.
- **Content Security Policy.** Browsers run only the site's own scripts. An inline block must be `<script nonce="{{ request.csp_nonce }}">`. Attributes such as `onclick=` and `javascript:` links do not work; a test refuses them.
- **Limits** are in `RATE_LIMITS`. Limits per visitor address are roomy because a school shares one address; limits per account are strict. Successful sign-ins do not count. On Render the visitor's address comes from `CF-Connecting-IP`; on another host set `CTT_CLIENT_IP_HEADER` only if its proxy always overwrites that header.
- **Phone codes** are switched off outside development until an SMS provider is chosen, because they were only printed to the log.
- **Logs** never hold confirmation links, reset links or join codes: see `gunicorn.conf.py` and `apps/core/logfilters.py`.
