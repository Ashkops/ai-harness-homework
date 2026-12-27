"""Small HTTP helper for the package registries and the advisory database."""

import json
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from .shell import CouldNotRun


def fetch(url: str, body: dict | None = None):
    """Returns (content, headers), or None if the server answers 404."""
    data = None if body is None else json.dumps(body).encode()
    headers = {"User-Agent": "patch-harness", "Content-Type": "application/json"}
    host = urlsplit(url).hostname
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=20) as answer:
            return answer.read(), answer.headers
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise CouldNotRun(f"{host} answered with error {error.code}") from None
    except OSError:
        raise CouldNotRun(f"can't reach {host}") from None
