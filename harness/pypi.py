"""Python projects with a pinned requirements file."""

import ast
import json
import re
import sys
import tomllib
from datetime import datetime
from pathlib import Path, PurePosixPath

from . import junit, web
from .shell import Broken, CouldNotRun, run, tail
from .versions import numbers


class PipProject:
    ecosystem = "PyPI"
    manifests = ("requirements.lock", "requirements.txt")
    name_format = re.compile(r"[a-z0-9][\w.-]*", re.ASCII | re.IGNORECASE)
    editable = "existing .py files, except tests and setup.py"

    def __init__(self, manifest: Path):
        self.manifest = manifest
        self.root = manifest.parent
        self.venv = self.root.parent / f".{self.root.name}-venv"
        self.python = self.venv / "bin/python"

    @staticmethod
    def key(library: str) -> str:
        return re.sub(r"[-_.]+", "-", library).lower()

    # --- versions ---------------------------------------------------------

    def released(self, library: str, version: str) -> datetime | None:
        """When this version was published, or None if it doesn't exist."""
        answer = web.fetch(f"https://pypi.org/pypi/{self.key(library)}/{version}/json")
        files = json.loads(answer[0])["urls"] if answer else []
        return min((datetime.fromisoformat(f["upload_time_iso_8601"]) for f in files), default=None)

    def newer_versions(self, library: str, than: str) -> list[str]:
        answer = web.fetch(f"https://pypi.org/pypi/{self.key(library)}/json")
        found = json.loads(answer[0])["releases"] if answer else {}
        return sorted((v for v in found if numbers(v) > numbers(than)), key=numbers)

    @classmethod
    def set_version(cls, lock: str, library: str, version: str) -> tuple[str, str | None]:
        """Returns the changed file and the previous version, or None if the library is new in it."""
        lines = lock.splitlines(keepends=True)
        for number, line in enumerate(lines):
            pin = re.match(r"\s*([A-Za-z0-9][\w.-]*)(?:\[[^\]]*\])?\s*==\s*([^\s;#\\]+)", line)
            if pin and cls.key(pin[1]) == cls.key(library):
                lines[number] = line[: pin.start(2)] + version + line[pin.end(2) :]
                return "".join(lines), pin[2]
        return f"{lock.rstrip()}\n{library}=={version}\n", None

    def libraries(self) -> dict[str, str]:
        """Installs the requirements and lists every library that ends up installed."""
        code, output = run([sys.executable, "-m", "venv", self.venv], self.root)
        if code:
            raise CouldNotRun("can't create a virtual environment")
        # No cache: pip would reuse packages built earlier in a different setup.
        code, output = self._pip("install", "-r", self.manifest.name)
        if code:
            raise Broken("the requirements don't install", tail(output))
        code, output = self._pip("freeze")
        if code:
            raise CouldNotRun("pip can't list the installed libraries")
        pins = (line.split("==") for line in output.splitlines() if "==" in line)
        return {self.key(name): version.strip() for name, version in pins}

    # --- build, test, start -----------------------------------------------

    def ci_tests(self) -> dict[str, str | None]:
        """Runs the tests as CI does, measuring coverage."""
        code, output = self._pip("install", "pytest", "coverage", "-c", self.manifest.name)
        if code:
            raise CouldNotRun("pytest and coverage don't install")
        code, output = run(
            [self.python, "-m", "coverage", "run", "--source=.", "-m", "pytest", "--junitxml=.harness-ci.xml"],
            self.root,
        )
        if code == 5:  # pytest found no tests
            return {}
        report = self.root / ".harness-ci.xml"
        results = junit.read([report]) if report.is_file() else {}
        if failed := junit.failed(results):
            raise Broken(f"CI tests fail: {', '.join(failed)}", tail(output))
        if code:
            raise Broken("the tests don't run", tail(output))
        return results

    def every_test(self) -> dict[str, str | None]:
        """Runs all tests, also those that are marked to be skipped or left out by the pytest settings."""
        code, output = run(
            [self.python, "-m", "pytest", "-o", "addopts=", "-p", "no:skipping", "--junitxml=.harness-all.xml"],
            self.root,
        )
        if code == 5:
            return {}
        if code not in (0, 1):  # 1: some tests failed, and the report says which
            raise CouldNotRun("the switched-off tests don't run")
        return junit.read([self.root / ".harness-all.xml"])

    def start(self) -> str:
        settings = self.root / "pyproject.toml"
        project = tomllib.loads(settings.read_text()).get("project", {}) if settings.is_file() else {}
        if project.get("scripts"):
            raise CouldNotRun("the harness doesn't know how to start this Python service")
        return "nothing to start"

    # --- code that uses a library -----------------------------------------

    def files_using(self, libraries: set[str]) -> list[Path]:
        code, output = run(
            [self.python, "-c", "import importlib.metadata as m, json; print(json.dumps(m.packages_distributions()))"],
            self.root,
        )
        if code:
            raise CouldNotRun("can't tell which modules belong to the library")
        modules = {
            module for module, owners in json.loads(output).items() if {self.key(o) for o in owners} & libraries
        }
        return sorted(f for f in self._sources() if _imports(f) & modules)

    def untested(self, files: list[Path]) -> list[str]:
        """Functions in these files that no CI test runs."""
        code, output = run([self.python, "-m", "coverage", "json", "-o", ".harness-coverage.json"], self.root)
        if code:
            return [f.stem for f in files]  # no test ran at all
        report = json.loads((self.root / ".harness-coverage.json").read_text())["files"]
        found = []
        for file in files:
            covered = report.get(file.relative_to(self.root).as_posix(), {})
            functions = {name: f for name, f in covered.get("functions", {}).items() if name}
            if not covered.get("executed_lines"):
                found += [f"{file.stem}.{name}" for name in functions] or [file.stem]
            else:
                found += [f"{file.stem}.{name}" for name, f in functions.items() if not f["executed_lines"]]
        return found

    @staticmethod
    def is_editable(path: PurePosixPath) -> bool:
        hidden = any(part.startswith(".") for part in path.parts)  # such as .github
        test = {"test", "tests"} & set(path.parts) or re.fullmatch(r"test_.*|.*_test|conftest|setup", path.stem)
        return path.suffix == ".py" and not hidden and not test

    # --- helpers ----------------------------------------------------------

    def _pip(self, *arguments: str) -> tuple[int, str]:
        return run([self.python, "-m", "pip", "--no-cache-dir", "--disable-pip-version-check", *arguments], self.root)

    def _sources(self) -> list[Path]:
        return [f for f in self.root.rglob("*.py") if self.is_editable(PurePosixPath(f.relative_to(self.root).as_posix()))]


def _imports(file: Path) -> set[str]:
    names = set()
    for node in ast.walk(ast.parse(file.read_text())):
        if isinstance(node, ast.Import):
            names |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names
