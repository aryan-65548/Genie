"""Streaming chat completions from Groq, falling back to other models and then to Gemini when it can't answer."""

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Protocol

import httpx
from fastapi import HTTPException

from app.config import get_settings

logger = logging.getLogger(__name__)

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
# Gemini rejects tool calls without its signature. Google documents this value for calls another model made.
UNSIGNED = {"google": {"thought_signature": "skip_thought_signature_validator"}}
REJECTED_SECONDS = 600
MAX_ATTEMPTS = 3
# The free tier's token limit refills within a minute, so a short wait beats dropping a half-finished edit.
MAX_WAIT_SECONDS = 30.0


class LLMError(Exception):
    """The model could not answer. The message is safe to show to the user."""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str
    extra_content: dict[str, Any] | None = None  # Gemini's signature, returned to it unchanged


@dataclass
class LLMResult:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model: str = ""


class LLM(Protocol):
    def stream(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], allow_tools: bool = True
    ) -> AsyncIterator[str | LLMResult]:
        """Yield text as it arrives, then one LLMResult."""
        ...


class _Unavailable(Exception):
    def __init__(self, reason: str, retry_after: float | None = None) -> None:
        super().__init__(reason)
        self.retry_after = retry_after


class _Rejected(Exception):
    """The provider refused the key or the request, so its other models would too."""

    def __init__(self, message: str, bad_key: bool) -> None:
        super().__init__(message)
        self.bad_key = bad_key


@dataclass
class Provider:
    name: str
    url: str
    api_key: str
    models: list[str]
    rejected_until: float = 0.0


def _for_groq(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Leave out Gemini's signatures."""
    return [
        {**m, "tool_calls": [{k: v for k, v in call.items() if k != "extra_content"} for call in m["tool_calls"]]}
        if m.get("tool_calls")
        else m
        for m in messages
    ]


def _for_gemini(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Join the system messages, and mark tool calls that another model made."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    result: list[dict[str, Any]] = [{"role": "system", "content": system}] if system else []
    for message in messages:
        if message["role"] == "system":
            continue
        if message.get("tool_calls"):
            # Only the first of several simultaneous calls carries a signature.
            first, *rest = message["tool_calls"]
            message = {**message, "tool_calls": [{"extra_content": UNSIGNED, **first}, *rest]}
        result.append(message)
    return result


class HostedLLM:
    """Tries each provider's models in order. Every one speaks the OpenAI chat format."""

    def __init__(self, providers: list[Provider], transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._providers = providers
        self._transport = transport
        self.max_attempts = MAX_ATTEMPTS
        self.max_wait = MAX_WAIT_SECONDS
        self.waited = 0.0  # total seconds spent waiting for a rate limit

    async def stream(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], allow_tools: bool = True
    ) -> AsyncIterator[str | LLMResult]:
        # A provider that refused its key is left alone for a while, unless there is nothing else to try.
        usable = [p for p in self._providers if p.rejected_until <= time.monotonic()] or list(self._providers)
        for attempt in range(self.max_attempts):
            waits = []
            for provider in list(usable):
                for model in provider.models:
                    started = False
                    try:
                        async for item in self._request(provider, model, messages, tools, allow_tools):
                            started = True
                            yield item
                        return
                    except _Rejected as exc:
                        logger.error("%s rejected the request: %s", provider.name, exc)
                        usable.remove(provider)
                        if exc.bad_key:
                            provider.rejected_until = time.monotonic() + REJECTED_SECONDS
                        break
                    except (_Unavailable, httpx.HTTPError) as exc:
                        logger.warning("%s model %s unavailable: %s", provider.name, model, exc)
                        if started:
                            # Restarting would repeat text the user has already seen.
                            raise LLMError("My reply was cut off. Please try again.") from exc
                        # Without a stated wait, such as after a malformed tool call, a quick retry usually works.
                        wait = getattr(exc, "retry_after", None)
                        waits.append(1.0 if wait is None else wait)
            if not usable:
                raise LLMError("The chat assistant isn't set up correctly. Please try again later.")
            if not waits or attempt == self.max_attempts - 1 or min(waits) > self.max_wait:
                break
            await asyncio.sleep(min(waits))
            self.waited += min(waits)
        raise LLMError("The assistant is busy right now. Please try again in a minute.")

    async def _request(
        self,
        provider: Provider,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        allow_tools: bool,
    ) -> AsyncIterator[str | LLMResult]:
        gemini = provider.url == GEMINI_URL
        body: dict[str, Any] = {
            "model": model,
            "messages": _for_gemini(messages) if gemini else _for_groq(messages),
            "tools": tools,
            "tool_choice": "auto" if allow_tools else "none",
            "max_completion_tokens": 1024,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if gemini:
            # Its hidden reasoning counts towards the limit, and newer models no longer take a temperature.
            body |= {"reasoning_effort": "low", "max_completion_tokens": 2048}
        else:
            body["temperature"] = 0.2
        if model.startswith("openai/gpt-oss"):
            body |= {"reasoning_effort": "low", "include_reasoning": False}
        elif model.startswith("qwen/"):
            body["reasoning_effort"] = "none"
        result = LLMResult(model=model)
        calls: dict[int, ToolCall] = {}
        async with (
            httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10), transport=self._transport) as client,
            client.stream(
                "POST", provider.url, json=body, headers={"Authorization": "Bearer " + provider.api_key}
            ) as response,
        ):
            if response.status_code != 200:
                await response.aread()
                self._raise_for(response)
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                chunk = json.loads(data)
                if chunk.get("error"):
                    error = chunk["error"]
                    raise _Unavailable("{} {}".format(error.get("code"), str(error.get("message"))[:200]))
                usage = chunk.get("usage") or (chunk.get("x_groq") or {}).get("usage")
                if usage:
                    result.prompt_tokens = usage.get("prompt_tokens", 0)
                    result.completion_tokens = usage.get("completion_tokens", 0)
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        result.content += delta["content"]
                        yield delta["content"]
                    for part in delta.get("tool_calls") or []:
                        index = part.get("index", len(calls))
                        if index in calls and part.get("id") and part["id"] != calls[index].id:
                            index = len(calls)  # a separate call reported under the same index
                        call = calls.setdefault(index, ToolCall(id="", name="", arguments=""))
                        function = part.get("function") or {}
                        call.id = part.get("id") or call.id
                        call.extra_content = part.get("extra_content") or call.extra_content
                        call.name += function.get("name") or ""
                        call.arguments += function.get("arguments") or ""
        result.tool_calls = [calls[index] for index in sorted(calls)]
        for number, call in enumerate(result.tool_calls):
            call.id = call.id or "call_{}".format(number)
        yield result

    @staticmethod
    def _raise_for(response: httpx.Response) -> None:
        try:
            code = str((response.json().get("error") or {}).get("code") or "")
        except (ValueError, AttributeError):
            code = ""
        status = response.status_code
        if status in (401, 403):
            raise _Rejected("HTTP {}, check the API key and project".format(status), bad_key=True)
        if status == 404:
            # A retired or misspelled model name. The provider's other models can still answer.
            raise _Unavailable("HTTP 404 {}, check the model name".format(code), 3600.0)
        # The model wrote a malformed tool call; asking again usually works.
        if status in (408, 413, 429) or status >= 500 or code == "tool_use_failed":
            raise _Unavailable("HTTP {} {}".format(status, code), _retry_after(response))
        raise _Rejected("HTTP {} {}".format(status, code), bad_key=False)


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return float(response.headers["retry-after"])
    except (KeyError, ValueError):
        pass
    if response.status_code != 429:
        return None
    # Gemini puts the wait in the body instead, and a used-up daily quota won't return within a chat.
    if "PerDay" in response.text:
        return 3600.0
    stated = re.search(r'"retryDelay":\s*"([\d.]+)s"', response.text)
    return float(stated[1]) if stated else 20.0


def _names(value: str) -> list[str]:
    return [name.strip() for name in value.split(",") if name.strip()]


@lru_cache(maxsize=1)
def _build(groq_key: str, groq_models: str, gemini_key: str, gemini_models: str) -> HostedLLM | None:
    """Cached so that a provider's rejection is remembered between messages."""
    providers = [
        Provider("Groq", GROQ_URL, groq_key, _names(groq_models)),
        Provider("Gemini", GEMINI_URL, gemini_key, _names(gemini_models)),
    ]
    providers = [provider for provider in providers if provider.api_key and provider.models]
    return HostedLLM(providers) if providers else None


def get_llm() -> LLM:
    settings = get_settings()
    llm = _build(settings.groq_api_key, settings.groq_models, settings.gemini_api_key, settings.gemini_models)
    if not llm:
        message = "Set GROQ_API_KEY or GEMINI_API_KEY to use the Genie chat."
        raise HTTPException(503, detail={"code": "CHAT_NOT_CONFIGURED", "message": message})
    return llm
