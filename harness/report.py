"""Writes down what happened: the report, and the evidence for each attempt."""

import difflib
import json
from dataclasses import asdict
from pathlib import Path

from .models import Attempt, Proposal, Result


def title(proposal: Proposal) -> str:
    return f"{proposal.library} {proposal.version}" + (" with a code change" if proposal.edits else "")


def report(results: list[Result], agent: str, commit: str) -> str:
    lines = ["# Patch harness report", "", f"Agent: {agent}", f"Commit: {commit}"]
    for result in results:
        f = result.finding
        lines += ["", f"## {f.id}: {result.decision.upper()}", ""]
        lines += [f"{f.package} in {f.service}, {f.cve}, {f.severity}", ""]
        for number, attempt in enumerate(result.attempts, 1):
            lines.append(f"{number}. {title(attempt.proposal)}: {attempt.decision}")
            lines += [f"   - {reason}" for reason in attempt.reasons]
        lines += [f"- Note: {note}" for note in result.notes]
        if result.decision == "reject":
            lines.append("- No proposal passed, so a person has to fix this one.")
    return "\n".join(lines) + "\n"


def save_evidence(attempt: Attempt, folder: Path) -> None:
    folder.mkdir(parents=True)
    checks = [{"name": c.name, "outcome": c.outcome, "detail": c.detail} for c in attempt.checks]
    _save(folder / "proposal.json", asdict(attempt.proposal))
    _save(folder / "checks.json", {"decision": attempt.decision, "commit": attempt.commit, "checks": checks})
    (folder / "change.diff").write_text(_diff(attempt.changes))
    if attempt.log:
        (folder / "log.txt").write_text(attempt.log + "\n")


def _save(file: Path, data: dict) -> None:
    file.write_text(json.dumps(data, indent=2) + "\n")


def _diff(changes: dict[str, tuple[str, str]]) -> str:
    lines = []
    for file, (old, new) in changes.items():
        lines += difflib.unified_diff(old.splitlines(True), new.splitlines(True), f"a/{file}", f"b/{file}")
    return "".join(lines)
