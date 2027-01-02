"""Describes a clip with a vision model served by Ollama on your own hardware."""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Sequence

import aiohttp
from pydantic import ValidationError

from .scene import SceneReport
from .vision import SYSTEM_PROMPT, VisionFailed, VisionUnavailable

# Without a GPU a clip can take minutes, and the first one also loads the model.
TIMEOUT_SECONDS = 600
CONTEXT_TOKENS = 8192  # Ollama's own default can be too small for several frames.
MAX_OUTPUT_TOKENS = 1024
KEEP_LOADED = "10m"


class OllamaVision:
    def __init__(self, model: str, base_url: str) -> None:
        self._model = model
        self._url = base_url.rstrip("/")

    def _request(self, frames: Sequence[bytes]) -> dict:
        schema = SceneReport.model_json_schema()
        return {
            "model": self._model,
            "stream": False,
            "format": schema,
            "keep_alive": KEEP_LOADED,
            "options": {
                "temperature": 0,
                "num_ctx": CONTEXT_TOKENS,
                "num_predict": MAX_OUTPUT_TOKENS,
            },
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        f"These {len(frames)} images are frames from one clip, in "
                        "time order. Report on the clip as JSON matching this "
                        f"schema: {json.dumps(schema)}"
                    ),
                    "images": [
                        base64.standard_b64encode(f).decode("ascii") for f in frames
                    ],
                },
            ],
        }

    async def describe(self, frames: Sequence[bytes]) -> SceneReport:
        timeout = aiohttp.ClientTimeout(total=TIMEOUT_SECONDS, connect=10)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                # A redirect could carry the frames to another machine.
                async with session.post(
                    f"{self._url}/api/chat",
                    json=self._request(frames),
                    allow_redirects=False,
                ) as response:
                    status, text = response.status, await response.text()
        except asyncio.TimeoutError as exc:
            raise VisionUnavailable(
                "The local model took too long. Try a smaller INTEL_MODEL or fewer "
                "INTEL_FRAMES_PER_CLIP."
            ) from exc
        except (aiohttp.ClientError, ValueError) as exc:
            raise VisionUnavailable(
                f"Could not reach Ollama at {self._url}. Is it running?"
            ) from exc

        if status == 404:
            raise VisionUnavailable(
                f"Ollama does not have the model. Run: ollama pull {self._model}"
            )
        if status == 400:
            raise VisionFailed(f"Ollama rejected the clip: {text[:200]}")
        if status != 200:
            raise VisionUnavailable(f"Ollama answered with status {status}: {text[:200]}")
        try:
            reply = json.loads(text)
            if reply.get("done_reason") == "length":
                raise VisionFailed("The local model did not finish its report.")
            return SceneReport.model_validate_json(reply["message"]["content"])
        except (ValidationError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise VisionFailed("The local model returned an unusable report.") from exc
