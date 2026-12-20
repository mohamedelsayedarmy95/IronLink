# IL-DE-007 - bounding one-time pre-key claims

Design note. Nothing here is implemented yet: the four numbers are the
repository owner's candidate values, and this note is the engineering work that
has to come before any of them is fixed in code.

## What is being bounded

A sender fetches a peer's key bundle once, when it opens a session with that
peer. The fetch consumes one of the peer's one-time pre-keys: the row is
deleted and an identity-scoped tombstone records it, so the same key can never
be served twice. The route has no cost of its own, so a caller can repeat it
until the peer's pool is empty. When the pool is empty the peer can still be
reached - X3DH runs without a one-time pre-key - with weaker forward secrecy for
that first message. The fix is a budget on claims, and a budget is a policy.

## What the client actually does

Read from `frontend/lib/core/crypto/`.

- One fetch per session open (`signal.dart`, `openSession`). Nothing fetches a
  bundle per message: once a session exists, it is reused.
- A device publishes 100 one-time pre-keys at install (`_preKeyBatch = 100`),
  and replenishes when the server reports fewer than 20 remaining
  (`preKeyLowWaterMark = 20`), uploading `100 - remaining` new keys.
- The signed pre-key rotates every 2 days and deliberately publishes no
  one-time pre-keys, so rotation does not touch the pool.
- `fetchBundle` treats 404 as "this peer has no keys" and returns null; any
  other status is rethrown. A 429 therefore surfaces to the caller as an error
  rather than being mistaken for "no keys", which matters for the UI: the
  client can tell "cannot be reached" from "try again shortly" only if the
  server keeps those two apart.

Consequence for the numbers: a legitimate sender needs **one** claim per peer
per session, and each of the sender's devices needs its own session. A user
with three devices writing to a new person for the first time produces three
claims in a short window, not one.

## Is the claim already atomic?

Yes, per target. `fetch_key_bundle` takes `pg_advisory_xact_lock` on the target
user, deletes one row with `RETURNING` (the delete is the claim), writes the
tombstone with `ON CONFLICT DO NOTHING`, and commits. Two concurrent requests
cannot receive the same key; a tombstone that already exists means the row was
a resurrection and is not served. This part needs no change.

## What the limiter has to be built on

- Redis is already shared across workers: `app/core/redis.py` builds three
  pools from one managed URL, and the OTP limiter already keeps its counters
  there (`auth.py`, `_rate_limit_otp`). A counter in Redis is therefore
  cluster-wide, not per-process.
- The OTP limiter increments then sets an expiry as two commands, which is
  enough for a cooldown but not exact. A claim budget that must not leak a key
  on rejection needs the check and the increment to be one atomic step; a small
  Lua script, or `INCR` followed by `EXPIRE` only when the value is 1, with the
  decision taken from the returned value.
- Redis failure must fail closed. The existing pattern in the socket path is
  fail-closed for authorization; the key route should answer 503 rather than
  serve a claim it cannot count, because a silent bypass turns the limit into
  decoration.

## Where the counter has to sit relative to the claim

Two orderings, and they fail in opposite directions:

1. Count first, then claim. A rejection costs nothing and no key is consumed,
   which is what the requirement asks for. If the claim then finds the pool
   empty, the caller has spent budget without receiving a key.
2. Claim first, then count. The count matches keys actually consumed, but two
   concurrent requests can both pass the check before either counts, so the
   limit can be exceeded by the width of the race.

Because the claim already serializes per target under the advisory lock, the
exact version is: take the target lock, do the Redis check-and-increment inside
it, then claim. That makes the count and the claim agree, and the race in (2)
disappears. It costs one Redis round trip inside a short transaction.

## Retries

A client that loses the response has already consumed a key; the tombstone
means it can never be served that key again, so a retry consumes another. The
cheap answer is a short-lived cache of the last bundle served for a
(requester, target) pair - the same key material returned again without a second
claim - which makes a retry free inside that window and leaves the tombstone as
the thing that prevents a second sender from receiving the same key. The window
must be short enough that it cannot be used to keep a key alive; one minute is
the same order as the client's own request timeout.

## The four numbers against that

- **3 claims per (requester, target) per hour.** A legitimate sender with three
  devices produces three claims on first contact, which consumes the whole
  budget before any retry. With the retry cache the repeat is free, but a
  fourth device, a reinstall, or a session reset inside the hour would be
  refused. Suggested: **5 per hour**, which covers phone, tablet, web and one
  retry, and still bounds a loop to five keys an hour.
- **10 per (requester, target) per 24 hours.** Comfortable for legitimate use
  and not the binding constraint; leave at 10.
- **30 claims per target per hour.** This is what bounds a distributed drain.
  Thirty distinct new conversations in an hour is a busy account but not an
  impossible one for a support or community address.
- **100 claims per target per 24 hours.** This is the number most likely to
  break a real user. The pool holds 500 and replenishes 100 at a time when it
  drops below 20, so 100 new conversations a day is survivable for the pool but
  it caps how many new people can reach a popular account in a day. Suggested:
  **200 per 24 hours**, which is still four times below the pool size and keeps
  the drain bounded, with the hourly cap doing the burst protection.

Both suggestions are reasoned from the client's own behaviour and the pool
size. They are not measured against production traffic, and there is no
production data available to me to measure with: the deployed database has not
been proven to be the one I can see, and reading usage would need the read
access this mission does not have. If the owner can supply the number of
distinct new conversations per day for the busiest accounts, that single figure
settles the target-wide numbers better than this note can.

## Residual risk, to be recorded rather than solved

Per-pair limits multiply with accounts: an attacker with many accounts gets one
budget each. Only the target-wide limits bound that, which is why they are the
ones worth getting right. A target-wide limit also gives an attacker a lever:
spending a target's budget denies new senders their one-time key. The fallback
means the target is still reachable, so the outcome is degraded forward
secrecy, not a denial of service - and the client's replenishment restores the
pool as soon as the window passes.

## Test matrix this design implies

- Each of the four limits at its boundary: at the limit, one under, one over.
- Concurrent requests at the threshold: no more than the limit succeed, and the
  number of keys consumed equals the number of successes.
- A rejected request consumes no key (count the peer's rows before and after).
- Redis unavailable: 503, no key consumed, and the route recovers when Redis
  returns.
- Database rollback after a claim: the counter and the pool agree afterwards.
- Exhausted pool with budget remaining: a bundle without a one-time key, not an
  error.
- Replenishment restores the ability to claim once the window passes.
- Retry inside the cache window returns the same key without a second claim.
- A legitimate first contact succeeds at the limits, including three devices.
