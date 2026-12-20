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

# Independent review - rounds 4 to 9 (IL-DE-005 and IL-DE-006)

Rounds 1 to 3 covered IL-DE-001, IL-DE-003 and IL-DE-004 and are recorded
verbatim above. Rounds 4 to 9 ran in the same Muse thread on the same branch,
each asking for one verdict on the cumulative set. The verdict lines are quoted
as received; the full transcripts, including Muse's reasoning and the files it
read, are in the Muse thread itself, and the register carries each finding with
the source lines it names.

- Round 4, candidate `917232b` - **REJECT - EXACT FINDING**: a mixed-scope
  reaction frame, `to` set correctly and `group` naming a group the caller is
  not in, still wrote into that group and was published to its members.
- Round 5, candidate `86d2a1e` - **REJECT - EXACT FINDING**: reacting to a
  self-message crashed with `KeyError` on the empty participation set, which the
  socket handler does not catch.
- Round 6, candidate `47bc904` - **REJECT - EXACT FINDING**: a frame's
  `client_ref` reaches a `String(64)` column unchecked. Muse named
  `content_ciphertext`; the column was `client_ref`, and the register records
  the correction.
- Round 7, candidate `68e5bc9` - **REJECT - EXACT FINDING**: `content`,
  `media_key` and `media_mime` are passed unchecked from raw frames into
  Text/`String(500)`/`String(100)` columns, the same mechanism one field over.
- Round 8, candidate `09998c0` - **REJECT - EXACT FINDING**: the sender-key
  branch passes frame `content` to `save_message` and catches only
  `NotAMember`, so the new validation error drops the caller's socket there.
- Round 9, candidate `09998c06` - **ACCEPT** on the cumulative set, with the
  recorded residuals (IL-DE-002 parked, the exactly-one constraint, the
  IL-DE-004 pre-merge data condition) named as owner decisions rather than open
  defects.

Every finding above was verified in the source before it was fixed, and each
fix landed with a test that failed before it. The two corrections in the other
direction are recorded too: the `content_ciphertext` attribution in round 6, and
the register's own claim about how many frame branches catch the error, which
round 8 caught.
