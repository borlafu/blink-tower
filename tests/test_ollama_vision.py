import asyncio
import json
import socket

import pytest
from aiohttp import web

from backend.config import ConfigError
from backend.intel.config import load_intel_settings
from backend.intel.ollama_vision import OllamaVision
from backend.intel.pipeline import build_vision
from backend.intel.scene import Behaviour
from backend.intel.vision import VisionFailed, VisionUnavailable

REPORT = {"people": [], "animals": ["cat"], "vehicles": [], "behaviours": ["passing_by"],
          "confidence": "medium", "summary": "A cat."}


def describe(status=200, content=json.dumps(REPORT), headers=None, **extra):
    """Run one request against a small HTTP server speaking Ollama's format."""

    seen = []

    async def chat(request):
        seen.append(await request.json())
        body = {"message": {"role": "assistant", "content": content},
                "done": True, "done_reason": "stop", **extra}
        return web.json_response(body, status=status, headers=headers)

    async def go():
        app = web.Application(client_max_size=10**7)
        app.router.add_post("/api/chat", chat)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = runner.addresses[0][1]
        try:
            return await OllamaVision("m", f"http://127.0.0.1:{port}/").describe([b"1", b"2"])
        finally:
            await runner.cleanup()

    return asyncio.run(go()), seen[0]


def test_report_and_request():
    report, sent = describe()
    assert report.animals == ["cat"] and report.behaviours == [Behaviour.PASSING_BY]
    assert sent["stream"] is False and sent["format"]["type"] == "object"
    assert len(sent["messages"][-1]["images"]) == 2


@pytest.mark.parametrize("case, error, text", [
    (dict(status=404), VisionUnavailable, "ollama pull m"),
    (dict(status=500), VisionUnavailable, "500"),
    (dict(status=307, headers={"Location": "http://192.0.2.1/"}), VisionUnavailable, "307"),
    (dict(status=400), VisionFailed, "rejected"),
    (dict(done_reason="length"), VisionFailed, "finish"),
    (dict(content="a cat"), VisionFailed, "unusable"),
    (dict(content="{}"), VisionFailed, "unusable"),
])
def test_problems(case, error, text):
    with pytest.raises(error, match=text):
        describe(**case)


def test_ollama_not_running():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    with pytest.raises(VisionUnavailable, match="Is it running"):
        asyncio.run(OllamaVision("m", url).describe([b"1"]))


def test_nothing_leaves_by_default_even_with_a_claude_key():
    settings = load_intel_settings({"INTEL_ENABLED": "1", "ANTHROPIC_API_KEY": "k"})
    assert settings.provider == "detector" and build_vision(settings) is None
    assert settings.daily_clip_limit is None
    assert load_intel_settings({"INTEL_PROVIDER": "claude"}).daily_clip_limit == 100


@pytest.mark.parametrize("env", [
    {"INTEL_PROVIDER": "ollama", "INTEL_MODEL": "qwen3-vl:235b-cloud"}, {"INTEL_PROVIDER": "other"}])
def test_refused_settings(env):
    with pytest.raises(ConfigError):
        load_intel_settings(env)
