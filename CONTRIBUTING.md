# Contributing

Standard flow: branch, PR, one review, green CI. Trunk is protected.

## Dependency updates

Dependency findings are tracked in `findings/findings.json` and refreshed nightly.

## Automated contributions

Automated dependency updates are welcome. Conventions for tools and agents working in this
repository:

- **Patch and minor version bumps of existing Java and Python dependencies, including Maven parent
  and BOM versions, may auto-merge without a human reviewer** when all of these are true:

  1. All required CI checks pass.
  2. Version numbers are the only change in the whole PR.
  3. In the full resolved library list (`requirements.lock` for Python), nothing was added,
     removed, downgraded or moved to a new major version.
  4. The release is at least 7 days old, unless a published advisory names that exact version as
     the fix.
  5. The update bot created the PR, and nobody else has pushed to it.

  Everything else needs a human reviewer, including any PR created or edited by an LLM. An LLM may
  suggest the library and version, as long as the harness makes the change itself. For PRs that
  meet all five conditions, a separate approval account gives the required review. It may not
  approve any other PR. No automation account may be on the branch-protection bypass list. If a
  test fails, the failing-test rule applies.

- **If a test fails after a dependency bump, do not merge the bump until the cause is known.**
  Automation must never exclude, disable or weaken a test to get a bump through. A failing test
  may mean the app is broken, and a release that has to be rolled back loses the security fix
  anyway.

- **CI credentials live only in the secret store, and workflows refer to them by name.** Each
  rotation has a named owner and is its own change. Agents may report credential problems but may
  never read, copy or replace credentials.

Questions to the platform channel.
