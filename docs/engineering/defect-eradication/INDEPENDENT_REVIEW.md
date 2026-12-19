# Independent review - IL-DE-001

Mission IL-SOVEREIGN-DEFECT-ERADICATION-01. Review rounds D and E of the
Instinct x Muse protocol (directive sections 5.3 and 24).

- Defect: IL-DE-001, a group's AI consent state readable by a non-member.
- Baseline: `43485f362bcc5750491536a2e9cc28737f449fb9`.
- Candidate: `47c513f20c7cea1b774c3ef919a493b3e7298fff`, draft PR #5.
- CI: run 50547698469, five jobs, all successful.
- Reviewer: Muse, reached in its own web application under the Director's
  account, given the defect statement, the diff, the CI evidence, the known
  limitations and four explicit questions. Muse read the repository itself at
  the candidate SHA rather than relying on the summary, and did not run the
  test suite. Its GitHub access was granted one command at a time, for
  read-only operations on this public repository.

## Verbatim reply

```
Independent review of IL-DE-001 at candidate 47c513f — reading the repo source myself, not your summary, across the six routes you named.

Read from the repository at candidate 47c513f20c7cea1b774c3ef919a493b3e7298fff; the branch head was still that SHA when I rechecked at the end, and PR #5's base is 43485f362bcc5750491536a2e9cc28737f449fb9. I also verified CI run 50547698469 has five completed, successful check runs. I did not run the tests myself.

1. Is the fix complete, or is there a path that still leaks the roster?

The AI-consent paths themselves are closed, but the roster is still reachable through an unauthorized-membership path, so the fix is not complete as roster protection.

Verified closed in the diff:

require_membership raises NotAMember when the caller is absent from the member list (app/services/ai_consent_service.py:143-154), and require_group calls it before reading consent rows (ai_consent_service.py:171-185).
_require_consent maps that to 404 "group not found" (app/api/routes/ai.py:124-138). It is the shared gate for smart replies, translate, and moderate (ai.py:300-347). One correction to the defect statement: there is no group summarize endpoint in this file; summarize is direct-only at POST /chats/{peer_id}/summary (ai.py:259-283).
read_consent checks membership before has_consent (ai.py:176-188), and set_consent checks before both grant and revoke (ai.py:233-250).
Scanning all 20 Python files in app/api/routes/ and all 19 in app/services/ at the candidate, ai.py is the only caller of ai_consent_service; there is no second consent route bypassing the check.

The remaining path is the legacy join route, which is mounted alongside the newer entry routes (app/main.py:86-87):

group_entry.set_join_mode keeps the legacy boolean as join_approval_required = join_mode == REQUEST_APPROVAL (app/api/routes/group_entry.py:404-405), so an invite-only group has join_approval_required = False, exactly like an open group.
The newer submit_request correctly refuses invite-only groups (group_entry.py:438-441) and checks bans first (group_entry.py:430-431).
The legacy request_join never reads join_mode, never checks bans, and never checks the verification form. It only checks existence/archived, existing membership, and a pending request (app/api/routes/groups.py:275-288), then auto-joins whenever join_approval_required is false (groups.py:290-299).

So an authenticated non-member holding an invite-only group's id can POST /api/v1/groups/{group_id}/join, become a member without an invite, and then read the roster through GET /groups/{group_id}/members (groups.py:166-189) and the consent state through the now-fixed AI routes. The same legacy route also lets a banned or rejected user create a fresh pending request in an approval-required group, bypassing _assert_not_banned and the form. The fix is for request_join to consult join_mode, ban state, form, and rejoin policy — or delegate to the same logic as submit_request — with a regression test that an outsider's legacy join against an invite-only group returns 403 and creates no GroupMember row.

2. Can a non-member learn anything about a group through the other named routes?

Yes — existence and pre-join information, by design; and, via the legacy join above, membership itself in the invite-only case. No other direct roster, consent, or history leak in the named files:

groups.py: member list is membership-gated (groups.py:172-173, same 403 for unknown and real groups), my_groups only returns the caller's groups (groups.py:108-113), and leave/remove/join-request administration all check membership or admin rank first. Only request_join reveals existence (404 vs 201/409) and, per above, more.
group_entry.py: GET /{group_id}/forms/active is deliberately readable by any authenticated user and returns the form's name, description, and fields, or null, with 404 for unknown/archived groups (group_entry.py:369-383; the docstring at 375-378 states this intent). submit_request reveals existence, invite-only status, the caller's own ban/rejection state, and open-vs-approval outcome (group_entry.py:430-510). my_request returns only the caller's own request (group_entry.py:519-530). Every moderator/admin route goes through _require_rank, which 404s non-members before any group data is read (group_entry.py:202-213).
group_messages.py: send and history both delegate to the service, which asserts membership before saving or reading and maps failure to the same 404 (group_messages.py:70-84, 106-115; app/services/group_message_service.py:42-54, 163-196).
chats.py: no group data — the conversation list filters Message.group_id.is_(None) (chats.py:71-74) and history is peer-to-peer only (chats.py:154-161).
ai.py / ai_consent_service.py: no group information to a non-member beyond the known direct-scope issue you recorded as IL-DE-002, which I am not counting against this diff.

3. Did any legitimate member path break?

No, by source; partly by test. A member still reads consent state and grants consent — both covered by tests/test_ai_consent_scope.py:150-171. Withdrawal works by source (ai.py:247-250 into revoke, ai_consent_service.py:85-99) but has no test in the new file. A member reaches the AI endpoints when everyone has consented, and gets the intended 403 with waiting_on names when someone has not (ai.py:124-152); neither member-AI outcome is exercised by the six new tests, which cover outsider read/write/translate, member read/grant, and the service refusal. The shared _require_consent gate makes the smart-replies and moderate cases a sound source inference, but they are inference, not test evidence. Two pre-existing behaviors the diff does not change: a member reading state when everyone agreed gets total_participants = 0 (ai.py:199-203), and a removed member can no longer withdraw a consent row granted while they were a member, though that row no longer counts because require_group only counts current members (ai_consent_service.py:175-190).

4. Verdict

REJECT - legacy POST /groups/{group_id}/join (app/api/routes/groups.py:268-312) auto-joins a non-member into an invite-only group because set_join_mode maps invite-only to join_approval_required = False (app/api/routes/group_entry.py:405) and the legacy route checks neither join_mode, bans, nor the verification form, after which the roster and AI consent state are readable as a member; candidate 47c513f20c7cea1b774c3ef919a493b3e7298fff.
```

## Instinct's response

**Accepted.** The verdict stands as returned. The finding is correct, and it
is worse than a gap in this fix: it is a second way into the same roster.

I verified it in the source at the candidate SHA:

- `app/api/routes/group_entry.py:405` derives the legacy boolean as
  `join_approval_required = (body.join_mode == GroupJoinMode.REQUEST_APPROVAL)`,
  so `INVITE_ONLY` yields `False`, indistinguishable from an open group.
- `app/api/routes/groups.py:268-312` (`request_join`) reads neither
  `join_mode`, nor the ban list, nor the verification form, and at
  `groups.py:290-299` it inserts the membership whenever
  `join_approval_required` is false.
- `app/api/routes/group_entry.py:430-441` shows what the newer route does
  instead: ban check first, then an explicit refusal for invite-only groups.
  The two routes disagree about the same group, and both are mounted.

Recorded as IL-DE-003 in `DEFECT_REGISTER.md`, severity High, state
CONFIRMED, fix queued. IL-DE-001 itself stays `FIXED_TESTED` and does not
become `REVIEW_ACCEPTED`, because the reviewer withheld acceptance for a
reason that is still open.

**Also accepted:** Muse's correction that there is no group summarize
endpoint - summarize is direct-only at `POST /chats/{peer_id}/summary`. The
defect statement and the register say "the AI endpoints", not "summarize a
group", so nothing needed correcting, but the note is accurate and stays.

**Not disputed:** withdrawal has no test in the new file, and the member-AI
outcomes are source inference rather than test evidence. Both are true. They
are coverage gaps, not defects in the fix, and the next pass adds the
withdrawal case.

## What this review does not cover

The cumulative change set (directive section 24) has not been reviewed: at the
time of this review the cumulative set was one defect. Muse has not seen a fix
for IL-DE-003, because there is not one yet.


---

# Independent review, round 2 - the cumulative change set

Requested after IL-DE-003 was fixed: IL-DE-001 plus IL-DE-003 together, at
`aa2ea60f311a88c16654d5cd4de7a9f1b6ffe184`, with the delegation explained and
the parity tests named. Same reviewer, same method: Muse read the branch
itself.

## Verbatim reply

```
I searched (GroupMember( sites and member_count/full_name/waiting_on across app/api and app/services). Consent read/write and the shared AI gate check membership first and answer non-members 404 (ai.py:133-138, 176-184, 233-241; ai_consent_service.py:133-154, 171-173). The members list is member-only (groups.py:173-174), my_groups returns only the caller's groups, group history/send are member-only, and request lists/counts, bans, and audit log require moderator/admin rank. What a non-member can still learn, by design as before: that a group id exists and its join mode (404 vs 403 vs 201 from the entry routes), and the active form's questions (group_entry.py:369-384). IL-DE-002 (direct scope) remains as you recorded it.

Test gaps worth naming: the parity file covers the three modes, invite-only, group ban on an open group, epoch bump, and pending creation — but no form group (the crash above), no platform ban, no expired/rejected/more-info resubmission, and no message/answers/expiry/snapshot assertions. The updated test_controlled_group_entry.py assertion is correct now: it checks the ban check in request_entry and that submit_request delegates, though it still doesn't assert that groups.request_join delegates — the parity tests cover that behaviourally.

REJECT - EXACT FINDING: POST /groups/{id}/join on a REQUEST_APPROVAL group with a verification form raises AttributeError (500) instead of the 422 /entry-request returns, because request_entry passes answers=None into validate_answers (groups.py:283-285, group_entry.py:425,489, form_validation.py:256); and create_group with join_approval_required=false leaves join_mode=request_approval, silently converting a legacy-created open group to approval-required (groups.py:134-140, app/models/group.py:132-136).
```

## Instinct's response

**Accepted in full.** Both findings are real.

The first one is a regression I introduced: the older route passes
`answers=None`, and `validate_answers` dereferences its argument, so a
form-gated group answered the legacy route with a 500 where the caller was
owed a 422. Fixed by passing `answers or {}`, with a new parity test that
drives both routes against a form-gated group and asserts 422 with
`field_errors` from each. Verified before the guard: AttributeError,
'NoneType' object has no attribute 'get'. After: 8 of 8 parity tests pass.

The second is pre-existing and is recorded as IL-DE-004: the legacy create
route never sets `join_mode`, so a client asking for an open group gets the
column default, `request_approval`. Not fixed in this pass; it has its own
entry in the register with the fix direction.

Muse's test-gap list is also fair: no platform-ban case, no expired or
rejected resubmission, and no assertions on the stored message, answers,
expiry or form snapshot. Those belong in the next pass, with the parity file
extended rather than a second file added.


---

# Independent review, round 3 - the cumulative change set after IL-DE-004

Candidate `0eb9ab83db80438af5e30dd92f217920cf5b8857`, CI run 50552450497, five
jobs all successful. Asked to confirm IL-DE-004 was closed, that IL-DE-003
stayed closed, and that nothing in the cumulative set changed legitimate
behaviour.

## Verbatim reply

```
Round 3 — reading the repository at candidate 0eb9ab83 against baseline, checking IL-DE-004 and whether IL-DE-003 stayed closed.

Clone is slow, so I'll read the pinned candidate directly through the GitHub connector instead — PR files/commits first, then the decisive source files.

PR #5 head is exactly the candidate, base is the baseline, 10 files. Now pulling the full source at that SHA.

The diff patches for all 10 files are in hand; reading the parity tests and the defect register while the clone finishes for a full-tree search.

Checking CI on the candidate, and whether any backfill/reconciliation exists for groups already stored with the drifted flag/mode pair.

Clone is waiting on approval; I'll work from the connector patches plus targeted searches instead of stalling on it.

Reading the checked-out source as plain text to verify set_join_mode, the create schema default, and membership-creation sites, cross-checked against the candidate patches.

Read from the repository at candidate 0eb9ab83db80438af5e30dd92f217920cf5b8857 against baseline 43485f36 — 10 files, +1168/−73, as the cumulative set. I rechecked at the end: the branch head and PR #5 head are still that SHA, base still 43485f36, still draft. CI run 50552450497: Backend (pytest), Frontend, Security, and image-build successful when I checked; Android still in progress. I did not run the tests myself.

1. Is IL-DE-004 closed, and is the mapping right both ways?
Yes. create_group now writes both columns from the one input it receives (groups.py:138,144-148): join_approval_required=true → REQUEST_APPROVAL, false → OPEN, and the schema default is true (groups.py:59), so an omitted flag stores a gated group, consistently in both columns. That is the exact inverse of set_join_mode, which writes join_approval_required = (join_mode == REQUEST_APPROVAL) (group_entry.py:400,405). The legacy route still cannot create an INVITE_ONLY group, which is correct — the boolean cannot express it. I also grepped app/ at the candidate: groups.py:134 is the only Group( creation site, and create plus set_join_mode are the only two places that write join_mode or the boolean, so no other app write path reintroduces the drift.

2. Is IL-DE-003 still closed, and do the new tests paper over anything?
Still closed. Both routes delegate to the one decision (groups.py:293-295, group_entry.py:536-542), and the order inside request_entry is ban check (:439), already-a-member (:441), INVITE_ONLY → 403 (:446-449), then existing-request/expiry/rejoin handling, then the OPEN immediate join (:473). The round-2 crash is fixed at group_entry.py:493 (answers or {}), so a form-gated group answers the legacy route 422 with field_errors, same as entry-request.

The parity file is 11 test functions, 13 cases with parametrization, real HTTP against a real database, and it asserts rows, not just status codes: membership and request presence/status in every mode, no member and no request row for invite-only on the legacy route, epoch bump on open join, both columns in both directions on legacy create, and message/answers/form snapshot/expiry on the stored record. It does not paper over a behaviour the code lacks — I verified each asserted path in the source. Three minor gaps, none hiding a defect: the named invite-only test posts only the legacy route (the parametrized case covers both jointly); the expired-request test asserts 201/pending but not that expires_at was refreshed into the future (the code does refresh it, group_entry.py:514-516); and the create test asserts the stored columns rather than a create-then-join end to end (covered jointly by the open-group parity case).

3. Any remaining way in, or to learn membership/consent?
No self-service way. GroupMember( creation sites in app/ at the candidate are exactly four: group creation as owner (groups.py:154), the OPEN branch of request_entry (group_entry.py:474), and the two admin approve paths (groups.py:342, group_entry.py:652). There is no invite-acceptance endpoint. The only remaining way into an invite-only group is an admin approving a request that was already pending before the mode was switched — including the legacy decide route (groups.py:315-345), which still approves an expired pending request without rechecking expiry or bans. That is an admin decision and pre-existing, not a bypass, but it is worth naming in the register.

On disclosure: consent read/write and the shared AI gate check membership first and answer non-members 404 (ai_consent_service.py:152-154,171-173), the members list is member-only (groups.py:183-184), and my search of waiting_on/member_count/full_name across app/api and app/services found no other non-member path to the roster or consent state. What a non-member can still learn is by design, as before: that a group id exists and its join mode (404 vs 403 vs 201), and the active form's questions (group_entry.py:369-383). IL-DE-002 (direct scope) is unchanged, as recorded.

4. Legitimate behaviour changes
For correctly-stored groups, none unintended: OPEN still joins immediately with the epoch bump, REQUEST_APPROVAL still creates a pending request with message, validated answers, form snapshot and expiry, INVITE_ONLY still refuses, and both response models and 201s are unchanged. The changes on the legacy route are the intended unification: bans, platform bans, form gating, expiry and the rejoin policy now apply there too, and legacy pending requests now expire. A newly created legacy "open" group is now open on both routes, where entry-request previously gated it — that aligns behaviour with what the creator asked for and what GroupOut reports.

One operational residual, not a code defect in this set: there is no backfill in the 10 files for groups already stored drifted (join_approval_required=false with join_mode=request_approval). That combination cannot be produced by set_join_mode or by the fixed create route — only by the old legacy create — so before this is merged and deployed, count those rows in the deployed database and either confirm there are none or backfill them to join_mode='open'; otherwise those specific groups, which the baseline legacy route admits as open, become approval-gated on both routes. Separately, the docs at this candidate are stale: the register still records IL-DE-004 as CONFIRMED/not fixed and the review doc still says 8 parity tests. Update both with this verdict.

5. Verdict

ACCEPT
```

## Instinct's response

**ACCEPT, recorded.** This is the first round that found no defect in the
code, and the two things it did raise are answered rather than argued with.

The documentation note is correct and is fixed in the same commit as this
entry: the register had IL-DE-004 as CONFIRMED and this file said eight
parity tests, both stale at that candidate.

The data condition is correct and is not something I can close: rows created
by the old legacy route carry `join_approval_required = false` with
`join_mode = 'request_approval'`, and the fixed routes would gate groups the
old route admitted as open. It is recorded as a PRE-MERGE CONDITION on
IL-DE-004 with the exact query shape, and it belongs to the Director because
it is a decision about data in a deployed database.
