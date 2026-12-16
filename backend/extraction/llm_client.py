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


class LLMNotConfigured(ValueError):
    """Some of the LLM settings are missing."""


class TruncatedReply(ValueError):
    """The model stopped at its length limit: the JSON is cut off in the middle."""


@dataclass
class Usage:
    """What a run asked of the model. Tokens are None if the server doesn't report them."""

    requests: int = 0
    truncated: int = 0
    seconds: float = 0.0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None

    def add(self, seconds: float, reported: dict | None) -> None:
        self.requests += 1
        self.seconds = round(self.seconds + seconds, 2)
        for name in ("prompt_tokens", "completion_tokens"):
            if isinstance(count := (reported or {}).get(name), int):
                setattr(self, name, (getattr(self, name) or 0) + count)

    def since(self, before: Usage) -> Usage:
        """What was used after `before`: one client serves many reports."""

        def tokens(name: str) -> int | None:
            now = getattr(self, name)
            return None if now is None else now - (getattr(before, name) or 0)

        return Usage(
            self.requests - before.requests,
            self.truncated - before.truncated,
            round(self.seconds - before.seconds, 2),
            tokens("prompt_tokens"),
            tokens("completion_tokens"),
        )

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
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.max_lines = max_lines
        self.usage = Usage()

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
        return cls(s.base_url, s.api_key, s.model, s.timeout, s.max_lines)

    def complete_json(self, system: str, user: str, schema: dict) -> str:
        body = {
            "model": self.model,
            "temperature": 0,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "portfolio_report", "schema": schema},
            },
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"},
        )
        reply: dict = {}
        began = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                reply = json.load(response)
        finally:  # a request that failed took its time too
            self.usage.add(time.monotonic() - began, reply.get("usage"))
        choice = reply["choices"][0]
        if choice.get("finish_reason") == "length":
            self.usage.truncated += 1
            raise TruncatedReply(f"the answer was cut off at {self.usage.completion_tokens} tokens")
        return choice["message"]["content"]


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
