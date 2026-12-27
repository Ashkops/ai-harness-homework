"""Command line, see README.md."""

import argparse
import json
from datetime import datetime
from pathlib import Path

from .agent import ClaudeAgent, SimulatedAgent
from .models import Finding
from .report import report
from .repository import Repository
from .run import Harness


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m harness", description="An agent proposes dependency fixes, the harness decides about them."
    )
    parser.add_argument("--agent", choices=("simulated", "claude"), required=True, help="who proposes the fixes")
    parser.add_argument("--repo", type=Path, default=Path(), help="the git repository to fix (default: this folder)")
    parser.add_argument("--findings", type=Path, help="default: findings/findings.json in the repository")
    parser.add_argument("--retries", type=int, default=2, help="new proposals after a reject (default: 2)")
    options = parser.parse_args()

    repository = Repository(options.repo)
    file = options.findings or repository.path / "findings/findings.json"
    findings = [Finding.from_dict(finding) for finding in json.loads(file.read_text())["findings"]]
    agent = SimulatedAgent() if options.agent == "simulated" else ClaudeAgent()

    evidence = Path(__file__).parent / "runs" / f"{datetime.now():%Y-%m-%dT%H-%M-%S}"
    evidence.mkdir(parents=True)
    results = Harness(repository, agent, options.retries, evidence).run(findings)

    text = report(results, agent.name, repository.commit)
    (evidence / "report.md").write_text(text)
    print(f"\n{text}\nEvidence: {evidence}")


if __name__ == "__main__":
    main()
