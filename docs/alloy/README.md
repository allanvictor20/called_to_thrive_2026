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

## What was found, and how it was fixed

The first version of the model copied the code as it was. It found counterexamples for the rules below. Each one was reproduced against the real code, then fixed. The model was updated to match the fixed code, so **Execute All** should now report "No counterexample found" for every check, and "Instance found" for the two `run` commands. The tests for every fix are in `tests/test_logic_rules.py`.

| Rule | What could go wrong before | Fix |
|---|---|---|
| **R1** | Suspending a facilitator who leads a cohort left it with a lead nobody could replace. The database refused to turn a suspended person into an assistant, so even an administrator could not assign a new lead. | Suspension still works at once, because it is a safety tool. The admin is told which cohorts lost their lead. The admin dashboard lists "Cohorts that need a new lead", and the admin cohort page has **Assign a new lead** / **Change lead**. Replacing a suspended or unlinked lead ends their role instead of making them an assistant. A cohort cannot be made active without a working lead (**R1b**). |
| **R2** | Unlinking a facilitator from a partner left their access to that partner's cohorts. | Access now needs an active partner link. Unlinking ends the person's assistant roles in that partner's cohorts, and is refused while they lead an open cohort there. |
| **R3, R3b** | Someone who had left could rejoin a cancelled, completed or archived cohort, even with a withdrawn or expired code. | Rejoining runs the same code and cohort checks as joining. It still does not use a new seat. |
| **R4** | Sessions could be scheduled in closed cohorts. | Only planned or active cohorts take new sessions. The schedule button is hidden for closed cohorts. |
| **R5** | Finalized attendance could still be edited. | Finalized attendance is locked and shown read-only. The lead can **Reopen** it with a reason, correct it, and finalize again. |
| **R6** | A completed project could be cancelled. | Refused. |
| **R7** | Any assistant facilitator could cancel a project. | Only the lead or an administrator. |
| **R8** | A project could be confirmed complete with no evaluation from anyone still on the team. | Only evaluations from current members count. |
| **R9** | The team of a completed or cancelled project could still change. | Refused, and the Add and Remove buttons are hidden. |

Rules that held even before the fixes:

- A cohort's lead is never also listed as an assistant.
- Only people enrolled in the same cohort, who have not withdrawn, are added to project teams.

## Something the model could not see

The R1 fix turned up a gap the model had no way to know about. A database trigger (`ctt_assignment_scope`) refuses to keep a non-approved facilitator in an active role. Turning a suspended lead into an assistant therefore crashed. The model only knows what the Python code says, so it is worth comparing it with the database rules in `apps/core/migrations/0001_integrity_triggers.py` when either changes.

## Limits

- The model leaves out dates, revision numbers, goals, tasks, lessons and quiz scores.
- Alloy only searches up to the scope given. A rule that passes means no counterexample exists *in that size*, not a proof for every size.
- Keep the model in step with the code: when a service function changes, update its `pred`.
