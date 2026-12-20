# Security findings

Mission IL-SOVEREIGN-DEFECT-ERADICATION-01. Baseline
`43485f362bcc5750491536a2e9cc28737f449fb9` (`staging/infra-recovery-03`), repair
branch `fix/ironlink-instinct-muse-hardening-20261220`, draft PR #5.

This file states, for each confirmed security defect, the boundary that was
wrong, what the fix does, and what risk remains. It does not contain
reproduction steps: the register and the pull request are public to anyone who
can see this repository, and a working recipe for exploiting a defect that is
still live on the deployed service is not something to publish next to it.

## What is live on the deployed service

The deployed staging service runs the baseline. None of these fixes are merged
and none are deployed, so every defect below is still present there.

| Defect | Live? | What an attacker needs | Effect on the deployed service |
| --- | --- | --- | --- |
| IL-DE-001 | yes | a signed-in account, a group id | reads a group's member names and consent state without being a member |
| IL-DE-002 | yes | a signed-in account, an account id | reads any account's owner name and AI consent state with no conversation between them |
| IL-DE-003 | yes where a legacy row exists | a signed-in account, a group id | joins an invite-only group and is minted a sender key, then reads new traffic |
| IL-DE-005 | yes | a signed-in account, a message id | writes a reaction into a conversation it is not part of; on the socket path it is pushed to group members |
| IL-DE-007 | yes | a signed-in account, a user id | empties a peer's one-time pre-key pool, degrading forward secrecy for later sessions |
| IL-DE-008 | yes | a signed-in account, the ability to upload | makes the server decode an attacker-chosen bitmap or walk an attacker-chosen PDF inside a worker |
| IL-DE-004 | n/a | none | a data condition, not a callable path: legacy rows that make IL-DE-003 reachable. Counted 0 on staging, unverified in production |

IL-DE-006 is a robustness defect rather than a disclosure: a caller can drop
its own socket with a malformed frame, and nothing else.

## IL-DE-001 and IL-DE-002 - identity and consent disclosed to anyone

**Boundary.** `GET /ai/consent` answers "may this conversation be summarized,
and who has not agreed yet". The answer is derived from the other people in the
conversation. At the baseline the route accepted any `peer_id` or `group_id`
and performed no membership and no relationship check, so the caller chose the
conversation to ask about.

**What leaked.** The `waiting_on` list carries display names. For a group the
caller is not in, that is the member roster. For a peer the caller has never
spoken to, it is that person's name plus whether they have consented to AI
processing.

**Fix.** `require_group` now refuses a caller who is not a member of the group.
`require_direct` refuses unless a real direct relationship exists, defined by
the owner's ruling as an independent message in each direction between the two
accounts: a reply alone is not enough, and reactions, system messages, group
messages and failed messages never count. A user can still always read and
change their own consent without exposing the other party, and starting a new
conversation is unaffected.

**Remaining risk.** The relationship test reads message history, so an account
that has genuinely exchanged messages with the target still sees the target's
consent state. That is the intended product behaviour, not a gap.

## IL-DE-003 - an invite-only group was joinable

**Boundary.** `POST /groups/{id}/join` decided admission from
`group.join_approval_required` alone and never read `join_mode`, the ban list or
the verification form. Groups created through the legacy route carry
`join_approval_required = false` while `join_mode` says invite-only.

**Effect.** The caller becomes a member immediately, and the handler bumps the
sender-key epoch, so the newcomer is minted a key and can read what follows.

**Fix.** The route now reads the same admission policy as the current route.

**Remaining risk.** Where such rows exist, the defect was reachable until this
fix is deployed. Counted on staging: 0. Production: unverified, and it stays
recorded as an open pre-merge condition rather than a closed one.

## IL-DE-005 - reactions wrote into conversations the caller was not in

**Boundary.** `reaction_service.set_reaction` looked the target message up by
id and checked only that it existed and was not retracted. The code's own
comment assumed that someone who could not see a message could not hold its id.
Ids leak to former members and through any surface that shows a message id.

**Fix.** The reaction path now requires that the reactor belongs to the target
message's conversation, on both the REST and the socket path.

**Remaining risk.** None identified for this path; the message id is no longer
sufficient authority.

## IL-DE-007 - a peer's one-time pre-keys could be drained for free

**Boundary.** `GET /keys/bundle/{user_id}` had no limiter. Every call consumes a
one-time pre-key from the target's pool, which is the scarce resource X3DH
depends on for forward secrecy.

**Fix.** Four counters, enforced together, all before any key is consumed:
3 per requester-target pair per hour, 10 per pair per 24 hours, 30 per target
across all accounts per hour, 100 per target per 24 hours. Counters are atomic
and shared across workers; a rejected request rolls back anything it had
already incremented; a store that cannot be reached fails closed rather than
falling back to no protection. Over a limit is 429 with `Retry-After`, an
unreachable store is 503.

**Remaining risk.** The numbers are the owner's policy, not a measurement. They
are recorded as a monitoring item to revisit against real usage, not as a
recommendation to change them.

## IL-DE-008 - one attachment could cost an unbounded amount of work

**Boundary.** The upload path bounds bytes on disk (50 MiB) and nothing else.
Two consumers then interpret those bytes: `_process_image` in the request that
stores the upload, and `extract_text` in the background OCR task. Both handed
the bytes to a decoder with no bound on what the decoder would produce, and a
compressed image is not the size of the bitmap it declares.

**Effect.** A small upload can ask the server to allocate a bitmap far larger
than the file, in the request path; a PDF can declare more pages than a worker
can walk. Either one occupies or kills a worker that is serving other people.

**Fix.** A decode budget checked on the image header before any pixel is
decoded, in both consumers, and a page cap on PDF extraction. Over budget the
upload is still stored exactly as sent and the response still succeeds; only the
server-side thumbnail and the OCR text are skipped. No feature is removed: an
ordinary photo still gets its recompressed copy and thumbnail, and ordinary
documents are still extracted.

**Remaining risk.** The budgets are constants chosen to sit far above anything a
phone camera produces (100 million pixels, 50 PDF pages). They are not derived
from a measured workload, and they are per-attachment, not per-account: an
authenticated account can still upload repeatedly. Per-account upload rate
limiting is a separate policy decision and is not part of this fix.

## What this file does not claim

No claim is made that the application is free of security defects. The list
above is what was found by reading the source at the baseline and confirmed by
a test that failed before its fix. Areas examined without a confirmed defect
are recorded in the register's residual sweep.
