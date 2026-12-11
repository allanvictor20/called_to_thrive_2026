# Checking the app's logic with Alloy

`called_to_thrive.als` is a model of the app's rules, written in **Alloy 6**. Alloy is a language for describing a system as logic. The **Alloy Analyzer** is the tool that reads the model. It tries every short sequence of actions on a few cohorts, people and projects, looking for one that breaks a rule we expect to always be true.

## Words used here

- **Model**: the `.als` file. It copies what each service function checks and changes.
- **Action**: one `pred` in the model. Each one matches a function such as `join_cohort` or `cancel_project`.
- **Rule** (an `assert` in the file): something that should be true after any sequence of actions.
- **Check**: asking the Analyzer to break a rule.
- **Counterexample**: the sequence of actions the Analyzer finds when a rule *can* be broken. It is shown step by step as a picture.
- **Scope**: how big the search is, for example `for 3 but 8 steps`. That means up to 3 of each kind of thing, followed for up to 8 actions. Alloy checks *everything* inside that size, but nothing bigger. Most logic bugs show up in small examples.

## How to run it

1. Install the Alloy Analyzer 6 from <https://alloytools.org> (it needs Java 17 or newer).
2. Open `called_to_thrive.als`.
3. Choose **Execute → Execute All**, or pick one check from the Execute menu.
4. For a check marked "Counterexample found", click **Counterexample** to see it. Use the arrows to step through the actions.

The two `run` commands at the top should each find an example ("Instance found"). That shows the model is not contradicting itself.

## What was found

Each broken rule was also reproduced against the real code. The tests are in `tests/test_logic_findings.py`. They are marked `xfail(strict=True)`, which means "expected to fail for now". When a gap is fixed, its test starts passing, pytest reports that as a failure, and the mark must be removed. That way the fix is recorded and cannot slip back.

| Rule | What goes wrong today | How serious |
|---|---|---|
| **R1** A planned or active cohort always has a lead who can act | An administrator suspends a facilitator who leads a cohort. The suspended person stays the only lead and can no longer open the cohort, so nobody except an administrator can manage it. Participants still see the suspended person as their facilitator on the join page. | High |
| **R2** Facilitators only run cohorts for partners they are linked to | An administrator unlinks a facilitator from a partner. The facilitator keeps full access to that partner's cohorts, because the access check only looks at the cohort assignment. | High |
| **R3** Nobody joins a closed cohort | A participant leaves, and the cohort is then cancelled, completed or archived. The participant can rejoin with the old code and becomes active again in a closed cohort. | Medium |
| **R3b** A withdrawn or expired code lets nobody in | Same path: rejoining skips every code check, so a withdrawn or expired code still works for people who were in the cohort before. | Medium |
| **R4** Sessions are only scheduled in planned or active cohorts | Facilitators can schedule (and take attendance for) sessions in cancelled, completed or archived cohorts. | Low |
| **R5** Finalized attendance does not change | After **Finalize**, attendance can still be edited and saved. The session stays marked as finalized with the old finalize time. | Medium |
| **R6** A completed project stays completed | A project the lead confirmed as complete can still be cancelled. Participants then lose that project from their programme checklist. | High |
| **R7** Only the lead cancels a project | Any assistant facilitator can cancel a project by sending the form. The page only hides the button. | Medium |
| **R8** Completion needs an evaluation from someone *still on the team* | One member submits an evaluation and is then removed. The project can still be confirmed complete, with no current member having evaluated it. | Low |
| **R9** The team of a completed or cancelled project is frozen | Members can still be added to or removed from completed and cancelled projects. That changes who gets credit for a confirmed project. | Medium |

Rules the Analyzer should find **no** counterexample for (things that are already right):

- A cohort's lead is never also listed as an assistant (the "one active lead" rule holds when assigning and ending assignments).
- Only enrolled people from the same cohort, who have not withdrawn, are added to project teams.

## Suggested fixes (not applied yet)

- **R1:** when suspending a facilitator who leads an open cohort, refuse until a new lead is assigned, or list the cohorts that need a new lead.
- **R2:** check the partner link in `active_assignment`, or end the person's assignments for that partner's cohorts when unlinking.
- **R3 and R3b:** in `join_cohort`, run the same code and cohort checks before reactivating a withdrawn enrollment (seats are not used again).
- **R4:** refuse `schedule_session` unless the cohort is planned or active.
- **R5:** refuse `record_attendance` on finalized sessions, or add an explicit "reopen attendance" step with a reason.
- **R6, R7, R9:** only the lead or an administrator may cancel; refuse cancelling a completed project; refuse team changes once a project is completed or cancelled.
- **R8:** count only evaluations from current members in `completion_conditions`.

## Limits

- The model leaves out dates, revision numbers, goals, tasks, lessons and quiz scores.
- Alloy only searches up to the scope given. A rule that passes means no counterexample exists *in that size*, not a proof for every size.
- Keep the model in step with the code: when a service function changes, update its `pred`.
