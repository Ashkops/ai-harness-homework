import pytest

from harness.models import Check
from harness.policy import REQUIRED, decide

PASSED = [Check(name, "pass", "fine") for name in REQUIRED]


def replace(name: str, outcome: str) -> list[Check]:
    return [Check(name, outcome, "the reason") if c.name == name else c for c in PASSED]


def test_accepts_when_every_check_passes():
    assert decide(PASSED)[0] == "accept"


@pytest.mark.parametrize("name", REQUIRED)
def test_one_doubt_is_enough_for_review(name):
    assert decide(replace(name, "review")) == ("review", ["the reason"])
    assert decide(replace(name, "something new")) == ("review", ["the reason"])


@pytest.mark.parametrize("name", REQUIRED)
def test_a_check_that_did_not_run_leads_to_review(name):
    assert decide([c for c in PASSED if c.name != name]) == ("review", [f"checks that didn't run: {name}"])


def test_reject_wins_over_review():
    checks = [Check("starts", "review", "unsure"), Check("build and tests", "reject", "broken")]
    assert decide(checks) == ("reject", ["broken"])


def test_no_checks_at_all_is_not_an_accept():
    assert decide([])[0] == "review"
