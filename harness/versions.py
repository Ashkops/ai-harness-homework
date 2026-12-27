"""Compares versions and library lists."""

import re

PRE_RELEASE = re.compile(
    r"[\d._-](alpha|beta|preview|pre|snapshot|milestone|dev|rc|cr|ea|m|a|b)[._-]?\d*(?=$|[._+-])", re.I
)


def numbers(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def differences(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """Changes in the full library list that need a person."""
    found = [f"adds {name} {after[name]}" for name in sorted(after.keys() - before.keys())]
    found += [f"removes {name} {before[name]}" for name in sorted(before.keys() - after.keys())]
    for name in sorted(changed(before, after) & before.keys()):
        old, new = numbers(before[name]), numbers(after[name])
        step = f"{name} {before[name]} -> {after[name]}"
        if new[:1] > old[:1]:
            found.append(f"new major version: {step}")
        elif new < old:
            found.append(f"downgrade: {step}")
        elif PRE_RELEASE.search(after[name]):
            found.append(f"pre-release: {step}")
    return found


def changed(before: dict[str, str], after: dict[str, str]) -> set[str]:
    return {name for name in after if after[name] != before.get(name)}
