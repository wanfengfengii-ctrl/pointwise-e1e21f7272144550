"""Loopback HTTP transport used by the two independent reading desks.

Only the standard library is used.  Proxies are bypassed explicitly because
the desks always talk to each other on ``127.0.0.1`` and the ambient proxy
configuration must not intercept loopback handoff traffic.
"""

import json
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


HANDOFF_PATH = '/internal/reading-handoff'
REQUEST_TIMEOUT_SECONDS = 3.0

_opener = build_opener(ProxyHandler({}))


def _url(base_url: str, path: str) -> str:
    return base_url.rstrip('/') + path


def post_json(base_url: str, path: str, payload: dict,
              timeout: float = REQUEST_TIMEOUT_SECONDS) -> tuple[int, dict | None]:
    data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    request = Request(_url(base_url, path), data=data, method='POST',
                      headers={'Content-Type': 'application/json; charset=utf-8'})
    try:
        with _opener.open(request, timeout=timeout) as response:
            raw = response.read()
            status = response.status
    except HTTPError as error:
        raw = error.read()
        status = error.code
    except (OSError, HTTPException, URLError):
        return 0, None
    try:
        return status, json.loads(raw.decode('utf-8')) if raw else None
    except (ValueError, UnicodeDecodeError):
        return status, None


def get_json(base_url: str, path: str,
             timeout: float = REQUEST_TIMEOUT_SECONDS) -> tuple[int, dict | None]:
    request = Request(_url(base_url, path), method='GET')
    try:
        with _opener.open(request, timeout=timeout) as response:
            raw = response.read()
            status = response.status
    except HTTPError as error:
        raw = error.read()
        status = error.code
    except (OSError, HTTPException, URLError):
        return 0, None
    try:
        return status, json.loads(raw.decode('utf-8')) if raw else None
    except (ValueError, UnicodeDecodeError):
        return status, None
