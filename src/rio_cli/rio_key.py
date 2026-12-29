"""Signing in with a Rio Key, for a Rio Web that doesn't take API keys yet.

Delete this file once no server needs it, along with what uses ``Key.old`` and ``set-rio-key``.
"""

from __future__ import annotations

import json
from collections.abc import Generator
from typing import TYPE_CHECKING

import httpx

if TYPE_CHECKING:
    from pyrio.web import RioClient

STAND_IN = "rio-key"
"""What pyrio is given for an API key, so that it doesn't ask for one. It's never sent."""


class RioKeySignIn(httpx.Auth):
    """Moves the sign-in from the header, where API keys go, to the body, where Rio Keys do."""

    requires_request_body = True

    def __init__(self, key: str) -> None:
        self._key = key

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        if request.headers.get("Authorization") != f"ApiKey {STAND_IN}":
            # Signed in with a password.
            yield request
            return
        del request.headers["Authorization"]
        if request.method != "POST" or request.url.path.endswith("/login/"):
            # A GET would need it in the address, which servers log, and Rio Web's don't ask for
            # one. Signing in with a password has no use for it.
            yield request
            return
        submitting = request.url.path.endswith("/manual_submit_game/")
        body = json.loads(request.content or b"{}")
        body["submitter_rio_key" if submitting else "rio_key"] = self._key
        headers = [(k, v) for k, v in request.headers.items() if k != "content-length"]
        yield httpx.Request(
            "POST", request.url, headers=headers, json=body, extensions=request.extensions
        )


def client(key: str, server: str) -> RioClient:
    from pyrio.web import RioClient

    http = httpx.Client(auth=RioKeySignIn(key), timeout=30, trust_env=False)
    return RioClient(api_key=STAND_IN, base_url=server, http_client=http)


def set_group(rio: RioClient, user: str, group: str, *, member: bool) -> None:
    """pyrio only does this signed in with a password, which older servers don't take for it."""
    path = "/user_group/add_user" if member else "/user_group/remove_user"
    rio.request_json("POST", path, json={"username": user, "group_name": group})
