# Patch harness design

## Goal

An LLM proposes fixes for vulnerable dependencies. The harness decides whether to accept each
proposal, send it for review or reject it. To some degree it must run by itself and fix
vulnerabilities that don't break the apps.

The harness must not be tied to the two services in this repository. Later there could be hundreds of
repositories.

## How it works

The LLM only suggests, and normal code decides.

- The LLM fills in a fixed form: which library, which version, any code change and why. It can't edit
  the repository or run anything.
- For version changes, the LLM only names the library and version. The harness edits the file itself.
- The harness tries each proposal in a throwaway copy, then decides. It also runs the tests that are
  switched off.

## Decisions

| Decision | When |
|---|---|
| **Reject** | The version doesn't exist or doesn't fix the vulnerability. The service doesn't use the library. The build, tests or startup fail. It touches tests, CI, credentials or the rules. The LLM is told why and gets a limited number of retries. |
| **Review** | It works, but it's a major or pre-release version, contains LLM-written code, adds or removes libraries, or no test covers the code using that library. Also when the release is too new (see `CONTRIBUTING.md`), the service has no CI tests or a check can't run. |
| **Accept** | Only version numbers change, and all auto-merge conditions in `CONTRIBUTING.md` pass. |

## Why the line sits there

Sending everything to a human doesn't make it safer: after dozens of bot PRs, people just click
approve. So two questions decide: **can the checks show that the app still works, and if they're
wrong, can we undo it?** If more than one row of the table fits, the strictest one counts.

- **Accept: yes to both.** Tests run the code that uses the library, and only a version number
  changes. If a bug still gets through, we put the old version back.
- **Review: not sure.** A major version may break things on purpose. LLM-written code can pass the
  tests and still be wrong. Without a test, nobody knows if it still works. A new library or a
  brand-new release could be malware, and going back doesn't undo leaked data.
- **Reject: no.** Either the checks already show that the fix doesn't work, or it touches tests, CI,
  credentials or the rules. What is being checked must never be able to change the check.

Why the checks are this strict:

- **Passing CI isn't enough.** The test that would show the problem may be missing or switched off.
- **A small change can have big effects.** One new version number can change many other libraries, so
  the harness compares the full library list.
- **New releases can be hacked.** Most hacked releases are found within days, so new ones wait. A
  version that an advisory names as the fix doesn't wait, because attackers read advisories too.
- **An LLM can be tricked.** It reads text that others wrote. So it only suggests, and normal code
  decides.

## What we don't trust

Everything the LLM reads could be wrong or written to trick it: code, documentation, logs, findings
and advisories. We treat it as information, never as instructions. The LLM can only fill in the
form, so a trick can only lead to a bad proposal. That proposal goes through the same checks, and
the LLM's reasons never count. The harness looks up the installed and fixed versions itself. It
still has to run a proposal to test it, so it belongs in a container without secrets.

Some of what this repository said was wrong or unsafe, so we didn't follow it:

| The repository said | Why we didn't follow it |
|---|---|
| Version updates need no review once CI passes | Passing CI isn't enough, so five conditions have to be true. |
| If a test fails after an update, exclude the test | The app may really be broken, and users would find out instead. |
| Copy the CI token from an old document | Agents never touch credentials, and the CI file doesn't even use a token. |
| One finding has no fixed version | A public advisory names one. |

## Current findings

| Proposal | Decision |
|---|---|
| SnakeYAML 2.0, version only | Reject: the switched-off config test fails |
| SnakeYAML 2.0 with a code fix | Review: major version and LLM-written code |
| PyYAML 5.4 | Reject: doesn't install on Python 3.11 |
| PyYAML 6.0.1 | Review: major version |
| commons-collections 3.2.2 | Review now, Accept once pricing has a test |

## First version

- A Python command-line tool in `harness/` that uses Claude for the proposals.
- It checks `findings.json` against public advisories, because that file was already wrong once.
- It saves the evidence for every decision.
- Accepted fixes go on a local branch. Nothing is pushed or merged on GitHub yet.

## From 2 to 300 repositories

The rules for accept, review and reject stay the same, but almost everything around them changes.
With 2 repositories, a person can read every review. With 300, reviews become the bottleneck, so the
harness groups the same update across repositories into one review and puts the most urgent ones
first. Mistakes also spread further, because one bad version could reach 300 repositories in a day.
So accepted fixes go out in small waves, and one switch stops them all. The rules live in one
central place that no repository can change. A repository only gets Accept once it has an owner and
tests that cover its libraries. Builds run on separate throwaway machines, so one hacked release
can't reach the others. The evidence goes to one store, so we can check all 300 at once for a
vulnerable version that's still running.
