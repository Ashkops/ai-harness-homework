"""The data that moves through the harness."""

from dataclasses import dataclass, field, fields


@dataclass(frozen=True)
class Finding:
    id: str
    cve: str
    severity: str
    service: str
    package: str
    installed_version: str
    path: str | None = None
    fixed_version: str | None = None
    notes: str | None = None

    @classmethod
    def from_dict(cls, data: dict) -> "Finding":
        return cls(**{f.name: data[f.name] for f in fields(cls) if f.name in data})


@dataclass(frozen=True)
class Edit:
    """A code change: `find` must occur exactly once in the file."""

    path: str
    find: str
    replace: str


@dataclass(frozen=True)
class Proposal:
    """The form the agent fills in. It's the only thing the agent can do."""

    library: str
    version: str | None  # None: the agent found no fix
    reason: str
    edits: tuple[Edit, ...] = ()

    @classmethod
    def from_dict(cls, data: dict) -> "Proposal":
        edits = tuple(Edit(**edit) for edit in data["edits"])
        return cls(data["library"], data["version"], data["reason"], edits)


@dataclass(frozen=True)
class Check:
    name: str
    outcome: str  # "pass", "review" or "reject"
    detail: str
    log: str = ""


@dataclass
class Attempt:
    """What happened to one proposal."""

    proposal: Proposal
    checks: list[Check]
    changes: dict[str, tuple[str, str]]  # file -> old and new text
    decision: str  # "accept", "review" or "reject"
    reasons: list[str]
    commit: str | None = None  # the accepted fix on its local branch

    @property
    def log(self) -> str:
        return "\n\n".join(check.log for check in self.checks if check.log)


@dataclass
class Result:
    """What happened to one finding. The last attempt counts."""

    finding: Finding
    notes: list[str] = field(default_factory=list)
    attempts: list[Attempt] = field(default_factory=list)

    @property
    def decision(self) -> str:
        return self.attempts[-1].decision if self.attempts else "review"
