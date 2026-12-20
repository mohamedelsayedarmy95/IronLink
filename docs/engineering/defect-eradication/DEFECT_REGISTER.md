# IronLink defect register

Mission IL-SOVEREIGN-DEFECT-ERADICATION-01. Baseline: `staging/infra-recovery-03`
at `43485f362bcc5750491536a2e9cc28737f449fb9`. Repair branch:
`fix/ironlink-instinct-muse-hardening-20261220`.

This register is the single authoritative list. It starts from the findings
already written in the repository (`docs/REPOSITORY_AUDIT_v4.md`,
`docs/REPOSITORY_AUDIT_v5.md`, `docs/REMAINING_SCOPE.md`) and adds what this
pass confirmed in the source. Every entry says what was actually checked, at
which commit, and what is still unknown. Nothing here is a scanner guess.

## Read this first

- Branch `fix/ironlink-instinct-muse-hardening-20261220`, draft PR #5 against
  `staging/infra-recovery-03`. Nothing is merged, nothing is deployed, and
  nothing has been pushed outside this branch.
- Seven defects are fixed and accepted by the independent review: IL-DE-001,
  IL-DE-003, IL-DE-004, IL-DE-005, IL-DE-006, IL-DE-002 and IL-DE-007. Each
  carries a regression test that failed before its fix, and the review rounds
  that rejected earlier attempts are recorded in the entries rather than tidied
  away. CI is green on the accepted state of every one of them.
- IL-DE-008, the unbounded decode work one upload could cause, is fixed and
  tested on the branch and is with the reviewer.
- IL-DE-007, the free drain on the pre-key directory, is fixed to the owner's
  four numbers and accepted by the review. The numbers are his; this register
  carries a monitoring item to revisit two of them against real usage, not a
  recommendation to change them now.
- One thing waits on the owner before any merge: the IL-DE-004 pre-merge data
  condition, which needs the deployed database's identity proven at the
  deployment gate. The other two questions are settled: IL-DE-002 has a
  definition of a conversation and IL-DE-007 has his four numbers, both
  implemented and recorded in their entries.
- The register below is the whole record. Entries state what was checked, at
  which commit, and what is still unknown.

## Open condition before any merge

IL-DE-004 is accepted as a code change and carries a data condition that has to
be settled before this branch is merged and deployed: groups created by the old
legacy route are stored with `join_approval_required = false` and
`join_mode = 'request_approval'`, which the fixed routes read as gated.

**STAGING_DATABASE_COUNT_ZERO.** The repository owner ran the count himself on
2026-12-20 08:43:03 UTC: Neon project IronLink-Staging, project id
`raspy-sunset-80414560`, branch `production`, branch id
`br-summer-credit-akr99hdp`, database `ironlink_staging`, inside a `READ ONLY`
transaction with the existing owner role, no DML and no DDL. Result:
`legacy_approval_rows = 0`. It has not been repeated.

**PRODUCTION_DATABASE_COUNT_UNVERIFIED.** Zero on that database settles the
condition only if the deployed Render service is connected to that exact
logical database, and that link is not yet proven. What could be verified from
here, without reading any secret: the Neon organisation that owns the project
(`org-solitary-paper-36342606`) lists IronLink-Staging in AWS US West 2
(Oregon) with a single branch and recent compute activity, which matches the
scope above. What could not: the Render service's `DATABASE_URL` is masked in
the dashboard and reading it would be reading a secret, and the Render session
in the browser was signed out. One caution for whoever closes this: the
`psql -h pg.neon.tech` passwordless proxy host is shared by every project in the
organisation, so a match against it proves nothing; the project's own endpoint
host is the one to compare.

The owner confirmed the endpoint to compare against: `ep-damp-breeze-ak9g85sn`
on IronLink-Staging. The Render integration available to him exposes variable
names only, so the match cannot be proven without reading the value, and that
stays out of bounds. The endpoint is recorded here as the one to compare against
at the deployment gate, and the condition stays open. Until then this register keeps
`PRODUCTION_DATABASE_COUNT_UNVERIFIED`, and the count is required again at the
deployment gate.

## Register

| ID | Severity | Category | Component | State | One line |
|---|---|---|---|---|---|
| IL-DE-001 | High | Security | `app/services/ai_consent_service.py`, `app/api/routes/ai.py` | REVIEW_ACCEPTED (CI 50547698469) | A non-member could read a group's member roster through the AI consent state, and write a consent row for a group they are not in |
| IL-DE-002 | Medium | Security | `app/services/ai_consent_service.py` (`require_direct`, `has_direct_relationship`), `app/api/routes/ai.py` | REVIEW_ACCEPTED (Muse round 12, CI 50641018484) | The same missing-relationship check on the direct scope: a caller with no conversation with `peer_id` could learn that the account existed, its owner's name, and their consent state |
| IL-DE-003 | High | Security | `app/api/routes/groups.py` (`request_join`), `app/api/routes/group_entry.py` (`set_join_mode`) | REVIEW_ACCEPTED (CI 50552450497) | An invite-only group can be joined without an invite through the legacy join route, which never reads `join_mode`, the ban list or the verification form |
| IL-DE-004 | Medium | Correctness | `app/api/routes/groups.py` (`create_group`) | REVIEW_ACCEPTED (CI 50552450497) - pre-merge data condition open | A group created through the legacy route with `join_approval_required=false` is stored as `request_approval`, because the route never sets `join_mode` and the column default wins |
| IL-DE-005 | Medium | Security | `app/services/reaction_service.py` (`set_reaction`) | REVIEW_ACCEPTED (Muse round 9) - four review rounds folded in | Any authenticated user holding a message id could write a reaction into a conversation they are not part of, and on the socket path have it pushed to every member of a group they are not in. A frame naming the right person and the wrong group did the same thing after the first fix |
| IL-DE-006 | Medium | Robustness | `app/api/routes/websocket.py` (all frame branches and the dispatcher), `app/services/message_service.py`, `app/services/group_message_service.py` | REVIEW_ACCEPTED (Muse round 9) - three review rounds folded in | Raw frame fields reach typed and bounded columns unchecked - `client_ref`, `content`, `media_key`, `media_mime` - so a wrong type or an over-long value raises a database error the socket handler does not catch and the caller's connection drops instead of the frame being rejected |
| IL-DE-007 | Medium | Abuse resistance | `app/api/routes/keys.py` (`fetch_key_bundle`), `app/services/prekey_limits.py` | REVIEW_ACCEPTED (Muse round 14, CI 50642624484) | Any authenticated user can empty a peer's one-time pre-key pool one claim at a time, at no cost, after which every first message to that person falls back to X3DH without a one-time key and with weaker forward secrecy |
| IL-DE-009 | TBD | Abuse resistance | `app/api/routes/media.py` (upload routes), `app/services/storage_service.py` | PENDING CONFIRMATION / POLICY DESIGN | Uploads are bounded per request but not per account over time; no limiter on the upload routes, and the right limits need measurement before they can be set |
| IL-DE-008 | Medium | Resource exhaustion | `app/api/routes/media.py` (`_process_image`), `app/ocr.py` (`extract_text`, `_pdf_page_texts`) | REVIEW_ACCEPTED (Muse round 18) | A 50 MiB upload is not a 50 MiB bitmap: the store path and the OCR task both handed attacker-chosen bytes to a decoder with no bound on what it would produce, so a small file could make the server allocate a huge bitmap in the request path or walk an unbounded number of PDF pages in a worker |
| SEC-03 / RISK-01 | High | Security assurance | `frontend/lib/core/crypto/`, `libsignal_protocol_dart 0.8.2` | RESIDUAL_RISK | No independent cryptographic review of the Dart Signal implementation or the app-level composition around it |
| CI-03 | High | CI/CD | `render.yaml:41`, `render.yaml:44` | BLOCKED | `autoDeploy: true` to the only environment, on the branch that also carries unreviewed work |
| REL-04 | Medium | Reliability | message ordering | UNVERIFIED | Ordering guarantees undocumented and untested |
| PERF-01 | Unknown | Performance | Flutter client | EVIDENCE NOT AVAILABLE | No profiling on a real device, ever |
| TD-02 | Low | Engineering quality | repository | CONFIRMED | No ADRs for decisions that are already load-bearing |

Resolved findings carried from the earlier audits are recorded below rather
than deleted, so a later pass does not reopen them by accident.

---

## IL-DE-001 - a group's consent state was readable by a non-member

**Severity** High. **Category** Security - broken authorization, information
disclosure. **Baseline** `43485f362bcc5750491536a2e9cc28737f449fb9`.

**Affected component** `app/services/ai_consent_service.py`
(`require_group`, line 124 at baseline) and `app/api/routes/ai.py`
(`read_consent` line 150, `set_consent` line 194, `_require_consent` line 99).

**Evidence** `require_group` read the member list and returned it as the
"missing consent" set without ever asking whether the caller was in that
group. `read_consent` passed the result straight to `missing_names`, and the
403 body from `_require_consent` carried the same names in `waiting_on`. The
group routes deliberately keep the member list behind membership; this path
did not.

**Reproduction** A logged-in user who is not a member calls
`GET /api/v1/ai/consent?group_id=<any real group id>` and receives
`200` with `waiting_on` naming the members who have not agreed, plus
`total_participants`. `POST /api/v1/ai/translate` with that `group_id` returns
`403` with the same names. `PUT /api/v1/ai/consent` with that `group_id`
creates an `ai_consent` row for the outsider before any check runs.

**Impact** Anyone holding a group id - a removed member, a forwarded
invitation, a screenshot - can enumerate the current membership and its size,
and can leave rows in the consent table for groups they are not part of.
Group ids are UUIDs, so this needs an id in hand; it is not an enumeration of
the whole database.

**Root cause** Consent state was treated as a property of the group alone.
It is a property of the group *as seen by one of its members*: the answer is
a membership list, and nothing checked the caller's relationship to the scope.

**Fix** `require_membership(db, group_id, user_id)` resolves the member list
and raises `NotAMember` when the caller is not among them. `require_group`
calls it first, so every AI endpoint that needs group consent inherits the
check. `read_consent` and `set_consent` call it before reading or writing
anything, and every route maps `NotAMember` to `404 "group not found"` - the
same answer an unknown id gets, so the endpoint is not an oracle for which
groups exist.

**Regression test** `tests/test_ai_consent_scope.py` (6 tests, real HTTP
against a real PostgreSQL schema). Before the fix, 4 of the 6 fail: the read
returns the roster, the write leaves a row behind, the AI endpoint answers
403 with names, and the service has no `NotAMember` to raise. After the fix
all 6 pass, and the two member-path tests prove the check did not close the
feature.

**Instinct verdict** Fixed, tested. **Muse verdict** REJECT - the fix itself
was accepted as complete for the AI-consent paths, but Muse's review of the
same candidate found a separate path to the roster (IL-DE-003) and withheld
acceptance for that reason. The verbatim review is in `INDEPENDENT_REVIEW.md`.
**Muse verdict, round 3** ACCEPT on the cumulative set, which is the clean
round the directive requires; the state is `REVIEW_ACCEPTED`.

**Residual** The direct (one-to-one) scope had the same shape. It is IL-DE-002
below, fixed after the owner defined what counts as a conversation.

---

## IL-DE-003 - an invite-only group can be joined without an invite

**Severity** High. **Category** Security - broken authorization, membership
bypass. **Baseline** `43485f362bcc5750491536a2e9cc28737f449fb9`, still
present at `47c513f20c7cea1b774c3ef919a493b3e7298fff`. **State**
REVIEW_ACCEPTED. Found by Muse, verified in the source by Instinct, fixed and
tested here, and accepted by the independent review in round 3.

**Evidence** `app/api/routes/group_entry.py:405` sets the legacy boolean from
the new mode as `join_approval_required = (join_mode == REQUEST_APPROVAL)`, so
a group set to `INVITE_ONLY` carries `join_approval_required = False` - the
same value an open group carries. `app/api/routes/groups.py:268-312`
(`request_join`, the older route, still mounted in `app/main.py`) checks only
that the group exists, that the caller is not already a member and that no
request is pending; then, at `groups.py:290-299`, it joins the caller
immediately whenever `join_approval_required` is false. It never reads
`join_mode`, never calls the ban check, and never looks at the verification
form. The newer `submit_request` refuses invite-only groups
(`group_entry.py:438-441`) and checks bans first (`group_entry.py:430-431`),
so the two routes disagree about the same group.

**Impact** Any authenticated user holding an invite-only group's id becomes a
member without an invite, and from there reads the member roster
(`groups.py:166-189`), the group's message history, and the consent state that
IL-DE-001 just closed. The same route also lets a banned or previously
rejected user open a fresh pending request in an approval-required group,
skipping the ban check and the form.

**Fix direction (not implemented)** Make `request_join` consult the same
rules as `submit_request` - `join_mode`, ban state, verification form, rejoin
policy - or have it delegate to that logic rather than re-implementing a
subset. The regression test has to drive both routes against the same group
and assert they agree.

**Fix** `app/api/routes/group_entry.py` now holds the whole decision in one
function, `request_entry(db, group_id, user, message, answers)`. Both routes
call it: `submit_request` is a thin wrapper that validates the result into
`RequestOut`, and `groups.request_join` is a thin wrapper that validates it
into `JoinRequestOut`. The older route's own copy of the checks is gone, so
the two cannot drift apart again. Legitimate behaviour is unchanged: an open
group still joins directly and bumps the epoch, a request-approval group
still creates a pending request with its expiry, both response models are
untouched.

**Regression test** `tests/test_group_join_parity.py`, 13 tests today and 7
when this fix landed. Parametrized
over OPEN, REQUEST_APPROVAL and INVITE_ONLY: two fresh users, one group, one
POSTs `/join` and the other POSTs `/entry-request`, and the test asserts the
same status code, the same membership outcome and the same request state.
Plus the invite-only case named directly, the banned case, and the two
legitimate paths. Before the fix 3 of the 7 fail - "invite_only: /join said
201 and /entry-request said 403 for the same group", and a banned user
admitted by `/join` while `/entry-request` refused. After the fix 7 of 7 pass.
The file has since grown to 13 with the cases IL-DE-004 and review round 2
added: the legacy create mode both ways, a platform ban, an expired request, a
rejection with and without `allow_rejoin`, and the stored request record.

**Instinct verdict** Fixed, tested. Commits `3723cac` (the refactor) and
`aa2ea60` (the tests). CI run 50549742480 on `aa2ea60`: five jobs, all
successful. **Muse verdict, round 2** REJECT - EXACT FINDING, and it found a
real regression this refactor introduced: on a REQUEST_APPROVAL group with a
verification form, the older route passed `answers=None` into
`validate_answers`, which dereferences it, so the route returned 500 where
the caller was owed a 422. Fixed by passing `answers or {}` and covered by a
new parity test that drives both routes against a form-gated group and
asserts 422 with `field_errors` from each. Muse's second finding from that
round, the legacy create route, is IL-DE-004 above.

---

## IL-DE-004 - the legacy create route silently flips an open group to approval-required

**Severity** Medium. **Category** Correctness. **State** REVIEW_ACCEPTED.
Found by Muse in review round 2, fixed and tested by Instinct, accepted in
round 3. **Baseline**
`43485f362bcc5750491536a2e9cc28737f449fb9`, still present at `a11d268`.

**Evidence** `app/api/routes/groups.py:134-140` creates a group with
`join_approval_required=body.join_approval_required` and never sets
`join_mode`. The column default is `request_approval`
(`app/models/group.py:132-136`). So a legacy client that asks for an open
group (`join_approval_required=false`) gets a group whose `join_mode` is
`request_approval`, and every newer read path - the entry routes, the group
settings screen - treats it as gated.

**Impact** Not a way in: it errs restrictive. It is a silent change of the
access policy the creator chose, and the creator has no reason to look for it
because the flag they set reads back correctly.

**Fix** `create_group` now derives `join_mode` from the legacy boolean it
receives, the same mapping `set_join_mode` writes on every later change:
`REQUEST_APPROVAL` when `join_approval_required` is true, `OPEN` when false.
Commit `da6d391`, candidate `0eb9ab83db80438af5e30dd92f217920cf5b8857`.

**Regression test** `test_the_legacy_create_route_stores_the_mode_it_was_asked_for`
creates through the legacy route both ways and asserts both columns agree with
what was asked. Before the fix it fails with
`assert 'request_approval' == <GroupJoinMode.OPEN: 'open'>`; after it passes.

**Instinct verdict** Fixed, tested. CI run 50552450497 on that SHA: five jobs,
all successful. **Muse verdict, round 3** ACCEPT, with one condition recorded
below and one documentation note that this entry answers.

**PRE-MERGE CONDITION, from Muse round 3.** Groups created by the old legacy
route before this fix are stored with `join_approval_required = false` and
`join_mode = request_approval`. The old route admitted those as open; the
fixed routes read `join_mode` and would gate them. That pair cannot be produced
by `set_join_mode` or by the fixed create route, so the affected rows are
identifiable: before this branch is merged and deployed, count them in the
deployed database and either confirm the count is zero or backfill them to
`join_mode = 'open'`. This is a data decision for the Director, not something
the code change can settle, and it is not done.

---

## IL-DE-005 - reacting was a write into a conversation without a check

**Severity** Medium. **Category** Security - broken authorization.
**Baseline** `43485f362bcc5750491536a2e9cc28737f449fb9`, still present at
`4f129feb59683d31765116222ecec422a9b525a5`. **State** REVIEW_ACCEPTED,
accepted by the independent review in round 9 after four rounds on this
defect. Found by Instinct in the sweep of the
socket send path.

**Evidence** `app/services/reaction_service.py:53-107` loaded the target
message by id and checked only that it existed and was still visible. The
comment stated the assumption out loud: "a person who can see a message can
react to it; if they could not see it, they could not have obtained its id."
That is a claim about ids, not a check. The caller then supplied the
`group_id` or `recipient_id` the reaction was filed under, so the reaction row
and the socket fan-out followed the caller's frame rather than the message's
own conversation.

**Impact** An outsider holding one message id writes a row into someone else's
conversation, and on the socket path (`websocket.py`, the `reaction` frame)
the handler publishes the result to every member of the group named in the
frame. The reaction content is ciphertext the server cannot read, so this is
not a read of message content; it is unauthorized write and frame injection
into a conversation the actor is not in.

**Root cause** Participation was assumed from possession of an identifier. The
same assumption produced IL-DE-001.

**Fix** `set_reaction` now derives the conversation from the target message and
checks participation: group messages require a `GroupMember` row for the
sender and that the frame's `group_id` matches the message's; direct messages
require the sender to be one of the two participants and the filed
`recipient_id` to be the other one. A mismatch answers exactly like a missing
message, so the endpoint stays an oracle for nothing.

**Regression test** `tests/test_reaction_authorization.py`, 10 tests against a
real PostgreSQL schema: outsider refused on a direct message, both
participants allowed, a participant cannot re-point the reaction at a third
person, non-member refused on a group message, member allowed, a member cannot
point a reaction at another group, the two mixed-scope cases below, and the
two note-to-yourself cases below that. Before
the first fix 4 of the first 6 fail with "DID NOT RAISE ReactionTargetMissing";
after it, 6 of 6 pass.

**Round 4 found the first fix incomplete.** Muse rejected on a mixed frame: a
reaction frame carries both `to` and `group`, and the socket handler publishes
on whichever one the frame names. The first version checked only the field that
matched the message, so a participant of a direct conversation could name their
own message, name the other participant as `to` and name a group they are not
in as `group`. The service accepted it, `save_message` stored the row under that
group, and `websocket.py` published it to every member of it. The mirror case -
a group member filing a reaction at an arbitrary person - was accepted too.
There is no CHECK constraint behind the model comment at
`app/models/message.py:91`, so nothing in the database stopped the row.

The frame must now agree with the message's own scope exactly: a group message
requires the matching `group` and a null `to`, and a direct message requires
the other participant as `to` and a null `group`. Two tests cover both
directions, one of them asserting that no row was written under the victim
group. Before the second fix both fail with the same "DID NOT RAISE"; after it,
8 of 8 pass.

**Round 5 found a crash the first two versions carried.** A direct message may
name the same user as sender and recipient; `save_message` accepts it and
nothing upstream refuses one. The participation set then held a single member,
so the set difference used to derive "the other person" came back empty and
`.pop()` raised KeyError - a 500 on the HTTP route, and on the socket path an
exception the handler does not catch, so the caller's connection dropped. The
other participant is now read from the message rather than derived by
subtraction. Two tests cover it: reacting to your own note succeeds, and it
cannot be filed at somebody else. Before the third fix both fail with
`KeyError: 'pop from an empty set'`; after it, 10 of 10 pass and the reaction
and reply suites together are 17 passed.

**Muse verdict, round 9** ACCEPT on the cumulative set, after rounds 4, 5, 6,
7 and 8 each returned REJECT with a finding that held: the mixed-scope frame,
the self-message crash, the unchecked fields, and the sender-key branch that did
not catch the new error. Every one of those is fixed above with a test that
failed first.

**Residual, not fixed here** the exactly-one-of-`recipient_id`/`group_id`
constraint the model comment promises does not exist in any migration, and rows
written before this fix may already violate it. Adding it needs a data pass
first, so it is recorded rather than applied.

---

## IL-DE-006 - a frame's client_ref reaches the database unchecked

**Severity** Medium. **Category** Robustness. **State** REVIEW_ACCEPTED,
accepted in review round 9 after three rounds on this defect. Found by Muse in
review round 6. **Baseline** `43485f362bcc5750491536a2e9cc28737f449fb9`.

**Evidence** `app/api/routes/websocket.py:436-437` passes `frame.get("client_ref")`
straight into `set_reaction`, and `save_message` stores it in
`Message.client_ref`, a `String(64)` column. A probe against PostgreSQL 16 with
asyncpg: a `client_ref` of 100 characters raises
`asyncpg.exceptions.StringDataRightTruncationError` ("value too long for type
character varying(64)"), wrapped by SQLAlchemy as `DBAPIError`. The socket
handler catches only `ReactionTargetMissing` and `BlockedDelivery`, so that
error reaches the connection and drops it.

Muse attributed this to `content_ciphertext`. That part is wrong and a probe
shows it: `content_ciphertext` is a `Text` column and stores a 500-character
reaction without complaint. The substance of the finding stands, on the
neighbouring column, and it is not specific to reactions: the message frames
pass `client_ref` the same way.

**Fix** The bound lives in `message_service.validate_client_ref`, next to
`validate_destruct_after_seconds` and for the same stated reason: the WebSocket
path receives raw JSON, so validation belongs where both transports and every
frame type meet rather than in one caller. It refuses anything that is not a
string, and anything longer than `MAX_CLIENT_REF_LENGTH = 64`, which is the
column's own bound. `save_message` calls it before the idempotency lookup, and
`save_group_message` calls it too, because the group path stores `client_ref`
itself rather than going through `save_message`. The three frame branches that
carry a `client_ref` - direct messages, reactions and group messages - catch
`InvalidClientRef` and reject the frame, which is the shape `destruct_after`
already had.

**Round 7 found the same mechanism on the neighbouring fields.** Muse named
`content`, `media_key` and `media_mime`: all three come off the same raw frame,
reach a Text, a `String(500)` and a `String(100)` column, and the HTTP route
validates them through its Pydantic schema while the socket path does not. A
probe against PostgreSQL 16 before the change: an integer `content` raises
`DataError`, a 600-character `media_key` raises
`StringDataRightTruncationError`, an integer `media_mime` raises `DataError` and
a 200-character one truncates. Muse was right again.

It also corrected the register on one point, and the correction stands. Round 6
said the finding was wrong about `content_ciphertext`; that is only true of the
length half, because the column is Text and stores 500 characters happily. The
type half was right - an integer content raises `DataError` - and it is closed
now.

**Fix, extended** `message_service.validate_frame_text` applies the same check
to all three fields, with the column bounds beside it
(`MAX_MEDIA_KEY_LENGTH = 500`, `MAX_MEDIA_MIME_LENGTH = 100`), and both services
call it. `InvalidClientRef` is now a subclass of `InvalidMessageField`, so a
frame branch catches one error, rejects the frame with the field named and
nothing about its contents.

**Round 8 found one branch that did not catch it.** The sender-key branch passes
`frame.get("content")` to `save_message` at `websocket.py:578-588` and caught
only `NotAMember`, so an SKDM frame with a non-string content raised the new
validation error uncaught and dropped the caller's socket - the defect the check
exists to prevent, one branch over. Muse also caught that the entry claimed
"the three frame branches" when the file has four that store a message.

Both are addressed. The sender-key branch catches `InvalidMessageField`
explicitly, and the dispatcher that every frame passes through now has the same
catch as a backstop, so a branch added later cannot reopen the hole by
forgetting it. Other exceptions still propagate: a real bug must not be
swallowed as a bad frame.

**Regression test** `tests/test_ws_frame_rejection.py`, 3 tests, drives the
dispatcher directly with a fake socket: a validation error becomes one error
frame carrying the field's message and the caller's `client_ref`, an unrelated
exception still propagates, and the client_ref error is a rejection too. Before
the change the dispatcher did not exist, so all three fail with AttributeError.

**Regression test** `tests/test_client_ref_bounds.py`, 11 tests: a long key
refused on a direct message, a non-string key refused there, a 64-character key
stored, a long key refused on a reaction, a long key refused on a group
message, the bound itself accepting `None` and refusing each bad type, plus the
round-7 four (non-string content, over-long media_key, non-string media_key,
over-long media_mime) and a case that stores 5000 characters of content with a
500-character media key and an ordinary mime type. Before the fix the
round-6 five and the round-7 four fail, the first on the bound itself and the
rest on the database errors the probe recorded. After it, 11 of 11 pass, and the
dispatcher, client_ref, reaction and reply suites together are 31 passed. The group
messaging and join-parity suites are 100 passed with 4 failures that are the
Python-3.10 `enum.StrEnum` import, present before this change.

---

## CI of record for the accepted states

The code these states describe is at `09998c06`; the documentation commits sit
on top of it and change nothing else. CI run `50558283149` on `7bcdee45`, the
commit that introduced this section, is green on all five jobs: Backend
(pytest), Frontend (analyze + test), Security (dependencies + secrets), Backend
(image builds) and Android (release APK).

The Android job is worth a note because it is the one that fails for reasons
that are not ours. Run `50557702312` failed inside the runner while preparing
NDK 28.2.13676358, "Error reading Zip content from a SeekableByteChannel", a
corrupted SDK download; the same code passed on the next run with nothing
changed. The last green Android run before that one is `50553644775`.

Several runs in between show Android cancelled rather than failed: each
documentation commit started a new run and the workflow's concurrency group
cancelled the one in flight. That is why the states above are tied to a code
commit and a named run rather than to whichever commit is currently the head.

---

## IL-DE-007 - a peer's one-time pre-keys can be drained for free

**Severity** Medium. **Category** Abuse resistance. **State** REVIEW_ACCEPTED (Muse round 14, CI 50642624484).
Found by Instinct in the sweep of `keys.py`. **Baseline**
`43485f362bcc5750491536a2e9cc28737f449fb9`.

**Evidence** `app/api/routes/keys.py:330-445`, `GET /keys/bundle/{user_id}`.
Each call claims exactly one of the target's one-time pre-keys: it deletes the
row and writes an identity-scoped tombstone in the same transaction, which is
correct for the concurrency it was built for. Nothing bounds how often a caller
may do it. The store is capped at `_MAX_PREKEYS_STORED = 500`
(`keys.py:34`), so 500 calls empty it, and the caller pays nothing for them.

**Impact** Once the pool is empty, every sender's first message to that person
falls back to X3DH without a one-time pre-key. That is the degraded case the
response model documents (`PreKeyBundleOut`, `keys.py:107-115`): the session is
still established and still authenticated, with weaker forward secrecy for the
very first message. No message content is exposed, and existing sessions are
untouched. The harm is that one authenticated user can quietly lower another
person's first-message protection, repeatedly, for every id they can enumerate.

**What was built** `app/services/prekey_limits.py` enforces all four of the
owner's numbers together - 3 per requester-target pair per hour, 10 per pair per
24 hours, 30 per target across all requesters per hour, 100 per target per 24
hours - as counters in the Redis every worker shares. A request reserves before
the claim runs, so a refusal costs the peer no key, and the answer is a 429 with
a `Retry-After` the client can act on. If the counters cannot be read, the claim
is refused with 503 instead of being served uncounted: a limiter that steps
aside when its store is down is decoration. A request that ends over a limit
gives back every counter it took, so a refusal leaves no trace and the counters
hold the number of live reservations rather than the number of attempts.

**Muse verdict, round 14** ACCEPT on the cumulative set, after round 13
rejected the counter handling below. The one thing it named as stale was this
register's own header, which still described IL-DE-007 as deliberately not
fixed; that is corrected here.

**Round 13 found a leak in the counter handling.** The counter was recorded as
taken after its expiry was set, so a failure setting the expiry left that
counter at 1 with no TTL: it would never expire, every later claim would
increment it without setting one, and that window's budget would be spent for
good. The counter is now recorded before the expiry is set, so the rollback
covers it, and an expiry is also set whenever a counter exists without one, so a
half-finished request cannot leave a window that never resets. Two tests cover
it: a store that fails on expiry leaves the counter at zero, and a counter with
no TTL gets one on the next claim. The first fails before the change with the
counter left at 1.

**Regression test** `tests/test_prekey_claim_limits.py`, 12 tests: each of the
four limits at its boundary, a refusal leaving the counters where the successes
left them, twelve concurrent requests for one pair yielding exactly three
successes, Redis failure refusing the claim, a counter never left without an
expiry, a counter with no TTL getting one, a legitimate first contact still
consuming exactly one key, the fourth claim in an hour answered 429 with a
`Retry-After` and consuming none, and Redis down answered 503 with none. With
the limiter removed from the route, the last two fail - the fourth claim
succeeds and Redis-down serves the claim - which is the behaviour they replace.
The key directory and bundle-integrity suites still pass; the two files that
drain a pool on purpose now stub the budget explicitly, because they test the
directory and not the budget.

**Why the route itself is not the defect** Any sender has to be able to fetch a
bundle; that is what a key directory is for. Signal-style servers accept the
same shape. What is missing is any cost to doing it in a loop: the only rate
limiting in the application is on OTP (`app/api/routes/auth.py:63`,
`_rate_limit_otp`), and the key directory has none.

**Fix shapes, not implemented.** A rate-limit number is a policy the repository
owner sets, so this is recorded and proposed rather than changed:

1. A per-caller budget on claims, held in the existing Redis, with a short
   window. Bounds one attacker's drain; needs a window length and a count.
2. A per-caller-per-target budget. The same mechanism with a narrower key, so a
   caller cannot spread the drain across many targets either. One moving part
   more than (1) and the same policy numbers.
3. Requiring evidence of intent before a claim - an established session with
   the target, or a signed request. Strongest, but it changes the protocol and
   every client's first-contact path, which this mission has no authority to do.

**The owner's numbers stand.** 3 claims per requester-target pair per hour, 10
per pair per 24 hours, 30 per target across all accounts per hour, and 100 per
target per 24 hours, all four enforced together, rejected before any key is
consumed, on atomic counters shared across workers, with a 429 and a
`Retry-After`. This note argued for 5 and 200 on the reasoning below; the owner
rejected raising them, and that recommendation is withdrawn. It is recorded as a
monitoring item to revisit against real usage data, not as a decision: the
figure that would settle it is distinct new conversations per day for the
busiest accounts.

**Design note** `docs/engineering/defect-eradication/IL-DE-007-design.md`
carries the investigations the owner asked for before any number is fixed in
code: how the client fetches bundles and how many devices a legitimate first
contact involves, publication and replenishment quantities, the claim's existing
atomicity, where the counter has to sit relative to the claim, retry behaviour,
Redis-down behaviour, multi-account abuse, and a test matrix. It argues two of
his four numbers from evidence: 5 per pair per hour rather than 3, because three
devices on first contact spend 3 before any retry, and 200 per target per 24
hours rather than 100, because the pool holds 500 and replenishes 100 at a time.
Neither is measured against production traffic, which this mission cannot read;
one figure from him - distinct new conversations per day for the busiest
accounts - settles it better than reasoning can.

**Recommendation** Shape 2, in Redis, with the numbers left to the owner. It
bounds the drain without touching the protocol or the claim transaction, and it
reuses infrastructure the application already depends on. Shape 1 alone leaves
the spread-across-targets case open; shape 3 is a protocol decision, not a
defect fix.

---
## IL-DE-002 - the same gap on the direct scope

**Severity** Medium. **Category** Security - information disclosure.
**State** REVIEW_ACCEPTED (Muse round 12, CI 50641018484). **Baseline**
`43485f362bcc5750491536a2e9cc28737f449fb9`.

**What was wrong** `require_direct` checked both parties' consent rows and
never checked that the caller had any relationship with `peer_id`. The refusal
then named the other person, so a caller who had never spoken to them learned
that the account existed, its owner's full name, and whether they had agreed to
AI processing. Same class as IL-DE-001, on the direct scope instead of the
group scope.

**The definition** The repository owner set it, and the code now implements it:

- Knowing a user id, or having someone's number saved, is never enough.
- A one-to-one conversation is enough, and it means a real direct message from
  each side to the other. One message from one side is not enough, and a reply
  is not required specifically: what is required is an independent message in
  each direction. Reactions, system messages, group messages and failed
  messages never count.
- An explicit mutually accepted connection would be enough if the product had
  one. It does not: `ContactRelation` is a one-way address-book link, not an
  accepted connection, and no mutual-consent model exists. Nothing was invented
  to stand in for one.
- A search, a pending chat or an unanswered contact request is not enough.
- A block in either direction ends the relationship.
- A user may always read and manage their own consent.
- With no relationship the response carries no name, no consent state and no
  confirmation that the account exists.
- Ordinary messaging is untouched: starting a new conversation is not gated by
  any of this.

**What changed** `ai_consent_service.has_direct_relationship` answers the
relationship question from the stored conversation, and `require_direct` asks it
before it reads a single consent row. The AI routes answer its absence the way
they answer an unknown group id - the same 404, no detail - and the consent read
returns the caller's own state with nothing about the other person. Group scope
behaviour is unchanged.

**Regression test** `tests/test_ai_consent_direct_relationship.py`, 19 tests
(the relationship, what is not one, and the exchange the owner requires):
no relationship reveals nothing (status and body both checked, including that
the peer's name is absent), no relationship cannot reach the AI provider, an
existing conversation is enough in either direction, consent withdrawn inside a
conversation is reported by name to the person in it, a block ends the
relationship and reveals nothing, a user can always set their own consent, and
starting a new conversation still works with no consent rows at all. Before the
change the relationship and disclosure tests fail; after it, 8 of 8 pass, and
the AI consent, AI routes, reply, reaction and client_ref suites together are 40
passed with 10 failures that are the Python-3.10 `enum.StrEnum` import, present
before this change.

**Round 10 found the predicate too loose.** It counted any row with no group
id, so a sender-key row between two members of the same group, a reaction left
behind by a message that was later deleted, a system row, or a destructed or
expired message as the only row each looked like a conversation. None of them
is one. The predicate now counts the content message types only - text, image,
video, audio, file, location - and only while the message is still visible,
using the same clause every read path uses. Five tests cover the five shapes,
all failing before the change: sender key, reaction, system, destructed,
expired. After it, 13 of 13 in that file pass, and the direct-relationship and
group-scope consent suites together are 19 passed. The wider AI consent, AI
routes, reply, reaction and client_ref run is 58 passed with 10 failures, all
of them the Python-3.10 `enum.StrEnum` import, present before this work.

**Round 11 reviewed the boundary rather than the diff, and rejected on two
points.** The first was that one unsolicited message from the caller was enough
to read the other person's name and consent state. The owner ruled on it: the
standard is an independent message in each direction, which is now what the code
implements, and the four shapes that do not count - one side only, a failed
message, a deleted message, an expired one - each have a test that failed
before the change. The second finding, in-flight rechecking, is unchanged and
recorded below.

The second is in-flight behaviour: the consent check runs once, before the
provider call, and nothing rechecks after it, so a block created while a request
is in flight does not stop that request returning. Nothing can un-send what has
already gone to the provider; what is open is whether the caller should be told
the result. Recorded, not changed.

**Not in this register** The exact request sequence that exposed the gap. The
repository is public, so the reproduction stays with the Director.

---

## IL-DE-008 - one attachment could cost an unbounded amount of server work

**Where.** `app/api/routes/media.py` (`_process_image`), `app/ocr.py`
(`extract_text` and the new `_pdf_page_texts`).

**What was wrong.** The upload path bounds bytes on disk - 50 MiB - and nothing
else. Two consumers then interpret those bytes: the image processor, inside the
request that stores the upload, and the OCR task. Both passed the bytes to a
decoder with no bound on what the decoder would produce. A compressed image is
not the size of the bitmap it declares: a few kilobytes of PNG can declare
60,000 x 60,000 pixels, and the old code called `img.load()` on it without
looking at the header first. On the OCR side the same thing happened, and PDF
extraction walked every page the file declared, so a small PDF could occupy a
worker for as long as it liked. Neither is a disclosure; both are a way to make
one upload cost the server far more than it should, in a worker that is serving
other people.

**The fix.** A decode budget, checked on the image header before any pixel is
decoded, in both consumers: 20,000,000 pixels. Extraction budgets on the three
document paths: a 50 MB cap on the archive's declared expansion, checked before
the parser is constructed; 50 PDF pages; 5,000 paragraphs; 5,000 spreadsheet
rows counting empty ones; and 200,000 characters of extracted text in total. The document budgets stop the
work rather than only discarding it, because the parsers stream.

Over budget, the image path stores the upload exactly as sent and the request
still succeeds; only the server-side thumbnail and the OCR text are skipped, and
the skip is logged. The document paths return the text they had when the budget
ran out, which is what keyword alerting reads. Nothing is removed from the
product: an ordinary photo still gets its recompressed copy and its thumbnail,
and ordinary documents are still extracted in full.

**Review rounds.** The reviewer rejected the first two versions and accepted
the third.

- Round 15: the fix bounded only the image and PDF paths, and the entry claimed
  a bound the code did not apply. A DOCX or XLSX is a compressed archive, so a
  small upload could still expand into an unbounded number of paragraphs or
  rows. Corrected by the three document budgets and their tests.
- Round 16: `_sheet_row_texts` counted only rows that produced text toward the
  row cap, so a sheet declaring millions of empty rows - a dimension entry and
  a few styled cells - was iterated to the end with neither budget decreasing;
  and a single paragraph longer than the character budget was appended whole,
  overshooting it. Corrected by counting every iterated row, and by refusing to
  append an item that would take the total past the character budget.
- Round 17: ACCEPT, with two limits recorded rather than closed. The container
  parsers still load the file before the caps apply (`docx.Document`,
  `openpyxl.load_workbook`, `PdfReader`), so a zip's expansion is bounded by the
  upload size and by parser behaviour rather than by these constants; and PDF
  and plain-text character volume is bounded by the page count and the upload
  cap respectively, not by `MAX_EXTRACTED_CHARS`. Neither is a hole in the
  budgets as defined, and neither is claimed to be closed.
- Round 18, the director's final concentrated review: REJECT on two counts, and
  both were real. The pixel budget of 100 million was sized against nothing: on
  the deployment's 512 MB single-worker free instance a within-budget image is a
  300-400 MB bitmap before any copy, so one upload could still take the worker
  out. And the container parsers expanded the archive before any cap was
  consulted, so a compressible document could do the same thing through the
  document path. Corrected in the smallest way that closes both: the pixel
  budget is 20,000,000 in both consumers, with the arithmetic written next to
  it, and `_archive_uncompressed_bytes` reads the zip central directory and
  refuses OCR before either parser is constructed when the archive declares
  more than 50 MB. Four tests pin it: a 24 MP header is refused, the central
  directory is read without decompressing, an over-budget archive is skipped,
  and an ordinary document is still extracted. Round 18 then ACCEPTED.

**Tests.** `tests/test_media_processing_limits.py`, seven tests. Five of them
fail on the unfixed tree - the oversized-image store path, the header-versus-
file-size distinction, the OCR image guard, the page cap, and the assertion that
the configured cap actually reaches the parser. The two that pass in both runs
are the feature-preservation ones, which is the point of them. Full before/after
output is in `VERIFICATION_RESULTS.md`.

**Commits.** `ad239798` (the media guard), `3edf0c84` (the OCR guard), `bce5bb11`
(the tests). `a2f10304` and `e28bd37e` are a mistake and its correction: the test
file was first created one directory too deep, and the next commit removed it
before the file was created at the right path. It is recorded here rather than
rewritten out of the history.

**What is not claimed.** The budgets are constants chosen to sit far above
anything a phone camera produces; they are not derived from a measured
workload, and they are per-attachment rather than per-account. An authenticated
account can still upload repeatedly. Per-account upload limiting is a separate
policy decision and was not made here.

## IL-DE-009 - upload resource abuse resistance

**State** PENDING CONFIRMATION / POLICY DESIGN. Opened at the director's
instruction on 2026-12-21. It is not fixed, not in the change set, and not part
of PR #5.

**What is observed.** Uploads are bounded per request and nothing bounds them
per account over time. A request may carry 50 MiB, and IL-DE-008 now bounds the
work the server does with those bytes - a 20 million pixel decode budget, 50 PDF
pages, 5,000 paragraphs, 5,000 rows, 200,000 characters, and a 50 MB declared
expansion cap on archives. None of that limits how many such requests one
authenticated account may make. The upload routes in `app/api/routes/media.py`
have no limiter of their own, and the application's general rate limiting does
not account for the cost of a chunked upload.

**Why it is not fixed yet, and why a number is not the answer.** The absence of
a rate limit is not evidence that the right fix is an arbitrary one. The shape
of the protection depends on things nobody has measured here: how much a real
user uploads and how often, how many uploads overlap in practice, what OCR
actually costs per document in this deployment, how much of the 512 MB single
worker an upload occupies while a chunk is being assembled, how partial and
resumed uploads behave under a limit, and what a legitimate burst looks like.
Choosing a number before measuring those would be a policy decision made on
intuition.

**What a design has to satisfy.**
- Distributed and atomic: counters in the shared store, not in process memory,
  because the deployment is one worker today and will not be one forever.
- Compatible with the current deployment: Render Free, 512 MB, one worker,
  `WEB_CONCURRENCY=1`, an existing Redis the application already depends on.
- No new user-facing option, and no removal or weakening of any existing upload
  function, including chunked and resumable uploads.
- A refusal that is honest: 429 with `Retry-After`, and no partial state left
  behind in staging storage.
- Decided by the owner. The numbers are his, as the pre-key limits were.

**What would move it to CONFIRMED.** A measurement of upload volume and cost in
this deployment, plus the owner's decision on the limits those measurements
justify. Until both exist, this stays a recorded risk rather than a defect with
a fix.

**Scope note.** This entry does not expand PR #5 and adds no code. If a critical
security blocker is later proven here, it becomes its own change set with its
own tests and review, not a rider on the accepted candidate.

## Resolved findings, re-checked at the baseline

### SEC-01 - push notification carried message-derived content
**State** RESOLVED at `43485f3`. `app/services/push_service.py:115`
(`send_message_push`) takes no preview argument at all; the notification is
built at line 146 as `messaging.Notification(title=sender_name)` with no body,
and the docstring records why. The broadcast path still carries an
administrator's own text, which is authored by the sender of the broadcast,
not derived from a user's message. No further action.

### SEC-02 - conversation preview was a slice of ciphertext
**State** RESOLVED at `43485f3`. `app/api/routes/chats.py:109-128` sets
`preview = None` and only substitutes a type label (`[image]`, `[voice]`) for
non-text messages, which is a fact about the message kind rather than its
content. The client renders the preview from its own decrypted history.

### SEC-03 / RISK-01 - no independent cryptographic review
**State** RESIDUAL_RISK, not a code defect. The X3DH and Double Ratchet
primitives come from `libsignal_protocol_dart 0.8.2` (a pure-Dart
reimplementation with no published audit), and roughly 500 lines of
application-level composition sit on top of it in
`frontend/lib/core/crypto/`. `docs/CRYPTO_REVIEW_SCOPE.md` defines the review
that would close this. It cannot be closed by a code change in this mission,
and a model-based review is not a substitute for an independent one.

### CI-03 - autoDeploy to the only environment
**State** BLOCKED. `render.yaml:41` pins the service to
`staging/infra-recovery-03` and `render.yaml:44` sets `autoDeploy: true`, so a
merge or push on that branch is a production deploy with no staging step.
Changing it is a Render and branch-policy decision that this mission is not
authorized to make. Recorded for the Director.

### REL-04, PERF-01, TD-02
Carried forward from v5 unchanged. None of them is a source defect that can be
corrected in a bounded commit: ordering needs a specification before a test,
profiling needs a device, and ADRs are documentation the Director may or may
not want.

---

## How this register grows

Each pass adds entries only with the evidence that justifies their state.
`SUSPECTED` moves to `CONFIRMED` on a reproduction, and to `FIXED_TESTED` on a
regression test that fails before the change and passes after it.
`REVIEW_ACCEPTED` requires Muse's independent review of the diff, not this
register's summary. Findings that are refused as incorrect are recorded as
`FALSE_POSITIVE` with the reason, so they are not re-litigated.

**Muse verdict, round 9** ACCEPT on the cumulative set. Rounds 6, 7 and 8 each
found the same mechanism one field or one branch further out, and each was
right; the entry above records all three, including the correction Muse made to
this register about `content_ciphertext`.
