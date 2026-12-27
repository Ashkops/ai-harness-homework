# Patch harness

An LLM proposes fixes for vulnerable dependencies. The harness tries each proposal in a throwaway
copy of the repository and decides whether to accept it, send it for review or reject it. The rules
are in [`DESIGN.md`](../DESIGN.md).

## Run it

You need git, Maven, the versions of Java and Python that CI uses (17 and 3.11), and access to Maven
Central, PyPI and `api.osv.dev` (public advisories). If the advisories can't be reached, nothing is
accepted.

**Run it in a container.** It builds and starts code from the repository, from new library versions
and from the LLM. If a proposed version is less than 7 days old, the harness doesn't build or run it
and sends it to review, unless an advisory names it as the fix.

In the top folder of the repository:

```bash
python -m harness --agent simulated
```

This needs no API key. It replays prepared answers for the three current findings. To let Claude
propose the fixes:

```bash
pip install -r harness/requirements.txt
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
python -m harness --agent claude
```

Each proposal is one paid API request. Claude gets the finding, the public advisory, the `pom.xml`
or lock file, the source files that use the library and, after a reject, the reason with the end of
the log. The model is Claude Opus 5.6, which needs 30-day data retention. If a safety check declines
a request, another Claude model answers it.

| Option | Default |
|---|---|
| `--repo` | The current folder. It can be any git repository. |
| `--findings` | `findings/findings.json` in that repository |
| `--retries` | 2 new proposals after a reject |

The harness works on the last commit and ignores changes that aren't committed.

## Results

- The report with every decision and its reasons is printed and saved as
  `harness/runs/<time>/report.md`.
- Next to it is the evidence for each proposal: `proposal.json`, `change.diff`, `checks.json` and,
  if something failed, `log.txt`.
- An accepted fix is a commit on the local branch `patch-harness/<finding>-<version>`, and
  `checks.json` has its ID. The files you have checked out are never changed.

## What is stubbed

- **The simulated agent.** Its answers in `simulated.json` were written in advance with Claude Code,
  not recorded from a real LLM call. Everything after that is real: the builds, the tests, the
  advisories and the decisions.
- **GitHub.** Nothing is pushed or merged, and there's no pull request or approval account. So
  condition 5 for auto-merge in `CONTRIBUTING.md` (the update bot created the PR) isn't checked.
- **CI.** The harness runs the service's tests itself, with `mvn package` or `pytest`. It doesn't
  read the CI configuration.
- **Isolation.** All builds run on the machine where you start the harness. They don't get your API
  key, but they can read files there.

It also has these limits:

- It knows Maven projects with one module and Python projects with pinned versions
  (`requirements.lock` or `requirements.txt`).
- It can start services that take their port from `SERVER_PORT`, like Spring Boot. If it can't start
  a service, the proposal goes to review.
- It only notices code that uses a library directly, not through another library.

## Tests

```bash
pip install pytest -r harness/requirements.txt
python -m pytest harness
```

Two of the tests do real builds, so they need Maven and network access.
