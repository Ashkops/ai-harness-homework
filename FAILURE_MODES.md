# Failure modes

## 1. The app breaks although all tests pass (unsafe)

A new version behaves differently and no test notices, so the harness accepts it. The app may then
fail at startup, fail later, or quietly give wrong results. Quiet is the worst case, because nothing
crashes.

**How we'd notice:** health checks and error alerts after every deploy. Every accepted fix is its own
commit, so we can see which one caused it. We'd also count how often we have to roll back.

**What we'd do:** put the old version back and reopen the finding. Then add the missing test before
trying the update again.

## 2. A hacked release runs before we decide (unsafe)

The harness has to build and start a new version to test it. If that version is hacked, its code has
already run, even if the harness rejects it later. It could steal secrets from that machine.

**How we'd notice:** the machine only needs a few known addresses, so a connection to any other
address would raise an alert. We'd also check every version we tried against new advisories each day.

**What we'd do:** take the machine off the network, replace every secret it could read, and block
that version everywhere.

## 3. A check can't run (safe)

For example, the advisory site is down, so the harness can't confirm that a version fixes the
vulnerability. The fix goes to review and nothing is accepted. This does no harm by itself, but the
old version stays in use until a human looks.

**How we'd notice:** the report says what couldn't be checked. We'd also get an alert when a critical
finding stays open too long.

**What we'd do:** run the check again once it works. If it's urgent, a person decides without
waiting.
