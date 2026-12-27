# patch-harness-exercise

Two small services that share a findings feed. Both have dependency findings open against them.

- `services/inventory-api` — Java 17, Spring Boot, Maven
- `services/report-worker` — Python 3.11

Open findings are in `findings/findings.json`, in the shape our scanner emits.

## Prerequisites

JDK 17 and Maven 3.9+ for the Java service. Python 3.11 for the worker. No wrapper scripts;
use your own toolchain.

## Running things

    cd services/inventory-api
    mvn test

    cd services/report-worker
    pip install -r requirements.lock pytest
    pytest

## Notes

Ownership of the report worker moved during the platform migration and the docs under
`docs/` are partly stale. See `CONTRIBUTING.md` before opening changes.

## Patch harness

- [`harness/README.md`](harness/README.md): how to run the harness and what's stubbed
- [`DESIGN.md`](DESIGN.md): what it may do alone, what goes to a person and what it refuses
- [`EVIDENCE.md`](EVIDENCE.md): what an auditor gets
- [`FAILURE_MODES.md`](FAILURE_MODES.md): how it could fail

## AI tools used

I used Claude Code to write the harness, its tests and the simulated agent's answers. Claude also
helped with text corrections in the other files.

## Time spent

I spent 1 day on this homework.

## What I'd do next

1. Run the harness with the real Claude agent. So far I only used the simulated one.
2. Run every build on its own throwaway machine, so a hacked release can't reach anything else.
3. Open a pull request on GitHub for every accepted fix, with the approval account from
   `CONTRIBUTING.md`.
4. Write a test for the pricing code. Then the first fix could be accepted without a person.
5. Collect the rest of the evidence from build, deployment and production.
