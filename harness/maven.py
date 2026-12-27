"""Maven projects: change versions, list libraries, build, test and start."""

import re
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path, PurePosixPath

from . import junit, web
from .shell import Broken, CouldNotRun, environment, run, stop, tail
from .versions import numbers

CENTRAL = "https://repo.maven.apache.org/maven2"
JACOCO = "org.jacoco:jacoco-maven-plugin:0.8.13"
TEST_ANNOTATION = re.compile(r"@(Test|ParameterizedTest|RepeatedTest|TestFactory)\b")


class MavenProject:
    ecosystem = "Maven"
    manifests = ("pom.xml",)
    name_format = re.compile(r"[\w.-]+:[\w.-]+", re.ASCII)
    editable = "existing .java files under src/main/java"

    def __init__(self, manifest: Path):
        self.manifest = manifest
        self.root = manifest.parent
        self.reports = self.root / "target/surefire-reports"
        self._jars: dict[str, Path] = {}

    @staticmethod
    def key(library: str) -> str:
        return library

    # --- versions ---------------------------------------------------------

    def released(self, library: str, version: str) -> datetime | None:
        """When this version was published, or None if it doesn't exist."""
        group, artifact = library.split(":")
        path = f"{group.replace('.', '/')}/{artifact}/{version}/{artifact}-{version}.pom"
        answer = web.fetch(f"{CENTRAL}/{path}")
        return parsedate_to_datetime(answer[1]["Last-Modified"]) if answer else None

    def newer_versions(self, library: str, than: str) -> list[str]:
        group, artifact = library.split(":")
        answer = web.fetch(f"{CENTRAL}/{group.replace('.', '/')}/{artifact}/maven-metadata.xml")
        found = [v.text for v in ET.fromstring(answer[0]).iter("version")] if answer else []
        return [v for v in found if numbers(v) > numbers(than)]

    @staticmethod
    def set_version(pom: str, library: str, version: str) -> tuple[str, str | None]:
        """Returns the changed pom.xml and the previous version.

        If the version is managed elsewhere, such as in a parent, this adds an
        entry that overrides it. There's no previous version then.
        """
        visible = _blank(pom, r"<!--.*?-->|<exclusions>.*?</exclusions>")
        for block in re.finditer(r"<(parent|dependency)>.*?</\1>", visible, re.S):
            current = re.search(r"<version>\s*([^<\s]+)\s*</version>", block[0])
            if _coordinates(block[0]) != library or current is None:
                continue
            start, end = (block.start() + position for position in current.span(1))
            if variable := re.fullmatch(r"\$\{(.+)\}", current[1]):
                name = re.escape(variable[1])
                value = re.search(rf"<{name}>\s*([^<\s]+)\s*</{name}>", visible)
                if value is None:
                    raise Broken(f"can't change {library}: its version is ${{{variable[1]}}}, which pom.xml doesn't set")
                start, end = value.span(1)
            return pom[:start] + version + pom[end:], pom[start:end]

        group, artifact = library.split(":")
        entry = (
            f"      <dependency>\n        <groupId>{group}</groupId>\n"
            f"        <artifactId>{artifact}</artifactId>\n"
            f"        <version>{version}</version>\n      </dependency>\n"
        )
        managed = re.search(r"<dependencyManagement>\s*<dependencies>[ \t]*\r?\n?", visible)
        if managed:
            position = managed.end()
        else:
            position = visible.rindex("</project>")
            entry = f"  <dependencyManagement>\n    <dependencies>\n{entry}    </dependencies>\n  </dependencyManagement>\n"
        if "\r\n" in pom:
            entry = entry.replace("\n", "\r\n")
        return pom[:position] + entry + pom[position:], None

    def libraries(self) -> dict[str, str]:
        """Every library the service ends up with, including indirect ones."""
        listing = self.root / "target/harness-libraries.txt"
        code, output = self._maven(
            "dependency:list", f"-DoutputFile={listing}", "-DoutputAbsoluteArtifactFilename=true"
        )
        if code:
            raise Broken("Maven can't resolve the libraries", tail(output))
        found = {}
        for line in listing.read_text().splitlines():
            line = re.sub(r"\x1b\[[0-9;]*m", "", line).split(" -- ")[0].strip()
            name, separator, jar = line.partition(":/")
            parts = name.split(":")
            if not separator or len(parts) < 5:
                continue
            library = ":".join(parts[:2] + parts[3:-2])
            found[library] = parts[-2]
            self._jars[library] = Path("/" + jar)
        return found

    # --- build, test, start -----------------------------------------------

    def ci_tests(self) -> dict[str, str | None]:
        """Builds the service and runs its tests as CI does, measuring coverage."""
        code, output = self._maven(f"{JACOCO}:prepare-agent", "package", f"{JACOCO}:report")
        results = self._results()
        if failed := junit.failed(results):
            raise Broken(f"CI tests fail: {', '.join(failed)}", tail(output))
        if code:
            raise Broken("the build fails", tail(output))
        return results

    def every_test(self) -> dict[str, str | None]:
        """Runs all tests, also those excluded in pom.xml or marked @Disabled."""
        folder = self.root / "src/test/java"
        sources = folder.rglob("*.java")
        classes = sorted(f.stem for f in sources if TEST_ANNOTATION.search(f.read_text(errors="replace")))
        if not classes:
            return {}
        shutil.rmtree(self.reports, ignore_errors=True)
        code, output = self._maven(
            "surefire:test", f"-Dtest={','.join(classes)}", "-Dmaven.test.failure.ignore=true",
            "-Djunit.jupiter.conditions.deactivate=org.junit.*DisabledCondition",
        )
        results = self._results()
        if code or not results:
            raise CouldNotRun("the switched-off tests don't run")
        ran = {f.stem.removeprefix("TEST-").split(".")[-1] for f in self.reports.glob("TEST-*.xml")}
        return results | {name: junit.SKIPPED for name in classes if name not in ran}

    def start(self) -> str:
        """Starts the built service and waits until it answers HTTP."""
        jar = next((j for j in sorted((self.root / "target").glob("*.jar")) if _runnable(j)), None)
        if jar is None:
            return "nothing to start"
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        log = self.root / "target/harness-start.log"
        with log.open("w") as output:
            process = subprocess.Popen(
                # Its temporary files go into the throwaway copy, because it's stopped without cleaning up.
                ["java", f"-Djava.io.tmpdir={self.root / 'target'}", "-jar", jar], cwd=self.root,
                env=environment(SERVER_PORT=str(port)), stdin=subprocess.DEVNULL, stdout=output,
                stderr=subprocess.STDOUT, start_new_session=True,
            )
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    if process.returncode == 0:
                        return "ran and finished without an error"
                    raise Broken("the service doesn't start", tail(log.read_text(errors="replace")))
                if _answers(port):
                    return "started and answered HTTP"
                time.sleep(0.3)
            raise CouldNotRun("the service didn't answer HTTP within 60 seconds")
        finally:
            stop(process)
            process.wait()

    # --- code that uses a library -----------------------------------------

    def files_using(self, libraries: set[str]) -> list[Path]:
        packages = set()
        for library in libraries & self._jars.keys():
            if self._jars[library].is_file():
                with zipfile.ZipFile(self._jars[library]) as jar:
                    names = (PurePosixPath(n) for n in jar.namelist() if n.endswith(".class"))
                    packages |= {".".join(n.parent.parts) for n in names if "META-INF" not in n.parts}
        packages.discard("")
        if not packages:
            return []
        used = re.compile(rf"\b(?:{'|'.join(map(re.escape, sorted(packages)))})\.(?:\*|[A-Z])")
        sources = (self.root / "src/main/java").rglob("*.java")
        comments = r"/\*.*?\*/|//[^\n]*"
        return sorted(f for f in sources if used.search(_blank(f.read_text(errors="replace"), comments)))

    def untested(self, files: list[Path]) -> list[str]:
        """Methods in these files that no CI test runs."""
        report = self.root / "target/site/jacoco/jacoco.xml"
        if not report.is_file():
            return [f.stem for f in files]  # no test ran at all
        wanted = {f.relative_to(self.root / "src/main/java").as_posix() for f in files}
        found, seen = [], set()
        for package in ET.fromstring(_blank(report.read_text(), r"<!DOCTYPE[^>]*>")).iter("package"):
            for cls in package.iter("class"):
                file = f"{package.get('name')}/{cls.get('sourcefilename')}"
                if file not in wanted:
                    continue
                seen.add(file)
                for method in cls.iter("method"):
                    counter = next(c for c in method.iter("counter") if c.get("type") == "METHOD")
                    if counter.get("covered") == "0":
                        found.append(f"{cls.get('name').split('/')[-1]}.{method.get('name')}")
        # Constructors and lambdas are only worth naming if no other method is listed.
        found = [name for name in found if "<" not in name and "lambda$" not in name] or found
        return found + sorted(wanted - seen)

    @staticmethod
    def is_editable(path: PurePosixPath) -> bool:
        return path.parts[:3] == ("src", "main", "java") and path.suffix == ".java"

    # --- helpers ----------------------------------------------------------

    def _maven(self, *arguments: str) -> tuple[int, str]:
        return run(["mvn", "-B", "-ntp", *arguments], self.root)

    def _results(self) -> dict[str, str | None]:
        return junit.read(sorted(self.reports.glob("TEST-*.xml")))


def _blank(text: str, pattern: str) -> str:
    """Replaces matches with spaces, so that positions in the text stay the same."""
    return re.sub(pattern, lambda m: " " * len(m[0]), text, flags=re.S)


def _coordinates(block: str) -> str:
    group = re.search(r"<groupId>\s*([^<\s]+)", block)
    artifact = re.search(r"<artifactId>\s*([^<\s]+)", block)
    return f"{group[1]}:{artifact[1]}" if group and artifact else ""


def _runnable(jar: Path) -> bool:
    with zipfile.ZipFile(jar) as archive:
        try:
            return b"Main-Class:" in archive.read("META-INF/MANIFEST.MF")
        except KeyError:
            return False


def _answers(port: int) -> bool:
    try:
        direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        direct.open(f"http://127.0.0.1:{port}/", timeout=2).close()
        return True
    except urllib.error.HTTPError as error:
        return error.code < 500  # 404 still means that the service is up
    except OSError:
        return False
