"""The whole loop on small repositories. The first two tests do real builds with Maven and pip."""

import json
import shutil
import subprocess

import pytest

from harness import advisories, checks
from harness.models import Edit, Finding, Proposal
from harness.repository import Repository
from harness.run import Harness

POM = """\
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>demo</groupId>
  <artifactId>prices</artifactId>
  <version>1</version>
  <properties>
    <maven.compiler.release>17</maven.compiler.release>
    <project.build.sourceEncoding>UTF-8</project.build.sourceEncoding>
  </properties>
  <dependencies>
    <dependency>
      <groupId>commons-collections</groupId>
      <artifactId>commons-collections</artifactId>
      <version>3.2.1</version>
    </dependency>
    <dependency>
      <groupId>org.junit.jupiter</groupId>
      <artifactId>junit-jupiter</artifactId>
      <version>5.8.2</version>
      <scope>test</scope>
    </dependency>
  </dependencies>
</project>
"""
PRICES = """\
package demo;

import org.apache.commons.collections.map.MultiValueMap;

public class Prices {
    private final MultiValueMap prices = new MultiValueMap();

    public int add(String item, int price) {
        prices.put(item, price);
        return prices.size(item);
    }
}
"""
PRICES_TEST = """\
package demo;

import static org.junit.jupiter.api.Assertions.*;
import org.junit.jupiter.api.*;

class PricesTest {
    @Test
    void addsAPrice() {
        assertTrue(new Prices().add("a", 1) > 0);
    }

    @Test
    @Disabled("flaky")
    void countsThePrices() {
        assertEquals(1, new Prices().add("a", 1));
    }
}
"""
LETTERS = """\
from jinja2 import Template


def greet(name):
    return Template("Hello {{ name }}").render(name=name)
"""
DOMAINS = """\
import idna


def encode(name):
    return idna.encode(name)
"""
LETTERS_TEST = """\
import pytest
from letters import greet


def test_greet():
    assert greet("you") == "Hello you"


@pytest.mark.skip(reason="flaky")
def test_greet_nobody():
    assert greet("") == "Hello "
"""


class Script:
    """An agent that gives fixed answers and remembers why they were rejected."""

    name = "script"

    def __init__(self, *proposals):
        self.proposals = iter(proposals)
        self.told = []

    def start(self, finding, task):
        def propose(rejected):
            self.told.append(rejected)
            return next(self.proposals)

        return propose


@pytest.fixture
def repo(tmp_path):
    def create(files):
        root = tmp_path / "repo"
        for name, text in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)
        git(root, "init", "-q", "-b", "main")
        git(root, "add", ".")
        git(root, "-c", "user.name=t", "-c", "user.email=t@localhost", "commit", "-q", "-m", "first")
        return root

    return create


def git(root, *arguments) -> str:
    return subprocess.run(["git", "-C", root, *arguments], check=True, capture_output=True, text=True).stdout


def changed_lines(root, branch) -> list[str]:
    return [x for x in git(root, "diff", "-U0", "main", branch).splitlines() if x[0] in "+-" and x[:3] not in ("---", "+++")]


@pytest.mark.skipif(not shutil.which("mvn"), reason="needs Maven")
def test_java_reject_then_accept(repo, tmp_path):
    root = repo({
        "services/prices/pom.xml": POM,
        "services/prices/src/main/java/demo/Prices.java": PRICES,
        "services/prices/src/test/java/demo/PricesTest.java": PRICES_TEST,
    })
    library = "commons-collections:commons-collections"
    finding = Finding("F-1", "CVE-2015-6420", "high", "prices", library, "3.2.1")
    edit = Edit("src/main/java/demo/Prices.java", "return prices.size(item);", "return 100;")
    agent = Script(Proposal(library, "3.2.2", "", (edit,)), Proposal(library, "3.2.2", ""))

    result = Harness(Repository(root), agent, 2, tmp_path / "evidence").run([finding])[0]
    assert [a.decision for a in result.attempts] == ["reject", "accept"], result
    # The first one passes CI, because CI doesn't run the test that it breaks. The agent is told why.
    assert "breaks tests that CI doesn't run: demo.PricesTest.countsThePrices" in agent.told[1]
    assert "expected: <1> but was: <100>" in agent.told[1]
    assert "the finding lists no fixed version, but GHSA-6hgm-866r-3cjv lists 3.2.2" in result.notes[0]
    assert changed_lines(root, "patch-harness/F-1-3.2.2") == [
        "-      <version>3.2.1</version>", "+      <version>3.2.2</version>"
    ]


def test_python_accepts_tested_code_and_sends_untested_code_to_review(repo, tmp_path):
    root = repo({
        "letters/requirements.lock": "Jinja2==3.1.2\nMarkupSafe==2.1.5\nidna==3.6\n",
        "letters/letters.py": LETTERS,
        "letters/domains.py": DOMAINS,
        "letters/test_letters.py": LETTERS_TEST,
    })
    (root / "letters/letters.py").write_text("not committed yet")
    before = git(root, "status", "--porcelain")
    tested = Finding("F-1", "CVE-2024-22195", "medium", "letters", "Jinja2", "3.1.2")
    untested = Finding("F-2", "CVE-2024-3651", "medium", "letters", "idna", "3.6")
    agent = Script(Proposal("jinja2", "3.1.3", ""), Proposal("idna", "3.7", ""))

    first, second = Harness(Repository(root), agent, 0, tmp_path / "evidence").run([tested, untested])
    assert first.decision == "accept", first
    assert second.decision == "review"
    assert second.attempts[0].reasons == ["uses the changed libraries, but no CI test runs it: domains.encode"]

    # Only the accepted one is on a branch, and the files that are checked out stay as they were.
    assert git(root, "branch", "--format=%(refname:short)").split() == ["main", "patch-harness/F-1-3.1.3"]
    assert changed_lines(root, "patch-harness/F-1-3.1.3") == ["-Jinja2==3.1.2", "+Jinja2==3.1.3"]
    assert git(root, "status", "--porcelain") == before
    # The evidence is complete, and a person can apply the change with git.
    evidence = tmp_path / "evidence/F-2/attempt-1"
    saved = json.loads((evidence / "checks.json").read_text())
    assert saved["decision"] == "review"
    assert "also those CI doesn't run (2)" in next(c["detail"] for c in saved["checks"] if c["name"] == "switched-off tests")
    git(root, "apply", "--check", evidence / "change.diff")


@pytest.fixture
def no_builds(monkeypatch):
    """The unchanged service passes, and there's an advisory for it. A proposal gets `decision`."""
    known = {"libraries": {"lib": "1.0"}, "ci_tests": {}, "every_test": {}, "start": "nothing to start"}
    monkeypatch.setattr(checks, "baseline", lambda project: known)
    monkeypatch.setattr(advisories, "find", lambda *arguments: advisories.Advisory("GHSA-1", "", ("1.1",)))
    monkeypatch.setattr("harness.run.task", lambda *arguments: "the task")
    monkeypatch.setattr(checks.Trial, "run", lambda self: self.only_version_numbers() and results)
    results = [checks.Check("starts", "reject", "it breaks")]
    return results


FINDING = Finding("F-1", "CVE-1", "high", "app", "lib", "1.0", fixed_version="1.1")
SERVICE = {"app/requirements.lock": "lib==1.0\n"}


def test_retries_are_limited(repo, tmp_path, no_builds):
    agent = Script(*[Proposal("lib", "1.1", "")] * 9)
    result = Harness(Repository(repo(SERVICE)), agent, 2, tmp_path / "evidence").run([FINDING])[0]
    assert [a.decision for a in result.attempts] == ["reject"] * 3
    assert agent.told == [None, "it breaks", "it breaks"]


@pytest.mark.parametrize(("decision", "branches"), [("accept", 1), ("review", 0), ("reject", 0)])
def test_only_an_accepted_change_goes_on_a_branch(repo, tmp_path, no_builds, monkeypatch, decision, branches):
    monkeypatch.setattr("harness.run.decide", lambda results: (decision, []))
    root = repo(SERVICE)
    Harness(Repository(root), Script(Proposal("lib", "1.1", "")), 0, tmp_path / "evidence").run([FINDING])
    commits = git(root, "for-each-ref", "--format=%(objectname)", "refs/heads/patch-harness").split()
    assert len(commits) == branches
    # The evidence names the commit, because a branch can be changed later.
    saved = json.loads((tmp_path / "evidence/F-1/attempt-1/checks.json").read_text())
    assert (saved["decision"], saved["commit"]) == (decision, commits[0] if commits else None)


def test_the_evidence_is_saved_even_if_the_commit_fails(repo, tmp_path, no_builds, monkeypatch):
    monkeypatch.setattr("harness.run.decide", lambda results: ("accept", []))
    monkeypatch.setattr(Repository, "save_on_branch", lambda *arguments: 1 / 0)
    agent = Script(Proposal("lib", "1.1", ""))
    result = Harness(Repository(repo(SERVICE)), agent, 0, tmp_path / "evidence").run([FINDING])[0]
    assert result.decision == "review"
    saved = json.loads((tmp_path / "evidence/F-1/attempt-1/checks.json").read_text())
    assert (saved["decision"], saved["commit"]) == ("accept", None)


def test_an_existing_branch_is_left_alone(repo, tmp_path, no_builds, monkeypatch):
    monkeypatch.setattr("harness.run.decide", lambda results: ("accept", []))
    root = repo(SERVICE)
    git(root, "branch", "patch-harness/F-1-1.1")
    result = Harness(Repository(root), Script(Proposal("lib", "1.1", "")), 0, tmp_path / "evidence").run([FINDING])[0]
    assert result.notes == ["branch patch-harness/F-1-1.1 already exists, left as it is"]
    assert result.attempts[0].commit is None  # someone else's commit isn't evidence for this fix
    assert git(root, "rev-parse", "main") == git(root, "rev-parse", "patch-harness/F-1-1.1")


def test_without_a_proposal_a_person_has_to_look(repo, tmp_path, no_builds):
    agent = Script(Proposal("lib", None, "no release has it"))
    result = Harness(Repository(repo(SERVICE)), agent, 2, tmp_path / "evidence").run([FINDING])[0]
    assert (result.decision, result.notes) == ("review", ["the agent has no fix: no release has it"])


@pytest.mark.parametrize(
    ("service", "package", "note"),
    [
        ("app", "gone", "the finding is wrong or out of date: app doesn't use gone"),
        ("unknown", "lib", "found no Maven or pip project for unknown"),
    ],
)
def test_a_finding_that_does_not_fit_goes_to_a_person(repo, tmp_path, no_builds, service, package, note):
    finding = Finding("F-1", "CVE-1", "high", service, package, "1.0")
    result = Harness(Repository(repo(SERVICE)), Script(), 2, tmp_path / "evidence").run([finding])[0]
    assert (result.decision, result.notes) == ("review", [note])


def test_one_finding_cannot_stop_the_others(repo, tmp_path, no_builds):
    class Crash:
        def start(self, finding, task):
            raise RuntimeError("a bug")

    unknown = Finding("F-2", "CVE-1", "high", "unknown", "lib", "1.0")
    first, second = Harness(Repository(repo(SERVICE)), Crash(), 0, tmp_path / "evidence").run([FINDING, unknown])
    assert (first.decision, first.notes) == ("review", ["the harness failed: RuntimeError('a bug')"])
    assert "unknown" in second.notes[0]
