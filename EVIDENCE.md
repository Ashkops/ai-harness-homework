# Evidence for auditors

Every fixed vulnerability gets one signed JSON file. It proves when the vulnerability was fixed in
production, that the old version is no longer running, and that the fix went through the gates.

Every fact comes straight from the system that knows it, never from a person or the LLM. The commit
links the gates to the build, and the fingerprint (hash) of the built app links the build to
production.

| The auditor asks | Proof | Comes from |
|---|---|---|
| Was it fixed in production on that date? | Library lists of the old and new build, and the time the last old instance stopped (not the merge date) | Build and deployment |
| Is the old version gone? | A list of everything running in production with 0 vulnerable instances, repeated daily in case of a rollback | Production itself |
| Did it pass the gates? | The harness decision with all checks, the CI run, and who or which rule approved it | Harness, CI, GitHub |
| Can I trust this file? | A signature, storage nobody can change, and commands to check it yourself | Signing and storage |

## Example

This example is made up, because we don't deploy anything. Only the harness part exists today: the
harness saves its decision and all checks for every proposal. The hashes are shortened.

```json
{
  "claim": "CVE-2025-XXXX was fixed in production on 2025-06-12",
  "created": "2025-06-13T08:00:00Z",
  "service": "example-service",
  "vulnerability": {
    "id": "CVE-2025-XXXX",
    "library": "example-library",
    "vulnerable_versions": "before 2.4.1",
    "source": "public advisory",
    "record": "advisory.json"
  },
  "old_build": {
    "fingerprint": "sha256:4be1…07",
    "library_version": "2.4.0",
    "source": "build system",
    "record": "libraries-old.json"
  },
  "new_build": {
    "commit": "81f0…2e",
    "fingerprint": "sha256:c93a…5d",
    "library_version": "2.4.1",
    "source": "build system",
    "record": "libraries-new.json"
  },
  "gates": {
    "commit": "81f0…2e",
    "harness": {
      "decision": "accept",
      "checks_passed": [
        "version exists", "allowed files", "only version numbers change", "release age",
        "library list", "fixes the vulnerability", "build and tests", "switched-off tests",
        "starts", "tests cover the code"
      ],
      "source": "harness",
      "record": "harness-checks.json"
    },
    "ci": {
      "result": "passed",
      "source": "CI",
      "record": "ci-run.json"
    },
    "approval": {
      "approved_by": "approval account",
      "rule": "auto-merge, all five conditions in CONTRIBUTING.md",
      "branch_protection_bypassed": false,
      "merged": "2025-06-12T09:31:05Z",
      "source": "GitHub",
      "record": "approval.json"
    }
  },
  "deployment": {
    "fingerprint": "sha256:c93a…5d",
    "started": "2025-06-12T14:05:41Z",
    "last_old_instance_stopped": "2025-06-12T14:32:10Z",
    "source": "deployment system",
    "record": "deployment.json"
  },
  "running_in_production": [
    {
      "time": "2025-06-12T14:35:00Z",
      "locations": {"checked": 3, "total": 3},
      "instances": {
        "total": 40, "new_build": 12, "old_build": 0, "vulnerable_library": 0, "no_library_list": 0
      },
      "source": "production",
      "record": "production-2025-06-12.json"
    },
    {
      "time": "2025-06-13T06:00:00Z",
      "locations": {"checked": 3, "total": 3},
      "instances": {
        "total": 41, "new_build": 12, "old_build": 0, "vulnerable_library": 0, "no_library_list": 0
      },
      "source": "production",
      "record": "production-2025-06-13.json"
    }
  ],
  "records": {
    "advisory.json": "a17e…90",
    "libraries-old.json": "5d02…b4",
    "libraries-new.json": "e8c6…1f",
    "harness-checks.json": "07b9…63",
    "ci-run.json": "92fd…a8",
    "approval.json": "3c45…de",
    "deployment.json": "b60a…72",
    "production-2025-06-12.json": "f1d8…0c",
    "production-2025-06-13.json": "68e3…95"
  }
}
```

- The date in `claim` is the day the last old instance stopped.
- `no_library_list` has to be 0 too, because nobody knows what's inside those instances.
- If a person approved the fix, `approved_by` names them and `rule` says "human review".
- `records` are the original exports from each system. Their hashes are in the signed file, so the
  signature protects them too.

## Check it yourself

Get `signer.pub` from the security team, not from the same place as the evidence.

```bash
# Nobody changed the evidence file after it was signed
openssl dgst -sha256 -verify signer.pub -signature evidence.json.sig evidence.json

# The records are the ones that were signed
jq -r '.records | to_entries[] | "\(.value)  \(.key)"' evidence.json | sha256sum --check

# The new build has the fixed version (the library lists are CycloneDX files)
jq -r '.components[] | select(.name == "example-library") | .version' libraries-new.json
```
