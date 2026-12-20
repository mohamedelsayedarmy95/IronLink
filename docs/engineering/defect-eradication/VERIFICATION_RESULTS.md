# Verification results

Mission IL-SOVEREIGN-DEFECT-ERADICATION-01. Every result below is from a run
that happened, not from reading code. Where something could not be run, it says
so instead of being claimed.

Baseline `43485f362bcc5750491536a2e9cc28737f449fb9`. Repair branch
`fix/ironlink-instinct-muse-hardening-20261220`, draft PR #5 against
`staging/infra-recovery-03`.

## Environments

| Environment | What it is | What it is good for |
| --- | --- | --- |
| CI, GitHub Actions | Python 3.12, `postgres:16` service container, Node for the Flutter web checks, Android SDK for the release APK | the result of record for every candidate |
| Local sandbox | Python 3.10.12, pytest 8.3.4, Pillow 11.0.0, PyPDF2 3.0.1, embedded Postgres | fast iteration before a push; **not** the record, because 3.10 cannot import `enum.StrEnum` or `asyncio.timeout` |

The local environment's Python 3.10 produces failures that are environmental
and predate this mission: every test that imports a model using `enum.StrEnum`
fails at import, and the suite reports the same class of failure at the
baseline. Those failures are labelled as environmental wherever they appear
below and are never counted as evidence of a fix.

## CI of record

| Fix | Candidate SHA | Run | Result |
| --- | --- | --- | --- |
| IL-DE-001 | `7bcdee45`-series | 50547698469 | green |
| IL-DE-003 | | 50552450497 | green |
| IL-DE-004 | | 50552450497 | green |
| IL-DE-005, IL-DE-006 | `7bcdee45` | 50558283149 | green, all five jobs including Android |
| IL-DE-002 | | 50641018484 | green |
| IL-DE-007 | `5d65ece8` | 50642624484 | green: Security 0.8m, image builds 1.1m, pytest 2.4m, frontend 1.6m, Android 7.3m |
| IL-DE-008, first version | `bce5bb11` | 50683378283 | green, all five jobs |
| IL-DE-008, final version | `f6668f82` | 50685321435 | green, all five jobs |

## How each fix was verified before its CI run

The pattern is the same for every defect, and it is the pattern the director
required: a test that fails on the unfixed tree, then the fix, then the same
test passing.

### IL-DE-008, the media decode budgets

```
# on the unfixed tree (fix stashed, tests present)
$ python -m pytest -q tests/test_media_processing_limits.py
8 failed, 4 passed
  test_oversized_image_is_stored_untouched_and_gets_no_thumbnail
  test_pixel_budget_is_read_from_the_header_not_the_file_size
  test_ocr_skips_an_oversized_image
  test_pdf_extraction_stops_at_the_page_cap
  test_extract_text_uses_the_page_cap

# after the fix
$ python -m pytest -q tests/test_media_processing_limits.py
12 passed
```

The four tests that pass in both runs are the feature-preservation ones: an
ordinary image still gets a thumbnail, an ordinary image still reaches the
extractor, and the header-versus-file-size distinction holds. That is the
evidence that the fix removed work rather than the feature.

The reviewer rejected the first two versions of this fix and both rejections are
recorded in the register with their corrections: round 15 found the document
paths unbounded, round 16 found that empty spreadsheet rows were not counted
against the row cap. Round 17 accepted the result and named two limits it does
not close, which the register also records.

Related suites, unchanged and still green in the same local environment:

```
$ python -m pytest -q tests/test_encrypted_media.py tests/test_channel_media_migration.py \
      tests/test_media_processing_limits.py
16 passed, 1 skipped
```

### IL-DE-007, the pre-key limits

`tests/test_prekey_claim_limits.py`, 12 tests: each of the four limits, the
boundary at the limit, concurrent claims against one shared counter, a store
failure that must not consume a key, the rollback of an increment taken by a
request that is then rejected, and the expiry path. Removing the limiter from
the route makes the 429 and 503 cases fail; restoring the old counter ordering
makes the expiry case fail. The route-level change is also covered by
`tests/test_key_bundle_integrity.py`, whose `_no_claim_budget` fixture keeps the
older tests about bundle contents honest.

### IL-DE-001, IL-DE-002, IL-DE-003, IL-DE-004, IL-DE-005, IL-DE-006

Each entry in `DEFECT_REGISTER.md` records the failing case, the fix and the
review rounds that rejected earlier attempts. The review record itself is in
`INDEPENDENT_REVIEW.md` and in the Muse thread; the review rounds are not
summarised away.

## Local suite, whole repository

On this sandbox's Python 3.10 the suite reports `699 passed, 65 failed, 90
skipped` on the tree before IL-DE-008. Every one of the 65 failures is
`AttributeError: module 'enum' has no attribute 'StrEnum'` or a missing
`asyncio.timeout` — environmental, present before this mission's work, and not
present on CI's Python 3.12. The number is recorded for honesty, not as a
result.

## What was not run

- **Nothing against the deployed service.** No request was sent to the running
  staging or production backend, and no defect was reproduced there. All
  verification is source-level plus the automated suite.
- **No load or concurrency test at production scale.** The concurrency test for
  IL-DE-007 exercises two claimants against one counter, not a fleet.
- **No database mutation of any kind.** The one database count in this mission
  was run by the repository owner, in a `READ ONLY` transaction, and is recorded
  as STAGING_DATABASE_COUNT_ZERO in the register.
- **No deployment.** Render was not touched and no environment variable was
  read or changed.
