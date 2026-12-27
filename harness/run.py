"""Takes findings to decisions: propose, try, decide, and try again after a reject."""

import re
import sys
import tempfile
import traceback
from pathlib import Path

from . import advisories, checks
from .agent import AgentFailed, task
from .models import Attempt, Finding, Proposal, Result
from .policy import decide
from .report import save_evidence, title
from .repository import Repository, find_project
from .shell import CouldNotRun


class Harness:
    def __init__(self, repository: Repository, agent, retries: int, evidence: Path):
        self.repository = repository
        self.agent = agent
        self.retries = retries
        self.evidence = evidence
        self._services: dict[str, tuple] = {}

    def run(self, findings: list[Finding]) -> list[Result]:
        with tempfile.TemporaryDirectory(prefix="patch-harness-") as folder:
            self.folder = Path(folder).resolve()
            return [self._handle(finding) for finding in findings]

    def _handle(self, finding: Finding) -> Result:
        try:
            return self._fix(finding)
        except Exception as error:  # one finding must not stop the others
            traceback.print_exc()
            return Result(finding, [f"the harness failed: {error!r}"])

    def _fix(self, finding: Finding) -> Result:
        result = Result(finding)
        try:
            project, before = self._service(finding.service)
            installed = self._installed(finding, project, before, result.notes)
        except CouldNotRun as problem:
            result.notes.append(str(problem))
            return result

        advisory = self._advisory(finding, project, installed, result.notes)
        propose = self.agent.start(finding, task(finding, project, installed, advisory))
        name = re.sub(r"[^\w-]+", "-", finding.id)
        rejected = None
        for number in range(1, self.retries + 2):
            _say(f"{finding.id}: asking for a proposal")
            try:
                proposal = propose(rejected)
            except AgentFailed as problem:
                result.notes.append(f"the agent gave no usable answer: {problem}")
                break
            if proposal.version is None:
                result.notes.append(f"the agent has no fix: {proposal.reason}")
                break
            _say(f"{finding.id}: trying {title(proposal)}")
            attempt = self._try(finding, proposal, before | {"advisory": advisory})
            try:
                if attempt.decision == "accept":
                    result.notes.append(self._commit(finding, attempt, f"patch-harness/{name}-{proposal.version}"))
            finally:  # also if the commit fails
                save_evidence(attempt, self.evidence / name / f"attempt-{number}")
            result.attempts.append(attempt)
            if attempt.decision != "reject":
                break
            rejected = "\n\n".join(filter(None, ["; ".join(attempt.reasons), attempt.log]))
        return result

    def _try(self, finding: Finding, proposal: Proposal, before: dict) -> Attempt:
        """Runs all checks in a new copy of the repository."""
        with tempfile.TemporaryDirectory(dir=self.folder) as folder:
            copy = self.repository.copy_to(Path(folder) / "copy")
            trial = checks.Trial(proposal, finding, before, find_project(copy, finding.service))
            results = trial.run()
        # Only what the harness wrote itself, not what a build may have changed.
        changes = {file.relative_to(copy).as_posix(): texts for file, texts in trial.changes.items()}
        return Attempt(proposal, results, changes, *decide(results))

    def _commit(self, finding: Finding, attempt: Attempt, branch: str) -> str:
        proposal = attempt.proposal
        message = (
            f"Update {proposal.library} to {proposal.version}\n\n"
            f"Fixes {finding.cve} ({finding.id}). Version proposed by: {self.agent.name}.\n"
            "Change made and checked by the patch harness."
        )
        files = {file: new for file, (_, new) in attempt.changes.items()}
        attempt.commit = self.repository.save_on_branch(branch, files, message)
        if attempt.commit is None:
            return f"branch {branch} already exists, left as it is"
        return f"saved on the local branch {branch} as commit {attempt.commit}"

    def _service(self, name: str) -> tuple:
        """The service without any change, and its results. Only runs once per service."""
        if name not in self._services:
            _say(f"{name}: building and testing it without a change")
            copy = self.repository.copy_to(self.folder / f"service-{len(self._services)}" / "copy")
            project = find_project(copy, name)
            self._services[name] = project, checks.baseline(project)
        return self._services[name]

    @staticmethod
    def _installed(finding: Finding, project, before: dict, notes: list[str]) -> str:
        """The version that the service really uses."""
        libraries = before["libraries"]
        if isinstance(libraries, CouldNotRun):
            return finding.installed_version
        installed = libraries.get(project.key(finding.package))
        if installed is None:
            raise CouldNotRun(f"the finding is wrong or out of date: {finding.service} doesn't use {finding.package}")
        if installed != finding.installed_version:
            notes.append(f"the finding says {finding.installed_version}, but the service uses {installed}")
        return installed

    @staticmethod
    def _advisory(finding: Finding, project, installed: str, notes: list[str]):
        """The public advisory, or why there's none. The scanner's data can be wrong."""
        try:
            advisory = advisories.find(project.ecosystem, finding.package, installed, finding.cve)
        except CouldNotRun as problem:
            return CouldNotRun(f"can't check the fix against public advisories: {problem}")
        if advisory is None:
            return CouldNotRun(f"no public advisory lists {finding.cve} for {finding.package} {installed}")
        if finding.fixed_version not in advisory.fixed_versions:
            notes.append(
                f"the finding lists {finding.fixed_version or 'no fixed version'}, "
                f"but {advisory.id} lists {' or '.join(advisory.fixed_versions) or 'none'}"
            )
        return advisory


def _say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)
