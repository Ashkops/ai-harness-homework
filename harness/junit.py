"""Reads test results in the JUnit XML format, which Maven and pytest both write."""

import xml.etree.ElementTree as ET
from pathlib import Path

SKIPPED = "didn't run"


def read(files: list[Path]) -> dict[str, str | None]:
    """Maps each test to None if it passed, and otherwise to SKIPPED or its error message."""
    results = {}
    for file in files:
        for case in ET.parse(file).iter("testcase"):
            name = f"{case.get('classname')}.{case.get('name')}"
            problems = [*case.iter("failure"), *case.iter("error")]
            if problems:
                outcome = problems[0].get("message") or problems[0].text or "failed"
            else:
                outcome = SKIPPED if case.find("skipped") is not None else None
            results[name] = results.get(name) or outcome
    return results


def failed(results: dict[str, str | None]) -> list[str]:
    return sorted(name for name, problem in results.items() if problem not in (None, SKIPPED))
