"""The OpenAI-compatible client builds the right request (urlopen is faked: no network)."""

import io
import json

import pytest

from extraction import llm_client
from extraction.llm_client import (
    LLMNotConfigured,
    OpenAICompatibleClient,
    TruncatedReply,
    Usage,
)


def test_request_and_reply(monkeypatch):
    sent = {}

    def fake_urlopen(request, timeout):
        sent["url"], sent["timeout"] = request.full_url, timeout
        sent["auth"] = request.get_header("Authorization")
        sent["body"] = json.loads(request.data)
        reply = {"choices": [{"message": {"content": '{"ok": true}'}}]}
        return io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setattr(llm_client.urllib.request, "urlopen", fake_urlopen)
    client = OpenAICompatibleClient("http://gpu.local:8000/v1/", "key", "some-model", timeout=5)

    assert client.complete_json("sys", "user", {"type": "object"}) == '{"ok": true}'
    assert sent["url"] == "http://gpu.local:8000/v1/chat/completions"
    assert (sent["auth"], sent["timeout"]) == ("Bearer key", 5)
    body = sent["body"]
    assert (body["model"], body["temperature"]) == ("some-model", 0)
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert body["response_format"]["json_schema"]["schema"] == {"type": "object"}


def test_from_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LLM_BASE_URL", "https://api.example.com/v1")
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_MODEL", "m")
    client = OpenAICompatibleClient.from_env()
    assert (client.base_url, client.api_key, client.model) == (
        "https://api.example.com/v1",
        "k",
        "m",
    )


@pytest.fixture
def no_llm(monkeypatch, tmp_path):
    """No LLM_* set, in a folder whose ../.env the test writes itself."""
    for name in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "backend").mkdir()
    monkeypatch.chdir(tmp_path / "backend")
    return tmp_path / ".env"


def test_the_env_file_is_read(no_llm):
    """#56: research_fund only saw exported variables and quietly went on without a model."""
    no_llm.write_text("LLM_BASE_URL=http://gpu/v1\nLLM_API_KEY=\nLLM_MODEL=qwen\nS3_BUCKET=x\n")
    client = OpenAICompatibleClient.if_configured()
    assert (client.base_url, client.model, client.max_lines) == ("http://gpu/v1", "qwen", 80)


def test_no_llm_is_none_and_half_a_setup_is_an_error(no_llm):
    assert OpenAICompatibleClient.if_configured() is None
    no_llm.write_text("LLM_BASE_URL=\nLLM_MODEL=\n")  # .env.example as it is
    assert OpenAICompatibleClient.if_configured() is None
    with pytest.raises(LLMNotConfigured):
        OpenAICompatibleClient.from_env()
    no_llm.write_text("LLM_BASE_URL=http://gpu/v1\n")
    with pytest.raises(LLMNotConfigured, match="LLM_MODEL is empty"):
        OpenAICompatibleClient.if_configured()


def answering(monkeypatch, *replies):
    queue = list(replies)

    def fake_urlopen(request, timeout):
        reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setattr(llm_client.urllib.request, "urlopen", fake_urlopen)
    return OpenAICompatibleClient("http://gpu/v1", "", "qwen")


def reply(text, finish="stop", usage=None):
    return {"choices": [{"message": {"content": text}, "finish_reason": finish}], "usage": usage}


def test_a_cut_off_answer_is_noticed(monkeypatch):
    client = answering(monkeypatch, reply('{"rows": [', "length", {"completion_tokens": 4096}))
    with pytest.raises(TruncatedReply, match="4096 tokens"):
        client.complete_json("s", "u", {})
    assert (client.usage.requests, client.usage.truncated) == (1, 1)


def test_usage_adds_up_and_counts_failures(monkeypatch):
    used = {"prompt_tokens": 100, "completion_tokens": 20}
    client = answering(monkeypatch, reply("a", usage=used), TimeoutError(), reply("b", usage=used))
    client.complete_json("s", "u", {})
    with pytest.raises(TimeoutError):
        client.complete_json("s", "u", {})
    before = Usage(**client.usage.as_dict())
    client.complete_json("s", "u", {})
    assert (client.usage.requests, client.usage.prompt_tokens) == (3, 200)
    last = client.usage.since(before)
    assert (last.requests, last.prompt_tokens, last.completion_tokens) == (1, 100, 20)


def test_unreported_tokens_stay_unknown(monkeypatch):
    client = answering(monkeypatch, reply("a"))
    client.complete_json("s", "u", {})
    assert client.usage.prompt_tokens is None  # not 0: it wasn't measured
