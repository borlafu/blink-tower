"""Describes a clip through Claude Code, signed in with the owner's own plan.

Opt-in: this sends frames to Anthropic. Blink Tower only runs the ``claude``
command that the owner installed and signed in to on this machine. It never asks
for, reads or stores that sign-in, and must not be changed to: Anthropic does not
allow other apps to handle Claude plan credentials.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import tempfile
from typing import Mapping, Sequence

from pydantic import ValidationError

from .scene import SceneReport
from .vision import SYSTEM_PROMPT, VisionFailed, VisionUnavailable

COMMAND = "claude"
TIMEOUT_SECONDS = 180
# Left out of the command's environment. An API key would be billed instead of
# the plan, and the Blink password and phone alert address are not its business.
_WITHHELD = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "BLINK_", "INTEL_NOTIFY_")


def _environment(env: Mapping[str, str]) -> dict[str, str]:
    return {k: v for k, v in env.items() if not k.startswith(_WITHHELD)}


class ClaudePlanVision:
    def __init__(self, model: str, command: str = COMMAND) -> None:
        self._model = model
        self._command = command

    def _arguments(self) -> list[str]:
        return [
            "-p",
            "--model", self._model,
            "--effort", "low",
            "--system-prompt", SYSTEM_PROMPT,
            "--json-schema", json.dumps(SceneReport.model_json_schema()),
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--verbose",  # Required by stream-json output.
            "--no-session-persistence",  # Keep no copy of the frames on disk.
            # Describing pictures needs no tools, settings or extensions.
            "--tools", "",
            "--restricted",
            "--strict-mcp-config",
        ]

    async def describe(self, frames: Sequence[bytes]) -> SceneReport:
        content: list[dict] = [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/jpeg",
                    "data": base64.standard_b64encode(frame).decode("ascii"),
                },
            }
            for frame in frames
        ]
        content.append(
            {
                "type": "text",
                "text": f"These {len(frames)} images are frames from one clip, in "
                "time order. Report on this clip.",
            }
        )
        message = {"type": "user", "message": {"role": "user", "content": content}}
        result = _find_result(await self._run(json.dumps(message).encode() + b"\n"))

        if result.get("is_error"):
            detail = str(result.get("result") or result.get("subtype") or "")[:200]
            raise VisionUnavailable(f"Claude Code reported a problem: {detail}")
        try:
            return SceneReport.model_validate(result["structured_output"])
        except (KeyError, ValidationError) as exc:
            raise VisionFailed("Claude gave no usable report.") from exc

    async def _run(self, stdin: bytes) -> bytes:
        # An empty folder, so no project instructions are picked up.
        with tempfile.TemporaryDirectory(prefix="blink-tower-") as empty:
            try:
                proc = await asyncio.create_subprocess_exec(
                    self._command,
                    *self._arguments(),
                    cwd=empty,
                    env=_environment(os.environ),
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
            except OSError as exc:
                raise VisionUnavailable(
                    "Claude Code is not installed for the user running Blink Tower."
                ) from exc
            try:
                out, err = await asyncio.wait_for(
                    proc.communicate(stdin), TIMEOUT_SECONDS
                )
            except asyncio.TimeoutError as exc:
                raise VisionUnavailable("Claude Code took too long.") from exc
            finally:
                if proc.returncode is None:
                    with contextlib.suppress(ProcessLookupError):
                        proc.kill()
                    await proc.wait()
        if not out.strip():
            detail = err.decode(errors="replace").strip()[:200]
            raise VisionUnavailable(f"Claude Code did not run: {detail}")
        return out


def _find_result(output: bytes) -> dict:
    for line in reversed(output.splitlines()):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            return event
    raise VisionUnavailable("Claude Code stopped before giving a result.")
