"""Sends short text alerts to a phone through ntfy (https://ntfy.sh).

Opt-in. An alert holds a camera name and a time, never a picture or a person's
name. Whoever knows the topic address can read the alerts, so treat it like a
password: it must not show up in errors or logs.
"""

from __future__ import annotations

import asyncio
from typing import Optional

import aiohttp

TIMEOUT_SECONDS = 15


class NotifyError(RuntimeError):
    """The alert did not reach the ntfy server."""


class Notifier:
    def __init__(self, url: str, token: Optional[str] = None) -> None:
        self._url = url
        self._token = token

    async def send(self, title: str, message: str, priority: int) -> None:
        """``priority`` runs from 1 to 5. ``title`` must be plain ASCII."""

        headers = {"Title": title, "Priority": str(priority)}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        timeout = aiohttp.ClientTimeout(total=TIMEOUT_SECONDS)
        try:
            async with aiohttp.ClientSession(timeout=timeout, trust_env=True) as session:
                async with session.post(
                    self._url,
                    data=message.encode(),
                    headers=headers,
                    allow_redirects=False,  # Never hand the token to another host.
                ) as response:
                    status = response.status
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            # The exception text can contain the address, so leave it out.
            raise NotifyError("The phone alert service could not be reached.") from exc
        if status != 200:
            raise NotifyError(f"The phone alert service answered with status {status}.")
