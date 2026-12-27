"""Looks up vulnerabilities in the public OSV database (https://osv.dev)."""

import json
from dataclasses import dataclass

from . import web

URL = "https://api.osv.dev/v1/query"


@dataclass(frozen=True)
class Advisory:
    id: str
    summary: str
    fixed_versions: tuple[str, ...]


def find(ecosystem: str, package: str, version: str, cve: str) -> Advisory | None:
    """Returns the advisory if this version of the package has this CVE."""
    query = {"package": {"ecosystem": ecosystem, "name": package}, "version": version}
    matches = []
    while True:
        answer = web.fetch(URL, query)
        page = json.loads(answer[0]) if answer else {}
        matches += [v for v in page.get("vulns", ()) if cve in (v["id"], *v.get("aliases", ()))]
        if not page.get("next_page_token"):
            break
        query["page_token"] = page["next_page_token"]
    if not matches:
        return None

    fixed = {
        event["fixed"]
        for match in matches
        for affected in match.get("affected", ())
        if affected.get("package", {}).get("name", "").lower() == package.lower()
        for versions in affected.get("ranges", ())
        if versions.get("type") == "ECOSYSTEM"
        for event in versions.get("events", ())
        if "fixed" in event
    }
    summary = next((m["summary"] for m in matches if m.get("summary")), "")
    return Advisory(matches[0]["id"], summary, tuple(sorted(fixed)))
