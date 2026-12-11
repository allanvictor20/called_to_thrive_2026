/*
 * Called to Thrive — a model of the app's rules, written in Alloy 6.
 *
 * What this file is
 *   The app's rules (who may do what, and what each action changes) written as
 *   logic, so the Alloy Analyzer can search every short sequence of actions for
 *   a situation that breaks a rule we expect to always hold.
 *
 * How it maps to the code
 *   Each "pred" under ACTIONS copies the checks and changes of one service
 *   function in the apps' services.py files. The comment above each one names
 *   the function. Each "assert" is a rule we expect to be true.
 *
 *   The first version of this model copied the code as it was and found
 *   counterexamples for rules R1 to R9. The code was then fixed and this model
 *   updated to match, so every check should now say "No counterexample found".
 *   A "check" asks the Analyzer to find a counterexample: a sequence of actions
 *   that ends with the rule broken.
 *
 * Simplifications (on purpose, to keep the model small)
 *   - Time is a sequence of steps; dates, expiry times and revision numbers are left out.
 *   - "problem" and "idea" project stages are merged into Idea.
 *   - Goals, actions, tasks, lessons and quiz scores are left out; they do not
 *     affect the rules checked here.
 *   - Email or phone verification is a fixed set (Verified).
 *
 * How to run it
 *   Open this file in the Alloy Analyzer 6 (alloytools.org), then use
 *   Execute > Execute All, or pick a single check. A check that says
 *   "Counterexample found" opens a step-by-step picture of how the rule breaks.
 *   See README.md next to this file for what each result means.
 */
module called_to_thrive

-------------------------------------------------------------------------------
-- Values
-------------------------------------------------------------------------------

abstract sig Approval {}                          -- FacilitatorProfile.approval_status
one sig Pending, Approved, Rejected, Suspended extends Approval {}

abstract sig CStatus {}                           -- Cohort.status
one sig CPlanned, CActive, CCompleted, CCancelled, CArchived extends CStatus {}

abstract sig EStatus {}                           -- Enrollment.status
one sig EActive, ECompleted, EWithdrawn extends EStatus {}

abstract sig SStatus {}                           -- Session.status
one sig SScheduled, SFinalized, SCancelled extends SStatus {}

abstract sig Stage {}                             -- Project.stage
one sig Idea, Team, Planning, Implementation, Evaluation, PCompleted, PCancelled extends Stage {}

fun editableStages: set Stage { Idea + Team + Planning + Implementation + Evaluation }
fun openCohort: set CStatus { CPlanned + CActive }

-- Cohort.TRANSITIONS
fun canMove: CStatus -> CStatus {
  CPlanned -> CActive + CPlanned -> CCancelled
  + CActive -> CCompleted + CActive -> CCancelled
  + CCompleted -> CArchived + CCompleted -> CActive
  + CCancelled -> CArchived
}

-------------------------------------------------------------------------------
-- Things and their changing state ("var" = can change from step to step)
-------------------------------------------------------------------------------

sig User {
  var approval: lone Approval                     -- none = never applied to facilitate
}
sig Admin in User {}                              -- holds the admin role (never changes here)
sig Verified in User {}                           -- has a verified email or phone

sig Partner {
  var linked: set User                            -- active PartnerFacilitator links
}

sig Cohort {
  partner: one Partner,
  var cstatus: one CStatus,
  var lead: lone User,                            -- active lead assignment
  var assistants: set User                        -- active assistant assignments
}

sig Invite {
  icohort: one Cohort
}
var sig Revoked in Invite {}
var sig Expired in Invite {}

sig Enrollment {
  ecohort: one Cohort,
  person: one User,
  var estatus: lone EStatus,                      -- none = this enrollment does not exist yet
  var joinedWith: lone Invite                     -- the code used most recently to join or rejoin
}

sig Session {
  scohort: one Cohort,
  var sstatus: lone SStatus,                      -- none = not scheduled yet
  var recorded: set Enrollment                    -- people with an attendance mark
}

sig Project {
  pcohort: one Cohort,
  var stage: lone Stage,                          -- none = not created yet
  var members: set Enrollment,                    -- current team (ended_at is null)
  var evaluated: set Enrollment,                  -- submitted an evaluation for this project
  var cancelledBy: lone User
}

-- enrollments_cohort_participant_unique
fact oneEnrollmentPerPersonPerCohort {
  all disj e1, e2: Enrollment | not (e1.ecohort = e2.ecohort and e1.person = e2.person)
}

-------------------------------------------------------------------------------
-- Access policies (apps/cohorts/policies.py)
-------------------------------------------------------------------------------

fun approvedFacilitators: set User { approval.Approved }

-- active_assignment / is_assigned: approved, linked to the cohort's partner,
-- and holding an active assignment.
pred assigned[u: User, c: Cohort] {
  u in approvedFacilitators and u in c.partner.linked and u in c.lead + c.assistants
}
pred isLead[u: User, c: Cohort] {
  u in approvedFacilitators and u in c.partner.linked and u in c.lead
}
-- cohorts.has_working_lead
pred workingLead[c: Cohort] { some c.lead and c.lead in approvedFacilitators and c.lead in c.partner.linked }
pred canManage[u: User, c: Cohort] { u in Admin or isLead[u, c] }

-------------------------------------------------------------------------------
-- "Nothing else changes" helpers
-------------------------------------------------------------------------------

pred keepPeople    { approval' = approval and linked' = linked }
pred keepCohorts   { cstatus' = cstatus and lead' = lead and assistants' = assistants }
pred keepInvites   { Revoked' = Revoked and Expired' = Expired }
pred keepEnrol     { estatus' = estatus and joinedWith' = joinedWith }
pred keepSessions  { sstatus' = sstatus and recorded' = recorded }
pred keepProjects  { stage' = stage and members' = members and evaluated' = evaluated and cancelledBy' = cancelledBy }

-------------------------------------------------------------------------------
-- ACTIONS — one per service function
-------------------------------------------------------------------------------

-- accounts.apply_as_facilitator
pred applyToFacilitate[u: User] {
  no u.approval or u.approval = Rejected
  approval' = approval ++ u -> Pending
  linked' = linked
  keepCohorts and keepInvites and keepEnrol and keepSessions and keepProjects
}

-- accounts.set_facilitator_status  (admin approves, rejects or suspends).
-- Suspension always works at once, for safety. A cohort it leaves without a
-- working lead is listed on the admin dashboard until an admin assigns a new one.
pred setApproval[a: User, f: User, s: Approval] {
  a in Admin
  some f.approval
  approval' = approval ++ f -> s
  linked' = linked
  keepCohorts and keepInvites and keepEnrol and keepSessions and keepProjects
}

-- accounts.set_affiliation(active=True)
pred link[a: User, p: Partner, f: User] {
  a in Admin and some f.approval
  linked' = linked + p -> f
  approval' = approval
  keepCohorts and keepInvites and keepEnrol and keepSessions and keepProjects
}

-- accounts.set_affiliation(active=False): refused while f leads an open cohort
-- of this partner; f's assistant roles in this partner's cohorts end.
pred unlink[a: User, p: Partner, f: User] {
  a in Admin and some f.approval
  no c: partner.p | c.cstatus in openCohort and f in c.lead
  linked' = linked - p -> f
  assistants' = assistants - (partner.p) -> f
  approval' = approval
  cstatus' = cstatus and lead' = lead
  keepInvites and keepEnrol and keepSessions and keepProjects
}

-- cohorts.assign_facilitator(role="lead"): an old lead who can still act becomes
-- an assistant; a suspended or unlinked old lead's role ends.
pred assignLead[u: User, c: Cohort, f: User] {
  canManage[u, c]
  f in approvedFacilitators and f in c.partner.linked          -- _check_affiliation
  lead' = lead ++ c -> f
  assistants' = (assistants - c -> f) + c -> ((c.lead - f) & approvedFacilitators & c.partner.linked)
  cstatus' = cstatus
  keepPeople and keepInvites and keepEnrol and keepSessions and keepProjects
}

-- cohorts.assign_facilitator(role="assistant")
pred assignAssistant[u: User, c: Cohort, f: User] {
  canManage[u, c]
  f in approvedFacilitators and f in c.partner.linked
  f not in c.lead
  assistants' = assistants + c -> f
  lead' = lead and cstatus' = cstatus
  keepPeople and keepInvites and keepEnrol and keepSessions and keepProjects
}

-- cohorts.end_assignment (the lead cannot be removed)
pred endAssignment[u: User, c: Cohort, f: User] {
  canManage[u, c]
  f in c.assistants
  assistants' = assistants - c -> f
  lead' = lead and cstatus' = cstatus
  keepPeople and keepInvites and keepEnrol and keepSessions and keepProjects
}

-- cohorts.change_cohort_status (becoming active needs a working lead)
pred changeStatus[u: User, c: Cohort, to: CStatus] {
  canManage[u, c]
  to in c.cstatus.canMove
  (c.cstatus = CCompleted and to = CActive) implies u in Admin
  to = CActive implies workingLead[c]
  cstatus' = cstatus ++ c -> to
  lead' = lead and assistants' = assistants
  keepPeople and keepInvites and keepEnrol and keepSessions and keepProjects
}

-- cohorts.revoke_invite (the view only lets the lead do it)
pred revoke[u: User, i: Invite] {
  isLead[u, i.icohort]
  Revoked' = Revoked + i
  Expired' = Expired
  keepPeople and keepCohorts and keepEnrol and keepSessions and keepProjects
}

-- time passes and a code reaches its expiry date
pred expire[i: Invite] {
  Expired' = Expired + i
  Revoked' = Revoked
  keepPeople and keepCohorts and keepEnrol and keepSessions and keepProjects
}

-- cohorts.join_cohort
--   An existing enrollment is returned first. A withdrawn one is made active
--   again only if the code still works and the cohort is open (no new seat used).
pred join[u: User, i: Invite] {
  u in Verified
  let ex = { e: Enrollment | e.ecohort = i.icohort and e.person = u and some e.estatus } {
    some ex implies {
      (some ex & estatus.EWithdrawn) implies
        (i not in Revoked and i not in Expired and i.icohort.cstatus in openCohort)
      estatus' = estatus ++ ((ex & estatus.EWithdrawn) -> EActive)
      joinedWith' = joinedWith ++ ((ex & estatus.EWithdrawn) -> i)
    } else {
      i not in Revoked and i not in Expired and i.icohort.cstatus in openCohort
      some e: Enrollment | e.ecohort = i.icohort and e.person = u and no e.estatus
        and estatus' = estatus + e -> EActive
        and joinedWith' = joinedWith ++ e -> i
    }
  }
  keepPeople and keepCohorts and keepInvites and keepSessions and keepProjects
}

-- cohorts.withdraw_enrollment
pred withdraw[u: User, e: Enrollment] {
  e.person = u and e.estatus = EActive
  estatus' = estatus ++ e -> EWithdrawn
  joinedWith' = joinedWith
  keepPeople and keepCohorts and keepInvites and keepSessions and keepProjects
}

-- learning.confirm_programme_completion (with or without an override reason)
pred confirmProgramme[u: User, e: Enrollment] {
  canManage[u, e.ecohort]
  e.estatus = EActive
  estatus' = estatus ++ e -> ECompleted
  joinedWith' = joinedWith
  keepPeople and keepCohorts and keepInvites and keepSessions and keepProjects
}

-- cohorts.schedule_session — only in planned or active cohorts
pred scheduleSession[u: User, c: Cohort, s: Session] {
  assigned[u, c] and c.cstatus in openCohort
  s.scohort = c and no s.sstatus
  sstatus' = sstatus + s -> SScheduled
  recorded' = recorded
  keepPeople and keepCohorts and keepInvites and keepEnrol and keepProjects
}

-- cohorts.record_attendance — only while the session is scheduled (not finalized
-- or cancelled). Modelled one person at a time: marking or clearing one entry.
pred markAttendance[u: User, s: Session, e: Enrollment] {
  assigned[u, s.scohort]
  s.sstatus = SScheduled
  e.ecohort = s.scohort and e.estatus in EActive + ECompleted
  recorded' = recorded + s -> e
  sstatus' = sstatus
  keepPeople and keepCohorts and keepInvites and keepEnrol and keepProjects
}

pred clearAttendance[u: User, s: Session, e: Enrollment] {
  assigned[u, s.scohort]
  s.sstatus = SScheduled
  e in s.recorded
  recorded' = recorded - s -> e
  sstatus' = sstatus
  keepPeople and keepCohorts and keepInvites and keepEnrol and keepProjects
}

-- cohorts.finalize_session
pred finalize[u: User, s: Session] {
  assigned[u, s.scohort]
  some s.sstatus and s.sstatus != SCancelled
  sstatus' = sstatus ++ s -> SFinalized
  recorded' = recorded
  keepPeople and keepCohorts and keepInvites and keepEnrol and keepProjects
}

-- cohorts.reopen_attendance — the lead (or an admin) unlocks finalized attendance
pred reopenAttendance[u: User, s: Session] {
  canManage[u, s.scohort]
  s.sstatus = SFinalized
  sstatus' = sstatus ++ s -> SScheduled
  recorded' = recorded
  keepPeople and keepCohorts and keepInvites and keepEnrol and keepProjects
}

-- cohorts.cancel_session
pred cancelSession[u: User, s: Session] {
  assigned[u, s.scohort]
  s.sstatus = SScheduled
  sstatus' = sstatus ++ s -> SCancelled
  recorded' = recorded
  keepPeople and keepCohorts and keepInvites and keepEnrol and keepProjects
}

-- projects.create_project
pred createProject[u: User, c: Cohort, p: Project] {
  assigned[u, c] and c.cstatus in openCohort
  p.pcohort = c and no p.stage
  stage' = stage + p -> Idea
  members' = members and evaluated' = evaluated and cancelledBy' = cancelledBy
  keepPeople and keepCohorts and keepInvites and keepEnrol and keepSessions
}

-- projects.add_member — not on completed or cancelled projects
pred addMember[u: User, p: Project, e: Enrollment] {
  assigned[u, p.pcohort] and some p.stage and p.stage not in PCompleted + PCancelled
  e.ecohort = p.pcohort and e.estatus in EActive + ECompleted
  members' = members + p -> e
  (p.stage = Idea) implies stage' = stage ++ p -> Team else stage' = stage
  evaluated' = evaluated and cancelledBy' = cancelledBy
  keepPeople and keepCohorts and keepInvites and keepEnrol and keepSessions
}

-- projects.remove_member — not on completed or cancelled projects
pred removeMember[u: User, p: Project, e: Enrollment] {
  assigned[u, p.pcohort] and p.stage not in PCompleted + PCancelled
  e in p.members
  members' = members - p -> e
  stage' = stage and evaluated' = evaluated and cancelledBy' = cancelledBy
  keepPeople and keepCohorts and keepInvites and keepEnrol and keepSessions
}

-- projects.update_project(stage=...) by a member or a facilitator
pred setStage[u: User, p: Project, st: Stage] {
  assigned[u, p.pcohort] or (some m: p.members | m.person = u and m.estatus != EWithdrawn)
  p.stage in editableStages and st in editableStages
  stage' = stage ++ p -> st
  members' = members and evaluated' = evaluated and cancelledBy' = cancelledBy
  keepPeople and keepCohorts and keepInvites and keepEnrol and keepSessions
}

-- projects.save_evaluation(submit=True)
pred submitEvaluation[u: User, p: Project, e: Enrollment] {
  e.person = u and e in p.members and e.estatus != EWithdrawn
  some p.stage and p.stage != PCancelled and e not in p.evaluated
  evaluated' = evaluated + p -> e
  (p.stage in Idea + Team + Planning + Implementation)
    implies stage' = stage ++ p -> Evaluation else stage' = stage
  members' = members and cancelledBy' = cancelledBy
  keepPeople and keepCohorts and keepInvites and keepEnrol and keepSessions
}

-- projects.confirm_completion
--   completion_conditions counts only evaluations from people still on the team.
pred confirmProject[u: User, p: Project] {
  isLead[u, p.pcohort]
  p.stage in Implementation + Evaluation
  some p.members and some (p.evaluated & p.members)
  stage' = stage ++ p -> PCompleted
  members' = members and evaluated' = evaluated and cancelledBy' = cancelledBy
  keepPeople and keepCohorts and keepInvites and keepEnrol and keepSessions
}

-- projects.cancel_project — the lead or an admin, never a completed project
pred cancelProject[u: User, p: Project] {
  canManage[u, p.pcohort]
  some p.stage and p.stage not in PCompleted + PCancelled
  stage' = stage ++ p -> PCancelled
  cancelledBy' = cancelledBy ++ p -> u
  members' = members and evaluated' = evaluated
  keepPeople and keepCohorts and keepInvites and keepEnrol and keepSessions
}

pred nothingHappens {
  keepPeople and keepCohorts and keepInvites and keepEnrol and keepSessions and keepProjects
}

-------------------------------------------------------------------------------
-- How the world starts and moves
-------------------------------------------------------------------------------

-- Start right after cohorts were created (cohorts.create_cohort): each cohort is
-- planned and has one lead who is approved and linked to its partner.
pred init {
  no estatus and no joinedWith
  no Revoked and no Expired
  no sstatus and no recorded
  no stage and no members and no evaluated and no cancelledBy
  all c: Cohort | c.cstatus = CPlanned and one c.lead and c.lead in approvedFacilitators
                  and c.lead in c.partner.linked and no c.assistants
}

fact traces {
  init
  always (
    nothingHappens
    or (some u: User | applyToFacilitate[u])
    or (some a, f: User, s: Approval | setApproval[a, f, s])
    or (some a, f: User, p: Partner | link[a, p, f] or unlink[a, p, f])
    or (some u, f: User, c: Cohort | assignLead[u, c, f] or assignAssistant[u, c, f] or endAssignment[u, c, f])
    or (some u: User, c: Cohort, to: CStatus | changeStatus[u, c, to])
    or (some u: User, i: Invite | revoke[u, i] or join[u, i])
    or (some i: Invite | expire[i])
    or (some u: User, e: Enrollment | withdraw[u, e] or confirmProgramme[u, e])
    or (some u: User, c: Cohort, s: Session | scheduleSession[u, c, s])
    or (some u: User, s: Session, e: Enrollment | markAttendance[u, s, e] or clearAttendance[u, s, e])
    or (some u: User, s: Session | finalize[u, s] or cancelSession[u, s] or reopenAttendance[u, s])
    or (some u: User, c: Cohort, p: Project | createProject[u, c, p])
    or (some u: User, p: Project, e: Enrollment | addMember[u, p, e] or removeMember[u, p, e] or submitEvaluation[u, p, e])
    or (some u: User, p: Project, st: Stage | setStage[u, p, st])
    or (some u: User, p: Project | confirmProject[u, p] or cancelProject[u, p])
  )
}

-------------------------------------------------------------------------------
-- Sanity runs: these should find an example (shows the model is not empty)
-------------------------------------------------------------------------------

run someoneJoins { eventually some e: Enrollment | e.estatus = EActive } for 3 but 6 steps
run aProjectIsCompleted { eventually some p: Project | p.stage = PCompleted } for 3 but 12 steps

-------------------------------------------------------------------------------
-- RULES WE EXPECT TO ALWAYS HOLD
-- Each one is also tested against the real code in tests/test_logic_rules.py.
-------------------------------------------------------------------------------

-- R1. An open cohort only loses its working lead when that lead is suspended
--     (or otherwise stops being approved). Unlinking cannot do it.
assert OnlySuspensionCostsACohortItsLead {
  always all c: Cohort |
    (c.cstatus in openCohort and workingLead[c] and after not workingLead[c])
      implies c.lead.approval' != Approved
}
check OnlySuspensionCostsACohortItsLead for 3 but 8 steps

-- R1b. A cohort only becomes active with a working lead.
assert CohortsBecomeActiveOnlyWithAWorkingLead {
  always all c: Cohort |
    (c.cstatus != CActive and after c.cstatus = CActive) implies after workingLead[c]
}
check CohortsBecomeActiveOnlyWithAWorkingLead for 3 but 8 steps

-- R2. "Facilitators can only run cohorts for partners they are linked to":
--     everyone assigned to an open cohort is linked to its partner.
assert OpenCohortTeamsAreLinkedToThePartner {
  always all c: Cohort | c.cstatus in openCohort implies (c.lead + c.assistants) in c.partner.linked
}
check OpenCohortTeamsAreLinkedToThePartner for 3 but 8 steps

-- R3. Nobody becomes active in a cohort that is cancelled, completed or archived.
assert NobodyJoinsAClosedCohort {
  always all e: Enrollment |
    (e.estatus != EActive and after e.estatus = EActive) implies e.ecohort.cstatus in openCohort
}
check NobodyJoinsAClosedCohort for 3 but 8 steps

-- R3b. A withdrawn (revoked) or expired code never lets anyone in.
assert DeadCodesLetNobodyIn {
  always all e: Enrollment |
    (e.estatus != EActive and after e.estatus = EActive) implies e.joinedWith' not in Revoked + Expired
}
check DeadCodesLetNobodyIn for 3 but 8 steps

-- R4. Sessions are only scheduled in planned or active cohorts.
assert NoSessionsInClosedCohorts {
  always all s: Session | (no s.sstatus and some s.sstatus') implies s.scohort.cstatus in openCohort
}
check NoSessionsInClosedCohorts for 3 but 6 steps

-- R5. Once attendance is finalized it does not change (until the lead reopens it).
assert FinalizedAttendanceIsFrozen {
  always all s: Session | s.sstatus = SFinalized implies s.recorded' = s.recorded
}
check FinalizedAttendanceIsFrozen for 3 but 8 steps

-- R6. A completed project stays completed.
assert CompletedProjectsStayCompleted {
  always all p: Project | p.stage = PCompleted implies after p.stage = PCompleted
}
check CompletedProjectsStayCompleted for 3 but 12 steps

-- R7. Only the cohort's lead (or an administrator) cancels a project.
assert OnlyTheLeadCancelsProjects {
  always all p: Project, u: User |
    (no p.cancelledBy and p.cancelledBy' = u) implies (u in Admin or isLead[u, p.pcohort])
}
check OnlyTheLeadCancelsProjects for 3 but 8 steps

-- R8. A project is confirmed complete only if someone CURRENTLY on the team evaluated it.
assert CompletionNeedsACurrentMembersEvaluation {
  always all p: Project |
    (p.stage != PCompleted and after p.stage = PCompleted) implies some (p.evaluated & p.members)
}
check CompletionNeedsACurrentMembersEvaluation for 3 but 14 steps

-- R9. The team of a completed or cancelled project is frozen.
assert ClosedProjectTeamsAreFrozen {
  always all p: Project | p.stage in PCompleted + PCancelled implies p.members' = p.members
}
check ClosedProjectTeamsAreFrozen for 3 but 14 steps

-------------------------------------------------------------------------------
-- Rules that held even before the fixes
-------------------------------------------------------------------------------

-- A cohort never has two leads, and the lead is never also listed as an assistant.
assert LeadIsNeverAlsoAnAssistant {
  always all c: Cohort | no c.lead & c.assistants
}
check LeadIsNeverAlsoAnAssistant for 3 but 8 steps

-- Withdrawn participants are never on a team going forward via addMember.
assert OnlyEnrolledPeopleAreAddedToTeams {
  always all p: Project, e: Enrollment |
    (e not in p.members and e in p.members') implies (e.ecohort = p.pcohort and e.estatus in EActive + ECompleted)
}
check OnlyEnrolledPeopleAreAddedToTeams for 3 but 8 steps
