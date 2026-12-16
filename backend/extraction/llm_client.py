"""An LLMClient for any OpenAI-compatible chat completions endpoint, over the stdlib's urllib.

Covers hosted APIs and local servers alike (e.g. vLLM or Ollama on the advisor's GPU), so the
provider decision does not change the code. Only evaluations/ create one: routine tests never call
a real model (pytest-socket blocks it).
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.request
from dataclasses import asdict, dataclass

from pydantic_settings import BaseSettings, SettingsConfigDict

MAX_LINES = 80  # printed lines per request: at ~430 characters a row, an answer of ~12,000 tokens


class LLMSettings(BaseSettings):
    """LLM_* from the environment, else from .env (run from backend/, like app.config)."""

    model_config = SettingsConfigDict(env_file="../.env", env_prefix="LLM_", extra="ignore")

    base_url: str = ""
    api_key: str = ""
    model: str = ""
    timeout: float = 300
    max_lines: int = MAX_LINES
    # Added to every request as it is, for what only some servers know. A Qwen3 on vLLM needs
    # {"chat_template_kwargs": {"enable_thinking": false}, "max_tokens": 16000}
    extra_body: dict = {}


class LLMNotConfigured(ValueError):
    """Some of the LLM settings are missing."""


class UnusableReply(ValueError):
    """The model gave no answer to use: refused, filtered or empty."""


class TruncatedReply(ValueError):
    """The model stopped at its length limit: the JSON is cut off in the middle."""


@dataclass
class Usage:
    """What one report asked of the model.

    unmeasured: requests without a token count (a timeout, a server that doesn't report it). The
    token numbers are then a lower bound, and must not be read as the whole cost.
    """

    requests: int = 0
    truncated: int = 0
    seconds: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    unmeasured: int = 0

    def add(self, seconds: float, reported: dict | None) -> None:
        self.requests += 1
        self.seconds = round(self.seconds + seconds, 2)
        counts = [(reported or {}).get(name) for name in ("prompt_tokens", "completion_tokens")]
        if all(isinstance(count, int) for count in counts):
            self.prompt_tokens += counts[0]
            self.completion_tokens += counts[1]
        else:
            self.unmeasured += 1

    def as_dict(self) -> dict:
        return asdict(self)


class OpenAICompatibleClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float = 300,
        max_lines: int = MAX_LINES,
        extra_body: dict | None = None,
    ) -> None:
        api_key = api_key.strip()
        if not api_key.isprintable():  # http.client would put the whole header in its error
            raise LLMNotConfigured("LLM_API_KEY contains a line break or another control character")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.max_lines = max_lines
        self.extra_body = extra_body or {}
        self.usage = Usage()  # of the current report; extract_with_llm starts a new one

    @classmethod
    def from_env(cls) -> OpenAICompatibleClient:
        """LLM_BASE_URL (e.g. https://api.openai.com/v1), LLM_API_KEY, LLM_MODEL; also .env."""
        if client := cls.if_configured():
            return client
        raise LLMNotConfigured("set LLM_BASE_URL and LLM_MODEL, in the environment or in .env")

    @classmethod
    def if_configured(cls) -> OpenAICompatibleClient | None:
        """None if no LLM is set up. Half a setup is an error, not a silent "no LLM"."""
        s = LLMSettings()
        if not s.base_url and not s.model:
            return None
        if not s.base_url or not s.model:
            missing = "LLM_MODEL" if s.base_url else "LLM_BASE_URL"
            raise LLMNotConfigured(f"{missing} is empty; LLM_BASE_URL and LLM_MODEL go together")
        return cls(s.base_url, s.api_key, s.model, s.timeout, s.max_lines, s.extra_body)

    def complete_json(self, system: str, user: str, schema: dict) -> str:
        body = {
            "model": self.model,
            "temperature": 0,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "portfolio_report", "schema": schema},
            },
            **self.extra_body,
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        # Not sent along if the server redirects us elsewhere.
        request.add_unredirected_header("Authorization", f"Bearer {self.api_key}")
        reply: dict = {}
        began = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                reply = json.load(response)
        finally:  # a request that failed took its time too
            self.usage.add(time.monotonic() - began, reply.get("usage"))
        choice = reply["choices"][0]
        reason, content = choice.get("finish_reason"), choice["message"].get("content")
        if reason == "length":
            self.usage.truncated += 1
            tokens = (reply.get("usage") or {}).get("completion_tokens", "an unknown number of")
            raise TruncatedReply(f"the answer was cut off after {tokens} tokens")
        if reason not in (None, "stop") or not isinstance(content, str):
            raise UnusableReply(f"the model gave no answer (finish_reason {reason!r})")
        return content


def request_hashes(system: str, user: str, schema: dict) -> dict[str, str]:
    """sha256 of each part of a request, to tie a recorded reply to the exact input it answered."""

    def sha(text: str) -> str:
        return hashlib.sha256(text.encode()).hexdigest()

    return {
        "system": sha(system),
        "user": sha(user),
        "schema": sha(json.dumps(schema, sort_keys=True)),
    }


class StaleRecording(ValueError):
    """The request differs from the one the recorded reply answered: record it again."""


class RecordedClient:
    """Replays a recorded reply (tests/recorded/*.json) instead of calling a model.

    The reply is returned only for the exact request it was recorded for. If the prompt, the schema
    or the document text changed, the old answer is not reused silently: StaleRecording is raised.
    """

    def __init__(self, recording: dict) -> None:
        self.recording = recording
        self.model = recording["model"]

    def complete_json(self, system: str, user: str, schema: dict) -> str:
        got = request_hashes(system, user, schema)
        changed = [k for k, v in self.recording["request_sha256"].items() if got[k] != v]
        if changed:
            raise StaleRecording(f"request changed since recording ({', '.join(changed)})")
        return self.recording["reply"]
