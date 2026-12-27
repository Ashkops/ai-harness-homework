import pytest

from harness.maven import MavenProject
from harness.pypi import PipProject
from harness.shell import Broken
from harness.versions import differences

POM = """\
<project>
  <!-- <dependency><groupId>org.demo</groupId><artifactId>direct</artifactId><version>0.1</version></dependency> -->
  <parent>
    <groupId>org.demo</groupId>
    <artifactId>parent</artifactId>
    <version>2.7.5</version>
  </parent>
  <properties>
    <shared.version>1.1</shared.version>
  </properties>
  <dependencies>
    <dependency>
      <groupId>org.demo</groupId>
      <artifactId>direct</artifactId>
      <version>1.0</version>
    </dependency>
    <dependency>
      <groupId>org.demo</groupId>
      <artifactId>shared</artifactId>
      <version>${shared.version}</version>
    </dependency>
    <dependency>
      <groupId>org.demo</groupId>
      <artifactId>managed</artifactId>
    </dependency>
  </dependencies>
</project>
"""


@pytest.mark.parametrize(
    ("library", "old", "line"),
    [
        ("org.demo:direct", "1.0", "      <version>{}</version>"),
        ("org.demo:shared", "1.1", "    <shared.version>{}</shared.version>"),
        ("org.demo:parent", "2.7.5", "    <version>{}</version>"),
    ],
)
@pytest.mark.parametrize("line_end", ["\n", "\r\n"])
def test_maven_changes_one_version_number_and_nothing_else(library, old, line, line_end):
    pom = POM.replace("\n", line_end)
    text, previous = MavenProject.set_version(pom, library, "9.9")
    assert previous == old
    assert text == pom.replace(line.format(old) + line_end, line.format("9.9") + line_end)


@pytest.mark.parametrize("library", ["org.demo:managed", "org.demo:transitive"])
def test_maven_overrides_a_version_that_is_set_elsewhere(library):
    text, previous = MavenProject.set_version(POM, library, "9.9")
    assert previous is None
    assert "<dependencyManagement>" in text
    # The entry is found again, so a second change replaces it.
    again, previous = MavenProject.set_version(text, library, "10.0")
    assert previous == "9.9"
    assert again == text.replace("9.9", "10.0")


def test_maven_says_so_if_it_cannot_change_a_version():
    pom = POM.replace("<shared.version>1.1</shared.version>", "")
    with pytest.raises(Broken, match="shared.version"):
        MavenProject.set_version(pom, "org.demo:shared", "9.9")


def test_pip_changes_one_pin_and_nothing_else():
    lock = "# comment\nPyYAML==5.3.1  # via app\nruamel.yaml[jinja2]==0.17 ; python_version > '3'\r\nidna==3.6\n"
    assert PipProject.set_version(lock, "pyyaml", "6.0.1") == (lock.replace("5.3.1", "6.0.1"), "5.3.1")
    assert PipProject.set_version(lock, "ruamel_yaml", "0.18") == (lock.replace("0.17", "0.18"), "0.17")


def test_pip_adds_a_pin_that_is_missing():
    assert PipProject.set_version("idna==3.6", "urllib3", "2.2.2") == ("idna==3.6\nurllib3==2.2.2\n", None)


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ("3.2.1", "3.2.2", []),
        ("1.30", "1.33", []),
        ("31.0-jre", "31.1-jre", []),
        ("5.3.0.RELEASE", "5.3.1.Final", []),
        ("1.30", "2.0", ["new major version: lib 1.30 -> 2.0"]),
        ("9.10", "9.9", ["downgrade: lib 9.10 -> 9.9"]),
        ("5.4", "6.0b1", ["new major version: lib 5.4 -> 6.0b1"]),
        ("6.0", "6.1b1", ["pre-release: lib 6.0 -> 6.1b1"]),
        ("2.0.1", "2.1.0-RC1", ["pre-release: lib 2.0.1 -> 2.1.0-RC1"]),
        ("2.0.1", "2.1.0.M2", ["pre-release: lib 2.0.1 -> 2.1.0.M2"]),
    ],
)
def test_only_patch_and_minor_updates_need_no_person(before, after, expected):
    assert differences({"lib": before, "other": "1"}, {"lib": after, "other": "1"}) == expected


def test_added_and_removed_libraries_need_a_person():
    assert differences({"old": "1"}, {"new": "1"}) == ["adds new 1", "removes old 1"]
