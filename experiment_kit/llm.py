"""LLM providers: OpenAI-compatible (OpenAI, Ollama, Groq, ...), AWS Bedrock, and an offline mock.

Configure in .env (see config.example.env):
    LLM_PROVIDER=openai | ollama | bedrock | mock
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import httpx


class LLMError(RuntimeError):
    pass


def extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise LLMError("No JSON object in model output")
        return json.loads(m.group(0))


class Provider:
    name = "base"
    model = "unknown"

    def __init__(self):
        self.calls = 0
        self.tokens = 0

    def json(self, prompt: str, temperature: float = 0.2) -> dict[str, Any]:
        last = None
        for attempt in range(3):
            try:
                self.calls += 1
                return extract_json(self._complete(prompt, temperature))
            except (LLMError, json.JSONDecodeError, httpx.HTTPError) as exc:
                last = exc
                time.sleep(2 * (attempt + 1))
        raise LLMError(f"LLM call failed after retries: {last}")

    def _complete(self, prompt: str, temperature: float) -> str:  # pragma: no cover
        raise NotImplementedError


class OpenAICompatible(Provider):
    def __init__(self, base_url: str, api_key: str, model: str, name: str, json_mode: bool = True, reasoning: bool = False):
        super().__init__()
        self.base_url, self.api_key, self.model, self.name, self.json_mode, self.reasoning = (
            base_url.rstrip("/"), api_key, model, name, json_mode, reasoning
        )
        self.client = httpx.Client(timeout=120.0)

    def _complete(self, prompt: str, temperature: float) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": "Reply with one JSON object only."},
                {"role": "user", "content": prompt},
            ],
        }
        if self.json_mode:
            payload["response_format"] = {"type": "json_object"}
        if self.reasoning:
            payload["reasoning"] = {"enabled": True}
        headers = {
            "Content-Type": "application/json",
            "HTTP-Referer": "http://localhost:8005",
            "X-Title": "WebSentinel Testing Agent",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        pace = 3.2 if ":free" in self.model else 1.0
        for attempt in range(5):
            r = self.client.post(f"{self.base_url}/chat/completions", headers=headers, json=payload)
            if r.status_code == 429:
                time.sleep(15 * (attempt + 1))
                continue
            r.raise_for_status()
            data = r.json()
            self.tokens += int(data.get("usage", {}).get("total_tokens", 0) or 0)
            content = data["choices"][0]["message"].get("content")
            if not content:
                raise LLMError("Empty content in model response")
            time.sleep(pace)  # gentle pacing between agent calls
            return content
        raise LLMError("rate limited after retries")



class Bedrock(Provider):
    name = "bedrock"

    def __init__(self, model: str, region: str):
        super().__init__()
        import boto3  # only needed for Bedrock
        self.model = model
        self.client = boto3.client("bedrock-runtime", region_name=region)

    def _complete(self, prompt: str, temperature: float) -> str:
        resp = self.client.converse(
            modelId=self.model,
            system=[{"text": "Reply with one JSON object only."}],
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"temperature": temperature, "maxTokens": 800},
        )
        u = resp.get("usage", {})
        self.tokens += int(u.get("inputTokens", 0)) + int(u.get("outputTokens", 0))
        return resp["output"]["message"]["content"][0]["text"]


class Mock(Provider):
    """Offline stand-in used ONLY to smoke-test the code paths. Its outputs are
    scripted from tasks.json and are NOT results. Runs with this provider are
    written to results_SMOKE_TEST_NOT_REAL/."""
    name = "mock"
    model = "mock-not-a-model"

    def __init__(self):
        super().__init__()
        self.hint: dict[str, Any] | None = None  # set by the runner per task

    def json(self, prompt: str, temperature: float = 0.2) -> dict[str, Any]:
        self.calls += 1
        h = self.hint or {}
        kind = h.get("kind")
        if kind == "plan":
            return {"goal": "mock", "expected_result": h.get("expected", "ok"), "tasks": [{"id": 1, "description": "mock", "expected_result": "ok"}]}
        if kind == "judge":
            return {"expected_met": h.get("met", True), "confidence": 0.9, "reason": "mock"}
        if kind == "action":
            return h["action"]
        return {}


def load_env(path: str = ".env"):
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def make_provider(kind: str | None = None) -> Provider:
    load_env()
    kind = (kind or os.environ.get("LLM_PROVIDER", "openai")).lower()
    if kind in ("openai", "openrouter"):
        key = os.environ.get("OPENAI_API_KEY", "") or os.environ.get("OPENROUTER_API_KEY", "")
        if not key:
            raise SystemExit("OPENAI_API_KEY is empty. Put it in the .env file.")
        if key.startswith("sk-or-v1") or kind == "openrouter":
            model = os.environ.get("LLM_MODEL", "gpt-4o-mini")
            if not ("/" in model):
                model = f"openai/{model}"
            reasoning = os.environ.get("LLM_REASONING", "1" if "nemotron" in model else "0") == "1"
            return OpenAICompatible("https://openrouter.ai/api/v1", key, model, "openai", json_mode=False, reasoning=reasoning)
        return OpenAICompatible("https://api.openai.com/v1", key, os.environ.get("LLM_MODEL", "gpt-4o-mini"), "openai")

    if kind == "ollama":
        return OpenAICompatible(os.environ.get("OLLAMA_URL", "http://localhost:11434/v1"), "", os.environ.get("LLM_MODEL", "llama3.1:8b"), "ollama")
    if kind == "compatible":
        return OpenAICompatible(os.environ["LLM_BASE_URL"], os.environ.get("LLM_API_KEY", ""), os.environ["LLM_MODEL"], "compatible",
                                json_mode=os.environ.get("LLM_JSON_MODE", "1") == "1")
    if kind == "bedrock":
        return Bedrock(os.environ.get("LLM_MODEL", "anthropic.claude-3-haiku-20240307-v1:0"), os.environ.get("AWS_REGION", "us-east-1"))
    if kind == "mock":
        return Mock()
    raise SystemExit(f"Unknown LLM_PROVIDER: {kind}")
