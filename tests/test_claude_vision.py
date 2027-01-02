import asyncio
import json

import anthropic
import httpx2
import pytest

from backend.intel.scene import PersonRole
from backend.intel.claude_vision import ClaudeVision
from backend.intel.vision import VisionFailed, VisionUnavailable

REPORT = {"people": [{"role": "mail_carrier", "evidence": "post bag"}], "animals": [],
          "vehicles": [], "behaviours": ["at_door"], "confidence": "high", "summary": "s"}


def describe(handler, model="claude-opus-5-6"):
    client = anthropic.AsyncAnthropic(
        api_key="test", max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))
    return asyncio.run(ClaudeVision(model, client).describe([b"\xff\xd8one", b"\xff\xd8two"]))


def reply(text, stop_reason="end_turn"):
    return httpx2.Response(200, json={
        "id": "m", "type": "message", "role": "assistant", "model": "x",
        "content": [{"type": "text", "text": text}], "stop_reason": stop_reason,
        "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})


@pytest.mark.parametrize("model, fallback", [("claude-opus-5-6", True), ("claude-haiku-5-5", False)])
def test_request_and_report(model, fallback):
    sent = {}

    def handler(request):
        sent.update(json.loads(request.content))
        return reply(json.dumps(REPORT))

    report = describe(handler, model)
    assert report.people[0].role is PersonRole.MAIL_CARRIER
    images = [b for b in sent["messages"][0]["content"] if b["type"] == "image"]
    assert len(images) == 2 and sent["model"] == model
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert sent["output_config"]["effort"] == "low"
    assert ("fallbacks" in sent) is fallback


@pytest.mark.parametrize("status, error", [
    (401, VisionUnavailable), (404, VisionUnavailable), (429, VisionUnavailable),
    (529, VisionUnavailable), (400, VisionFailed)])
def test_api_errors(status, error):
    body = {"type": "error", "error": {"type": "x", "message": "m"}}
    with pytest.raises(error):
        describe(lambda _: httpx2.Response(status, json=body))


@pytest.mark.parametrize("text, stop", [
    ("", "refusal"), ("{", "max_tokens"), ("{}", "schema_enforcement_failed"), ("{}", "end_turn")])
def test_unusable_reports(text, stop):
    with pytest.raises(VisionFailed):
        describe(lambda _: reply(text, stop))
