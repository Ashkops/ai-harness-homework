"""Tries one proposal in a throwaway copy of the repository.

Each check returns what it saw, or raises:
  Broken       the proposal breaks something      -> reject
  NeedsReview  it works, but a person has to look -> review
  CouldNotRun  the check gave no answer           -> review
"""

import re
import traceback
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from . import advisories
from .junit import SKIPPED
from .models import Check, Finding, Proposal
from .shell import Broken, CouldNotRun
from .versions import changed, differences

VERSION = re.compile(r"[a-z0-9][\w.+-]*", re.ASCII | re.IGNORECASE)
MINIMUM_AGE = 7  # days, from CONTRIBUTING.md


class NeedsReview(Exception):
    """It works, but a person has to look at it."""


def baseline(project) -> dict[str, object]:
    """Runs every step on the unchanged service, to compare proposals with.

    A step that already fails here can't say anything about a proposal.
    """
    results = {}
    for step in ("libraries", "ci_tests", "every_test", "start"):
        try:
            results[step] = getattr(project, step)()
        except Broken as problem:
            results[step] = CouldNotRun(f"already fails without the change: {problem}")
        except CouldNotRun as problem:
            results[step] = problem
    return results


class Trial:
    def __init__(self, proposal: Proposal, finding: Finding, before: dict, project):
        self.proposal = proposal
        self.finding = finding
        self.before = before  # from baseline(), plus the advisory
        self.project = project  # in the throwaway copy
        self.changes: dict[Path, tuple[str, str]] = {}  # file -> old and new text
        self.previous: str | None = None  # the version that was replaced
        self.released: datetime | None = None
        self.libraries: tuple[dict, dict] | None = None  # before and after the change

    def run(self) -> list[Check]:
        results = []
        for name, check in (
            ("version exists", self.version_exists),
            ("allowed files", self.allowed_files),
            ("only version numbers change", self.only_version_numbers),
            ("release age", self.release_age),
            # The checks below download, build and run the new version.
            ("library list", self.library_list),
            ("fixes the vulnerability", self.fixes_vulnerability),
            ("build and tests", self.build_and_tests),
            ("switched-off tests", self.switched_off_tests),
            ("starts", self.starts),
            ("tests cover the code", self.tests_cover_code),
        ):
            try:
                results.append(Check(name, "pass", check()))
            except Broken as problem:
                results.append(Check(name, "reject", str(problem), problem.log))
                break
            except (NeedsReview, CouldNotRun) as doubt:
                results.append(Check(name, "review", str(doubt)))
            except Exception as error:  # a bug in the harness must never lead to Accept
                results.append(Check(name, "review", f"the harness failed: {error!r}", traceback.format_exc()))
            if name == "release age" and results[-1].outcome != "pass":
                break  # it could be hacked, so never run it
        return results

    # --- make the change --------------------------------------------------

    def version_exists(self) -> str:
        library, version = self.proposal.library, self.proposal.version
        if not self.project.name_format.fullmatch(library) or not VERSION.fullmatch(version):
            raise Broken(f"{library!r} {version!r} isn't a valid library name and version")
        self.released = self.project.released(library, version)
        if self.released is None:
            raise Broken(f"{library} {version} doesn't exist")
        return f"{library} {version} was released on {self.released:%Y-%m-%d}"

    def allowed_files(self) -> str:
        """Makes the code changes. They may only touch the service's own source files."""
        root = self.project.root.resolve()
        for edit in self.proposal.edits:
            file = (root / edit.path).resolve()  # follows links and ".."
            if (
                not file.is_relative_to(root)
                or not self.project.is_editable(PurePosixPath(file.relative_to(root)))
                or not file.is_file()
            ):
                raise Broken(f"may not change {edit.path}, only {self.project.editable}")
            text = _read(file)
            if text.count(edit.find) != 1:
                raise Broken(f"the text to replace must occur once in {edit.path}, not {text.count(edit.find)} times")
            self._write(file, text.replace(edit.find, edit.replace))
        return f"changes {', '.join(f.name for f in self.changes)}" if self.changes else "changes no code"

    def only_version_numbers(self) -> str:
        """Changes the version. The harness does this itself, the LLM only names it."""
        library, version, manifest = self.proposal.library, self.proposal.version, self.project.manifest
        text, previous = self.project.set_version(_read(manifest), library, version)
        known = self._before("libraries")
        if previous is None and self.project.key(library) not in known:
            # Never install a package only because an LLM named it.
            raise Broken(f"the service doesn't use {library}")
        self._write(manifest, text)
        self.previous = previous

        doubts = []
        if self.proposal.edits:
            doubts.append("contains code written by the LLM")
        if previous is None:
            doubts.append(f"adds an entry for {library} to {manifest.name}, because its version is set elsewhere")
        if doubts:
            raise NeedsReview("; ".join(doubts))
        return f"only changes {library} {previous} -> {version}"

    # --- try it -----------------------------------------------------------

    def library_list(self) -> str:
        before, after = self._before("libraries"), self.project.libraries()
        # A Maven parent isn't in the list, so add the library that was changed.
        name = self.project.key(self.proposal.library)
        if self.previous is not None:
            before, after = {name: self.previous} | before, {name: self.proposal.version} | after
        self.libraries = before, after
        if problems := differences(before, after):
            raise NeedsReview("; ".join(problems))
        steps = [f"{n} {before[n]} -> {after[n]}" for n in sorted(changed(before, after))]
        return f"changes {', '.join(steps) or 'nothing'}"

    def fixes_vulnerability(self) -> str:
        self._before("advisory")
        package, cve = self.finding.package, self.finding.cve
        version = self._libraries()[1].get(self.project.key(package))
        if version is None:
            return f"the service no longer uses {package}"
        if advisory := advisories.find(self.project.ecosystem, package, version, cve):
            raise Broken(f"{package} {version} still has {cve} ({advisory.id})")
        return f"{package} {version} doesn't have {cve}"

    def build_and_tests(self) -> str:
        self._before("ci_tests")
        passed = [name for name, problem in self.project.ci_tests().items() if problem is None]
        if not passed:
            raise NeedsReview("the service has no CI tests")
        return f"the build works and all CI tests pass ({len(passed)})"

    def switched_off_tests(self) -> str:
        """Every test that passes without the change has to pass with it, also if CI doesn't run it."""
        before, after = self._before("every_test"), self.project.every_test()
        passed = sorted(name for name, problem in before.items() if problem is None)
        if broken := [name for name in passed if after.get(name, SKIPPED) not in (None, SKIPPED)]:
            log = "\n\n".join(f"{name}\n{after[name]}" for name in broken)
            raise Broken(f"breaks tests that CI doesn't run: {', '.join(broken)}", log)
        if missing := [name for name in passed if after.get(name, SKIPPED) == SKIPPED]:
            raise CouldNotRun(f"tests no longer run: {', '.join(missing)}")
        others = sorted(before.keys() - set(passed))
        note = f"; these don't pass without the change either: {', '.join(others)}" if others else ""
        return f"every test that passed before still passes, also those CI doesn't run ({len(passed)}){note}"

    def starts(self) -> str:
        self._before("start")
        return self.project.start()

    def tests_cover_code(self) -> str:
        files = self.project.files_using(changed(*self._libraries()))
        if not files:
            return "no code of the service uses the changed libraries directly"
        if untested := self.project.untested(files):
            raise NeedsReview(f"uses the changed libraries, but no CI test runs it: {', '.join(untested)}")
        return f"CI tests run the code that uses the changed libraries: {', '.join(f.name for f in files)}"

    def release_age(self) -> str:
        library, version, advisory = self.proposal.library, self.proposal.version, self.before["advisory"]
        is_vulnerable_one = self.project.key(library) == self.project.key(self.finding.package)
        if is_vulnerable_one and version in getattr(advisory, "fixed_versions", ()):
            return f"{advisory.id} names {version} as the fix"
        if self.released is None:
            raise CouldNotRun("the release date is unknown")
        days = (datetime.now(timezone.utc) - self.released).days
        if days < MINIMUM_AGE:
            raise NeedsReview(
                f"released on {self.released:%Y-%m-%d}, less than {MINIMUM_AGE} days ago, so it wasn't built or run"
            )
        return f"released {days} days ago"

    # --- helpers ----------------------------------------------------------

    def _before(self, step: str):
        if isinstance(self.before[step], CouldNotRun):
            raise self.before[step]
        return self.before[step]

    def _libraries(self) -> tuple[dict, dict]:
        if self.libraries is None:
            raise CouldNotRun("the library list is missing")
        return self.libraries

    def _write(self, file: Path, text: str) -> None:
        old = self.changes[file][0] if file in self.changes else _read(file)
        self.changes[file] = old, text
        file.write_bytes(text.encode())


def _read(file: Path) -> str:
    return file.read_bytes().decode()  # unlike read_text(), keeps Windows line ends
