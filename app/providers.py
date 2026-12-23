"""Language-model provider interface, local Demo mode, and OpenRouter."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Mapping, Sequence
from urllib.parse import urlsplit

from .config import AppConfig, build_environ
from .memory import HistoryMessage


class ProviderError(RuntimeError):
    """A provider failure that is safe to show to the user."""


class LlmProvider(ABC):
    """Interface every text provider implements."""

    display_name: str
    details: str
    is_remote: bool

    @abstractmethod
    def generate(
        self,
        system_prompt: str,
        history: Sequence[HistoryMessage],
        user_text: str,
    ) -> str:
        """Return one assistant reply as plain text."""


class DemoProvider(LlmProvider):
    """Clearly labelled local demo mode. No network, no real language model."""

    is_remote = False

    def __init__(self, assistant_name: str, reason: str | None = None):
        self.assistant_name = assistant_name
        self.reason = reason or "No API provider is configured."
        self.display_name = "Local Demo mode (no AI model connected)"
        self.details = (
            "Local Demo mode: replies are simple built-in examples, not real AI answers. "
            f"{self.reason} Nothing is sent to the internet."
        )

    @staticmethod
    def _snippet(text: str, limit: int = 80) -> str:
        clean = " ".join(text.split())
        return clean if len(clean) <= limit else clean[: limit - 3].rstrip() + "..."

    def generate(
        self,
        system_prompt: str,
        history: Sequence[HistoryMessage],
        user_text: str,
    ) -> str:
        lowered = " ".join(user_text.lower().split())
        if any(phrase in lowered for phrase in ("what time", "the time")):
            from datetime import datetime

            return f"Local time is {datetime.now().strftime('%I:%M %p').lstrip('0')}. (Demo mode reply.)"
        if any(phrase in lowered for phrase in ("what date", "today's date", "what day")):
            from datetime import datetime

            return f"Today is {datetime.now().strftime('%A, %d %B %Y')}. (Demo mode reply.)"
        if lowered in {"hi", "hello", "hey", "ohayo", "good morning", "good evening"} or lowered.startswith(
            ("hi ", "hello ", "hey ")
        ):
            return (
                f"Hi! I'm {self.assistant_name}. I'm running in local Demo mode, so I can only give "
                "simple built-in replies, not real AI answers. (Demo mode reply.) "
                "Type /help to see what works."
            )
        if "how are you" in lowered:
            return "I'm running fine in local Demo mode, thank you! Type /help for commands. (Demo mode reply.)"
        if any(phrase in lowered for phrase in ("who are you", "your name", "what are you")):
            return (
                f"I'm {self.assistant_name}, a local text assistant. I'm in Demo mode right now: "
                "no language model is connected, so I'm not a real AI model. Type /help for commands."
            )
        if any(phrase in lowered for phrase in ("what can you do", "help", "commands")):
            return (
                "Demo mode is active, so I can't generate real AI answers yet. I can still save memories, "
                "show local history, and give simple built-in replies. Type /help for the command list."
            )
        if lowered.startswith("thank"):
            return "You're welcome! (Demo mode reply.)"
        if lowered in {"bye", "goodbye", "good bye"}:
            return "Bye for now! Type /exit when you want to close the assistant. (Demo mode reply.)"
        if "joke" in lowered:
            return (
                "Demo mode joke: Why did the developer go broke? Because they used up all their cache. "
                "(Built-in example, not an AI answer.)"
            )
        return (
            f"Demo mode reply: I received \"{self._snippet(user_text)}\". I can't generate a real AI answer "
            "because no language model is connected. Type /help for local commands, and see README.txt "
            "if you want to connect OpenRouter through .env."
        )


class OpenRouterProvider(LlmProvider):
    """OpenRouter chat-completions provider. API key stays in memory only."""

    is_remote = True

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        timeout_seconds: float,
        assistant_name: str,
    ):
        self._api_key = api_key.strip()
        self.model = model.strip() or "openrouter/free"
        self.base_url = base_url
        self.timeout_seconds = float(timeout_seconds)
        self.assistant_name = assistant_name
        host = urlsplit(base_url).netloc or "the configured provider"
        self.display_name = f"OpenRouter cloud model ({self.model})"
        self.details = (
            f"Cloud provider: when you chat, your message and recent conversation history are sent "
            f"to {host}. Your API key is read from the environment/.env and is not saved in SQLite or logs."
        )

    def _http_error_message(self, error: urllib.error.HTTPError) -> str:
        code = int(error.code)
        detail = ""
        try:
            raw = error.read().decode("utf-8", "replace")
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                error_info = parsed.get("error")
                if isinstance(error_info, dict):
                    detail = str(error_info.get("message") or "").lower()
        except Exception:
            detail = ""
        if code == 401:
            return "OpenRouter rejected the API key. Check OPENROUTER_API_KEY in your .env file."
        if code == 402:
            return "OpenRouter says this key is out of credits."
        if code == 404:
            return f"OpenRouter can't use the model {self.model}. Try openrouter/free in config/assistant.json."
        if code == 429:
            if "per-day" in detail or "daily" in detail or "free-models" in detail:
                return "OpenRouter's free-model daily limit is used up. Try again later."
            return "OpenRouter is rate-limiting requests right now. Please wait a moment and try again."
        if code >= 500:
            return "OpenRouter had a server problem. Please try again in a moment."
        return f"OpenRouter refused the request (HTTP {code}). Check the terminal if the problem continues."

    def generate(
        self,
        system_prompt: str,
        history: Sequence[HistoryMessage],
        user_text: str,
    ) -> str:
        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        for item in history:
            messages.append({"role": item.role, "content": item.content})
        messages.append({"role": "user", "content": user_text})
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.7,
            "max_tokens": 700,
        }
        request = urllib.request.Request(
            self.base_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
                "X-Title": "Jiya Assistant Phase 2",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                raw_response = response.read()
        except urllib.error.HTTPError as error:
            raise ProviderError(self._http_error_message(error)) from None
        except urllib.error.URLError:
            raise ProviderError(
                "I couldn't reach OpenRouter. Check your internet connection and try again."
            ) from None
        except TimeoutError:
            raise ProviderError("OpenRouter took too long to answer. Please try again.") from None
        except OSError:
            raise ProviderError(
                "I couldn't connect to OpenRouter. Check your internet connection and try again."
            ) from None

        try:
            data = json.loads(raw_response.decode("utf-8"))
            choices = data["choices"]
            message = choices[0]["message"]
            content = message.get("content")
            if isinstance(content, list):
                content = " ".join(
                    str(part.get("text", "")) for part in content if isinstance(part, dict)
                )
            text = (content or "").strip() if isinstance(content, str) else ""
            if not text:
                reasoning = message.get("reasoning")
                text = reasoning.strip() if isinstance(reasoning, str) else ""
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, UnicodeDecodeError):
            raise ProviderError("OpenRouter sent back a reply I couldn't read. Please try again.") from None
        if not text:
            raise ProviderError("OpenRouter returned an empty reply. Please try again.")
        return text


DEFAULT_OLLAMA_URL = "http://localhost:11434/api/chat"


class OllamaProvider(LlmProvider):
    """Local Ollama chat provider. Runs on this PC; nothing is sent online."""

    is_remote = False

    def __init__(
        self,
        *,
        model: str,
        base_url: str = DEFAULT_OLLAMA_URL,
        timeout_seconds: float = 60,
        assistant_name: str = "Jiya",
    ):
        self.model = model
        self.base_url = base_url if "/api/" in base_url else DEFAULT_OLLAMA_URL
        self.timeout_seconds = timeout_seconds
        self.assistant_name = assistant_name
        host = urlsplit(self.base_url).netloc or "localhost:11434"
        self.display_name = f"Ollama local ({self.model})"
        self.details = (
            f"Local mode: messages are sent only to Ollama at {host} on this PC. "
            "Nothing leaves your computer."
        )

    def generate(
        self,
        system_prompt: str,
        history: Sequence[HistoryMessage],
        user_text: str,
    ) -> str:
        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        for item in history:
            messages.append({"role": item.role, "content": item.content})
        messages.append({"role": "user", "content": user_text})
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
        }
        request = urllib.request.Request(
            self.base_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                raw_response = response.read()
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise ProviderError(
                    f"Ollama doesn't have the model '{self.model}' yet. "
                    f"Run: ollama pull {self.model}"
                ) from None
            raise ProviderError(f"Ollama refused the request (HTTP {error.code}).") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise ProviderError(
                "I couldn't reach Ollama on this PC. Make sure Ollama is installed and running "
                "(https://ollama.com)."
            ) from None

        try:
            data = json.loads(raw_response.decode("utf-8"))
            text = (data.get("message", {}).get("content") or "").strip()
        except (ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError):
            raise ProviderError("Ollama sent back a reply I couldn't read. Please try again.") from None
        if not text:
            raise ProviderError("Ollama returned an empty reply. Please try again.")
        return text


def create_provider(
    config: AppConfig,
    environ: Mapping[str, str] | None = None,
) -> LlmProvider:
    """Create the configured provider, or a labelled Demo mode fallback."""
    if config.llm.provider == "demo":
        return DemoProvider(config.assistant.name, "No API provider is configured.")

    if config.llm.provider == "ollama":
        return OllamaProvider(
            model=config.llm.model,
            base_url=config.llm.base_url,
            timeout_seconds=config.llm.timeout_seconds,
            assistant_name=config.assistant.name,
        )

    env = build_environ(config.root, environ)
    raw_key = env.get(config.llm.api_key_env, "").strip()
    if raw_key.lower().startswith("bearer "):
        raw_key = raw_key[7:].strip()
    if not raw_key:
        return DemoProvider(
            config.assistant.name,
            f"{config.llm.api_key_env} is not set, so OpenRouter is not connected.",
        )
    return OpenRouterProvider(
        api_key=raw_key,
        model=config.llm.model,
        base_url=config.llm.base_url,
        timeout_seconds=config.llm.timeout_seconds,
        assistant_name=config.assistant.name,
    )
