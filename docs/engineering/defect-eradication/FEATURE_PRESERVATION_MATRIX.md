# Feature preservation matrix

Mission IL-SOVEREIGN-DEFECT-ERADICATION-01. The director's contract is zero
feature loss and zero feature expansion: every fix below had to leave the
approved behaviour of the feature it touched intact, and none may add a new
option, screen or capability.

Baseline `43485f362bcc5750491536a2e9cc28737f449fb9`. Repair branch
`fix/ironlink-instinct-muse-hardening-20261220`.

Every row names the test that would fail if the behaviour it protects were
removed. Where a row says "unchanged", the test that covered it before this
mission still covers it and was not edited.

| Fix | Approved behaviour that had to survive | How it is pinned | Verdict |
| --- | --- | --- | --- |
| IL-DE-001 | A member reads their group's AI consent state; a user reads and changes their own consent at any time; a non-member is refused | `tests/test_ai_consent.py`, `tests/test_ai_consent_scope.py` (existing, unedited) plus the membership cases added with the fix | preserved |
| IL-DE-002 | Two people who have actually exchanged messages see each other's consent state and can summarise; a first message can still be sent; a user manages their own consent without exposing the other party | `tests/test_ai_consent_direct_relationship.py` (new) and `tests/test_ai_consent.py` (existing) | preserved |
| IL-DE-003 | Open groups still accept a join immediately; approval-required groups still create a pending request the admin decides; invite-only groups require an invite | `tests/test_group_join_parity.py`, `tests/test_controlled_group_entry.py` | preserved |
| IL-DE-004 | Creating a group with `join_approval_required=false` still produces an open group that anyone can join | `tests/test_group_join_parity.py` | preserved |
| IL-DE-005 | Members can react, change their reaction, and clear it; a reaction still replaces rather than accumulates | `tests/test_reaction_authorization.py` (new cases) and the existing reaction tests | preserved |
| IL-DE-006 | A well-formed frame with every optional field still delivers; a malformed frame is answered with an error instead of closing the connection | `tests/test_websocket_sessions.py`, `tests/test_ws_manager.py` | preserved, and improved: the frame is rejected rather than the socket dropped |
| IL-DE-007 | Fetching a key bundle still returns a bundle with a one-time pre-key when the pool has one, and the client's batch size and low-water mark are untouched | `tests/test_key_bundle_integrity.py`, `tests/test_prekey_claim_limits.py` | preserved |
| IL-DE-008 | An upload is still stored and still succeeds; an ordinary photo still gets a recompressed copy (when it pays off, as before) and a thumbnail; an ordinary image, PDF, DOCX or XLSX is still extracted in full | `tests/test_media_processing_limits.py` (`test_image_inside_the_budget_still_gets_its_thumbnail`, `test_ocr_still_reads_an_image_inside_the_budget`), `tests/test_encrypted_media.py` | preserved |

## What was deliberately not changed

- No endpoint was removed, renamed or versioned.
- No setting was added to the interface. The two decode budgets and the four
  pre-key limits are constants, not user-facing options.
- No default was flipped to make a test pass. Where behaviour changed, it
  changed for a caller who was not authorized to do the thing it now refuses.
- The client-side contract did not change: no response shape gained or lost a
  field. The only new wire behaviour is a 429 with `Retry-After` and a 503 when
  the limiter's store is unreachable, both on a route that previously never
  refused.
- Encrypted media is untouched by IL-DE-008: the ciphertext path still skips
  recompression, thumbnailing and OCR entirely, because the server cannot read
  it.

## Known gap in this matrix

This is a source-level argument backed by tests, not a screen-by-screen
inventory of the Flutter client. The mission's scope for the client was to
avoid breaking it, and no client code was modified. A full client behaviour
inventory remains outside this change set and is not claimed here.
