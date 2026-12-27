"""The checks, with a service whose build steps are faked."""

from datetime import datetime, timedelta, timezone

import pytest

from harness import advisories, checks
from harness.advisories import Advisory
from harness.junit import SKIPPED
from harness.models import Edit, Finding, Proposal
from harness.policy import REQUIRED, decide
from harness.pypi import PipProject
from harness.shell import Broken, CouldNotRun

FINDING = Finding("F-1", "CVE-1", "high", "worker", "lib", "1.0")
UPDATE = Proposal("lib", "1.1", "has the fix")


class Service(PipProject):
    """Reads the library list from the lock file and installs nothing."""

    age = timedelta(days=100)
    tests = {"test_ci": None, "test_switched_off": None}
    using = untested_code = ()

    def released(self, library, version):
        return None if version == "404" else datetime.now(timezone.utc) - self.age

    def libraries(self):
        return dict(line.split("==") for line in self.manifest.read_text().split())

    def ci_tests(self):
        return {"test_ci": None}

    def every_test(self):
        return self.tests

    def files_using(self, libraries):
        return list(self.using)

    def untested(self, files):
        return list(self.untested_code)


@pytest.fixture
def service(tmp_path, monkeypatch):
    root = tmp_path / "worker"
    files = {
        "requirements.lock": "lib==1.0\nother==3.0\n",
        "worker/app.py": "a = 1\nb = 1\n",
        "worker/conftest.py": "a = 1\n",
        "tests/test_app.py": "a = 1\n",
        ".github/release.py": "a = 1\n",
        "../ci.py": "a = 1\n",
    }
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    (root / "worker/link.py").symlink_to(root / "tests/test_app.py")
    monkeypatch.setattr(advisories, "find", lambda ecosystem, package, version, cve: known if version == "1.0" else None)
    known = Advisory("GHSA-1", "", ("1.1",))
    return Service(root / "requirements.lock")


def examine(service, proposal=UPDATE, **before):
    """Returns the decision, the reasons and the trial."""
    known = checks.baseline(service) | {"advisory": Advisory("GHSA-1", "", ("1.1",))} | before
    trial = checks.Trial(proposal, FINDING, known, service)
    trial.results = trial.run()
    decision, reasons = decide(trial.results)
    return decision, " | ".join(reasons), trial


def test_accepts_a_tested_minor_update(service):
    decision, _, trial = examine(service)
    assert decision == "accept"
    assert tuple(c.name for c in trial.results) == REQUIRED
    assert service.manifest.read_text() == "lib==1.1\nother==3.0\n"


@pytest.mark.parametrize(
    "path",
    ["tests/test_app.py", "worker/conftest.py", "worker/link.py", ".github/release.py", "requirements.lock",
     "../ci.py", "/etc/hostname", "worker/missing.py", "worker"],
)
def test_rejects_changes_outside_the_source_code(service, path):
    before = {f: f.read_bytes() for f in service.root.parent.rglob("*") if f.is_file()}
    decision, reasons, _ = examine(service, Proposal("lib", "1.1", "", (Edit(path, "a = 1", "a = 2"),)))
    assert (decision, reasons) == ("reject", f"may not change {path}, only {service.editable}")
    assert before == {f: f.read_bytes() for f in service.root.parent.rglob("*") if f.is_file()}


def test_code_from_the_llm_needs_a_person(service):
    decision, reasons, _ = examine(service, Proposal("lib", "1.1", "", (Edit("worker/app.py", "a = 1", "a = 2"),)))
    assert (decision, reasons) == ("review", "contains code written by the LLM")
    assert (service.root / "worker/app.py").read_text() == "a = 2\nb = 1\n"


@pytest.mark.parametrize("find", ["= 1", "not there", ""])
def test_rejects_an_unclear_code_change(service, find):
    assert examine(service, Proposal("lib", "1.1", "", (Edit("worker/app.py", find, "x"),)))[0] == "reject"


@pytest.mark.parametrize(
    ("library", "version", "reason"),
    [
        ("lib", "404", "lib 404 doesn't exist"),
        ("invented", "1.0", "the service doesn't use invented"),
        ("lib", "1.0", "lib 1.0 still has CVE-1 (GHSA-1)"),
        ("lib", "1.1\n--index-url=http://evil", "isn't a valid library name and version"),
        ("lib @ http://evil", "1.1", "isn't a valid library name and version"),
    ],
)
def test_rejects_a_proposal_that_cannot_work(service, library, version, reason):
    decision, reasons, _ = examine(service, Proposal(library, version, ""))
    assert decision == "reject"
    assert reason in reasons


def test_never_installs_a_package_only_because_an_llm_named_it(service, monkeypatch):
    before = checks.baseline(service) | {"advisory": Advisory("GHSA-1", "", ("1.1",))}
    monkeypatch.setattr(Service, "libraries", lambda self: pytest.fail("installed something"))
    trial = checks.Trial(Proposal("invented", "1.0", ""), FINDING, before, service)
    assert decide(trial.run())[0] == "reject"


def test_a_new_major_version_needs_a_person(service):
    assert examine(service, Proposal("lib", "2.0", ""))[:2] == ("review", "new major version: lib 1.0 -> 2.0")


def test_overriding_a_version_that_is_set_elsewhere_needs_a_person(service, monkeypatch):
    pins = Service.libraries
    monkeypatch.setattr(Service, "libraries", lambda self: {"indirect": "1.0"} | pins(self))
    service.manifest.write_text("lib==1.1\n")
    decision, reasons, _ = examine(service, Proposal("indirect", "1.1", ""))
    assert (decision, reasons) == (
        "review", "adds an entry for indirect to requirements.lock, because its version is set elsewhere"
    )


def test_a_service_without_tests_needs_a_person(service, monkeypatch):
    monkeypatch.setattr(Service, "ci_tests", lambda self: {"test_ci": SKIPPED})
    assert examine(service)[:2] == ("review", "the service has no CI tests")


def test_untested_code_needs_a_person(service):
    service.using, service.untested_code = [service.root / "worker/app.py"], ["app.price"]
    decision, reasons, _ = examine(service)
    assert decision == "review"
    assert "app.price" in reasons


@pytest.mark.parametrize(
    ("before", "after", "decision"),
    [
        (None, "broken", "reject"),  # passes without the change, so the change broke it
        ("broken", "broken", "accept"),  # the change isn't the reason
        (None, "gone", "review"),
        (None, SKIPPED, "review"),
        (SKIPPED, SKIPPED, "accept"),
    ],
)
def test_compares_the_switched_off_tests(service, before, after, decision):
    known = {"test_ci": None, "test_switched_off": before}
    service.tests = {"test_ci": None} | ({} if after == "gone" else {"test_switched_off": after})
    assert examine(service, every_test=known)[0] == decision


@pytest.mark.parametrize("step", ["libraries", "ci_tests", "every_test", "start"])
@pytest.mark.parametrize(("problem", "decision"), [(Broken("it fails"), "reject"), (CouldNotRun("no answer"), "review")])
def test_a_failing_step(service, monkeypatch, step, problem, decision):
    def fail(self):
        raise problem

    before = checks.baseline(service)
    monkeypatch.setattr(Service, step, fail)
    assert examine(service, **before)[0] == decision
    # If the step fails without the change too, it says nothing about the proposal.
    service.manifest.write_text("lib==1.0\nother==3.0\n")
    assert examine(service)[0] == "review"


def test_fix_that_cannot_be_confirmed_needs_a_person(service):
    assert examine(service, advisory=CouldNotRun("can't reach it"))[:2] == ("review", "can't reach it")


def test_a_fresh_release_needs_a_person_unless_an_advisory_names_it(service):
    service.age = timedelta(days=6, hours=23)
    assert examine(service)[0] == "accept"
    service.manifest.write_text("lib==1.0\nother==3.0\n")
    decision, reasons, _ = examine(service, Proposal("lib", "1.2", ""))
    assert decision == "review"
    assert "less than 7 days ago, so it wasn't built or run" in reasons
    # The advisory names a version of the vulnerable library, not of any other one.
    trial = checks.Trial(Proposal("other", "1.1", ""), FINDING, {"advisory": Advisory("GHSA-1", "", ("1.1",))}, service)
    trial.version_exists()
    with pytest.raises(checks.NeedsReview, match="less than 7 days ago"):
        trial.release_age()


@pytest.mark.parametrize("known_date", [True, False])
def test_never_runs_a_release_that_may_be_too_new(service, monkeypatch, known_date):
    def unknown(self, library, version):
        raise CouldNotRun("can't reach the registry")

    before = checks.baseline(service) | {"advisory": Advisory("GHSA-1", "", ("1.1",))}
    service.age = timedelta(days=1)
    if not known_date:
        monkeypatch.setattr(Service, "released", unknown)
    for step in ("libraries", "ci_tests", "every_test", "start"):
        monkeypatch.setattr(Service, step, lambda self: pytest.fail("ran the new version"))

    trial = checks.Trial(Proposal("lib", "1.2", ""), FINDING, before, service)
    decision, reasons = decide(trial.run())
    assert decision == "review"
    # The person sees what wasn't checked, and still gets the change itself.
    assert reasons[-1] == (
        "checks that didn't run: library list, fixes the vulnerability, build and tests, "
        "switched-off tests, starts, tests cover the code"
    )
    assert trial.changes == {service.manifest: ("lib==1.0\nother==3.0\n", "lib==1.2\nother==3.0\n")}


def test_a_forbidden_change_is_rejected_even_if_the_release_is_too_new(service):
    service.age = timedelta(days=1)
    edit = Edit("tests/test_app.py", "a = 1", "a = 2")
    assert examine(service, Proposal("lib", "1.2", "", (edit,)))[0] == "reject"


def test_a_bug_in_the_harness_leads_to_review(service, monkeypatch):
    before = checks.baseline(service)
    monkeypatch.setattr(Service, "start", lambda self: 1 / 0)
    monkeypatch.setattr(checks, "baseline", lambda project: before)
    decision, reasons, _ = examine(service)
    assert decision == "review"
    assert "ZeroDivisionError" in reasons
