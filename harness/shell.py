"""Runs build tools, and defines the two ways that can go wrong."""

import os
import signal
import subprocess
from pathlib import Path

# Builds run code from the repository and from the LLM. They only get these
# variables, so API credentials in the harness's environment aren't passed on.
PASSED_ON = ("PATH", "HOME", "LANG", "LC_ALL", "JAVA_HOME", "TMPDIR")


class Broken(Exception):
    """The proposal breaks something, so it's rejected."""

    def __init__(self, reason: str, log: str = ""):
        super().__init__(reason)
        self.log = log


class CouldNotRun(Exception):
    """There's no answer, so the proposal goes to review."""


def environment(**extra: str) -> dict[str, str]:
    return {name: os.environ[name] for name in PASSED_ON if name in os.environ} | extra


def run(command: list, cwd: Path, timeout: int = 600) -> tuple[int, str]:
    """Returns the exit code and the output."""
    try:
        process = subprocess.Popen(
            command, cwd=cwd, env=environment(), text=True, errors="replace", start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
    except FileNotFoundError:
        raise CouldNotRun(f"{Path(command[0]).name} isn't installed") from None
    with process:
        try:
            output, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            raise CouldNotRun(f"{Path(command[0]).name} took longer than {timeout} seconds") from None
        finally:
            stop(process)
    return process.returncode, output


def stop(process: subprocess.Popen) -> None:
    """Stops a process and everything it started."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def tail(text: str, lines: int = 40) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])
