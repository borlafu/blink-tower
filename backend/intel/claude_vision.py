"""Describes a clip with the Claude API. Opt-in: this sends frames off the machine.

The model is asked what is visible, never who someone is: Claude does not name
people from images, and faces are matched locally instead (see ``faces.py``).
"""

from __future__ import annotations

import base64
from typing import Sequence

import anthropic
from pydantic import ValidationError

from .scene import SceneReport
from .vision import SYSTEM_PROMPT, VisionFailed, VisionUnavailable

MAX_TOKENS = 8000
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Haiku takes no server-side fallback, so the option is sent only to these.
FALLBACK_MODEL_PREFIXES = (
    "claude-opus-5",
    "claude-sonnet-5-5",
    "claude-sonnet-5-6",
    "claude-fable-5",
)

class ClaudeVision:
    def __init__(self, model: str, client: anthropic.AsyncAnthropic | None = None) -> None:
        self._model = model
        self._client = client

    def _get_client(self) -> anthropic.AsyncAnthropic:
        if self._client is None:
            self._client = anthropic.AsyncAnthropic(timeout=120.0)
        return self._client

    async def describe(self, frames: Sequence[bytes]) -> SceneReport:
        content: list[dict] = []
        for number, frame in enumerate(frames, start=1):
            content.append({"type": "text", "text": f"Frame {number} of {len(frames)}"})
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/jpeg",
                        "data": base64.standard_b64encode(frame).decode("ascii"),
                    },
                }
            )
        content.append({"type": "text", "text": "Report on this clip."})

        extra: dict = {}
        if self._model.startswith(FALLBACK_MODEL_PREFIXES):
            extra = {"fallbacks": "default", "betas": [FALLBACK_BETA]}

        try:
            response = await self._get_client().beta.messages.parse(
                model=self._model,
                max_tokens=MAX_TOKENS,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": content}],
                output_config={"effort": "low"},
                output_format=SceneReport,
                **extra,
            )
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
            raise VisionUnavailable(
                "The Claude API refused the credentials. Check ANTHROPIC_API_KEY."
            ) from exc
        except anthropic.NotFoundError as exc:
            raise VisionUnavailable(f"Model {self._model!r} is not available.") from exc
        except anthropic.RateLimitError as exc:
            raise VisionUnavailable("The Claude API rate limit was reached.") from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code >= 500:
                raise VisionUnavailable("The Claude API had a server error.") from exc
            # Includes billing and retention settings as well as a bad image.
            raise VisionFailed(f"The Claude API rejected the clip: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise VisionUnavailable("Could not reach the Claude API.") from exc
        except ValidationError as exc:
            raise VisionFailed("The model returned an unusable report.") from exc
        except (TypeError, anthropic.AnthropicError) as exc:
            # The SDK raises these before sending when it finds no credentials.
            raise VisionUnavailable(
                f"The Claude API client is not set up. Set ANTHROPIC_API_KEY. ({exc})"
            ) from exc

        if response.stop_reason != "end_turn" or response.parsed_output is None:
            raise VisionFailed(f"The model gave no report ({response.stop_reason}).")
        return response.parsed_output
