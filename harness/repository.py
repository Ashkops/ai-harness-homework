"""The git repository: throwaway copies, and local branches for accepted fixes."""

import shutil
import subprocess
import tempfile
from pathlib import Path

from .maven import MavenProject
from .pypi import PipProject
from .shell import CouldNotRun, environment

HARNESS = {
    f"GIT_{role}_{field}": value
    for role in ("AUTHOR", "COMMITTER")
    for field, value in (("NAME", "patch-harness"), ("EMAIL", "patch-harness@localhost"))
}


class Repository:
    """Never touches the files that are checked out."""

    def __init__(self, path: Path):
        self.path = path
        try:
            self.path = Path(self._git("rev-parse", "--show-toplevel"))
            self.commit = self._git("rev-parse", "HEAD")
        except subprocess.CalledProcessError:
            raise SystemExit(f"{path} isn't a git repository with a commit") from None

    def copy_to(self, folder: Path) -> Path:
        """Copies the last commit, without the git history."""
        archive = folder.with_name(folder.name + ".tar")
        folder.parent.mkdir(parents=True, exist_ok=True)
        self._git("archive", "--format=tar", "-o", archive, self.commit)
        shutil.unpack_archive(archive, folder)
        archive.unlink()
        return folder

    def save_on_branch(self, branch: str, files: dict[str, str], message: str) -> str | None:
        """Commits the files to a new local branch. Returns the commit ID, or None if the branch already exists."""
        if self._git("for-each-ref", f"refs/heads/{branch}"):
            return None
        with tempfile.TemporaryDirectory() as folder:
            index = {"GIT_INDEX_FILE": f"{folder}/index"}
            self._git("read-tree", self.commit, env=index)
            for file, text in files.items():
                mode = self._git("ls-files", "--stage", "--", file, env=index).split()[0]
                blob = self._git("hash-object", "-w", "--stdin", "--path", file, input=text)
                self._git("update-index", "--cacheinfo", f"{mode},{blob},{file}", env=index)
            tree = self._git("write-tree", env=index)
        commit = self._git("commit-tree", tree, "-p", self.commit, "-m", message, env=HARNESS)
        self._git("branch", branch, commit)
        return commit

    def _git(self, *arguments, env: dict | None = None, input: str | None = None) -> str:
        done = subprocess.run(
            ["git", "-C", self.path, *arguments], env=environment(**(env or {})), check=True,
            input=None if input is None else input.encode(), stdout=subprocess.PIPE,
        )
        return done.stdout.decode().strip()


def find_project(root: Path, service: str) -> MavenProject | PipProject:
    """Finds the service by its folder name. Without such a folder, the whole repository is the service."""
    folders = [f for f in sorted(root.rglob("*")) if f.name == service and f.is_dir()] or [root]
    for folder in folders:
        for kind in (MavenProject, PipProject):
            for manifest in kind.manifests:
                if (folder / manifest).is_file():
                    return kind(folder / manifest)
    raise CouldNotRun(f"found no Maven or pip project for {service}")
