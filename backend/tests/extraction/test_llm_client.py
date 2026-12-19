"""The OpenAI-compatible client builds the right request (urlopen is faked: no network)."""

import io
import json

import pytest

from extraction import llm_client
from extraction.llm_client import (
    LLMNotConfigured,
    OpenAICompatibleClient,
    TruncatedReply,
    UnusableReply,
)


def test_request_and_reply(monkeypatch):
    sent = {}

    def fake_urlopen(request, timeout):
        sent["url"], sent["timeout"] = request.full_url, timeout
        sent["auth"] = request.unredirected_hdrs["Authorization"]
        assert "Authorization" not in request.headers  # or a redirect would take it along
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


def test_usage_adds_up_and_says_what_was_not_measured(monkeypatch):
    used = {"prompt_tokens": 100, "completion_tokens": 20}
    client = answering(monkeypatch, reply("a", usage=used), TimeoutError(), reply("b", usage=used))
    client.complete_json("s", "u", {})
    with pytest.raises(TimeoutError):
        client.complete_json("s", "u", {})
    client.complete_json("s", "u", {})
    u = client.usage
    assert (u.requests, u.prompt_tokens, u.completion_tokens, u.unmeasured) == (3, 200, 40, 1)


def test_a_cut_off_answer_names_its_own_tokens(monkeypatch):
    def used(n):
        return {"prompt_tokens": 1, "completion_tokens": n}

    client = answering(monkeypatch, reply("a", usage=used(900)), reply("{", "length", used(512)))
    client.complete_json("s", "u", {})
    with pytest.raises(TruncatedReply, match="after 512 tokens"):
        client.complete_json("s", "u", {})


@pytest.mark.parametrize("bad", [reply("{}", "content_filter"), reply(None)])
def test_a_filtered_or_empty_answer_is_not_used(monkeypatch, bad):
    with pytest.raises(UnusableReply):
        answering(monkeypatch, bad).complete_json("s", "u", {})


def test_a_key_with_a_line_break_never_reaches_a_header():
    """http.client would raise an error that contains it, and errors are logged."""
    assert OpenAICompatibleClient("http://x", "secret\n", "m").api_key == "secret"
    with pytest.raises(LLMNotConfigured) as caught:
        OpenAICompatibleClient("http://x", "sec\nret", "m")
    assert "sec" not in str(caught.value).replace("LLM_API_KEY", "")


def test_extra_settings_for_one_kind_of_server(no_llm, monkeypatch):
    no_llm.write_text(
        "LLM_BASE_URL=http://gpu/v1\nLLM_MODEL=qwen\n"
        'LLM_EXTRA_BODY={"chat_template_kwargs": {"enable_thinking": false}, "max_tokens": 9}\n'
    )
    client = OpenAICompatibleClient.if_configured()
    sent = {}

    def fake_urlopen(request, timeout):
        sent.update(json.loads(request.data))
        return io.BytesIO(json.dumps(reply("{}")).encode())

    monkeypatch.setattr(llm_client.urllib.request, "urlopen", fake_urlopen)
    client.complete_json("s", "u", {})
    assert sent["chat_template_kwargs"] == {"enable_thinking": False} and sent["max_tokens"] == 9
