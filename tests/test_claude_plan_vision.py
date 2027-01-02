import asyncio
import json
import sys

import pytest

from backend.intel.claude_plan_vision import ClaudePlanVision
from backend.intel.vision import VisionFailed, VisionUnavailable

REPORT = {"people": [], "animals": [], "vehicles": [], "behaviours": [],
          "confidence": "high", "summary": "s"}
OK = {"type": "result", "is_error": False, "structured_output": REPORT}


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Stand-in for the claude command that records how it was called."""

    def go(*events):
        script, log = tmp_path / "claude", tmp_path / "log.json"
        script.write_text(
            f"#!{sys.executable}\nimport json, os, sys\n"
            f"json.dump([sys.argv[1:], dict(os.environ), sys.stdin.read(), os.listdir()],"
            f" open({str(log)!r}, 'w'))\n"
            f"print({chr(10).join(json.dumps(e) for e in events)!r})\n")
        script.chmod(0o755)
        monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
        report = asyncio.run(ClaudePlanVision("sonnet", str(script)).describe([b"a", b"b"]))
        return report, json.loads(log.read_text())
    return go


def test_call(run):
    report, (args, env, stdin, files) = run({"type": "system"}, OK)
    assert report.summary == "s"
    content = json.loads(stdin)["message"]["content"]
    assert [block["type"] for block in content] == ["image", "image", "text"]
    assert args[args.index("--tools") + 1] == "" and "--no-session-persistence" in args
    assert files == []
    # The plan is used, never an API key, and Blink's password stays here.
    assert not [k for k in env if k.startswith(("ANTHROPIC_API_KEY", "BLINK_"))]


@pytest.mark.parametrize("events, error, text", [
    ([{"type": "result", "is_error": True, "result": "Not logged in"}],
     VisionUnavailable, "Not logged in"),
    ([{"type": "result", "is_error": False}], VisionFailed, "usable"),
    ([{"type": "system"}], VisionUnavailable, "before giving"),
    ([], VisionUnavailable, "did not run"),
])
def test_problems(run, events, error, text):
    with pytest.raises(error, match=text):
        run(*events)


def test_not_installed():
    with pytest.raises(VisionUnavailable, match="not installed"):
        asyncio.run(ClaudePlanVision("sonnet", "/nonexistent/claude").describe([b"a"]))
