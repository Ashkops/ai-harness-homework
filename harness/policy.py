"""Turns check results into a decision, following the table in DESIGN.md.

This is the only place that decides. It never sees the proposal, so nothing the
LLM writes can argue for a better result.
"""

from .models import Check

# Every one of these has to run and pass before a proposal can be accepted.
REQUIRED = (
    "version exists",
    "allowed files",
    "only version numbers change",
    "release age",
    "library list",
    "fixes the vulnerability",
    "build and tests",
    "switched-off tests",
    "starts",
    "tests cover the code",
)


def decide(checks: list[Check]) -> tuple[str, list[str]]:
    """Returns the decision and the reasons for it."""
    rejected = [c.detail for c in checks if c.outcome == "reject"]
    if rejected:
        return "reject", rejected

    done = {c.name for c in checks}
    doubts = [c.detail for c in checks if c.outcome != "pass"]
    if missing := [name for name in REQUIRED if name not in done]:
        doubts.append(f"checks that didn't run: {', '.join(missing)}")
    if doubts:
        return "review", list(dict.fromkeys(doubts))  # without repeats

    return "accept", ["all checks passed"]
