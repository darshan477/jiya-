from __future__ import annotations

import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from app.config import load_config
from app.memory import HistoryMessage
from app.providers import (
    DEFAULT_OLLAMA_URL,
    DemoProvider,
    OllamaProvider,
    OpenRouterProvider,
    ProviderError,
    create_provider,
)
from tests.helpers import config_dict, write_config


class FakeHttpResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self):
        return self._body


class ProviderTests(unittest.TestCase):
    def make_config(self, **llm_updates):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        path = write_config(root, config_dict(llm=llm_updates))
        return load_config(path)

    def test_demo_provider_is_clearly_labelled(self):
        config = self.make_config(provider="demo", model="")
        provider = create_provider(config, environ={})
        self.assertIsInstance(provider, DemoProvider)
        self.assertFalse(provider.is_remote)
        self.assertIn("Demo mode", provider.display_name)
        self.assertIn("Nothing is sent", provider.details)
        for text in ("hello", "what time is it", "tell me something random"):
            reply = provider.generate("system", [], text)
            self.assertIn("demo mode", reply.lower())
        # The prompt is not used to pretend there is a real LLM.
        self.assertIn("not a real", provider.generate("system", [], "who are you").lower())

    def test_missing_key_falls_back_to_labelled_demo(self):
        config = self.make_config(provider="openrouter", model="openrouter/free")
        provider = create_provider(config, environ={})
        self.assertIsInstance(provider, DemoProvider)
        self.assertIn("OPENROUTER_API_KEY is not set", provider.details)
        self.assertIn("Nothing is sent", provider.details)

    def test_key_creates_openrouter_provider_without_exposing_key(self):
        config = self.make_config(provider="openrouter", model="openrouter/free")
        secret = "sk-or-v1-test-secret-1234567890"
        provider = create_provider(config, environ={"OPENROUTER_API_KEY": secret})
        self.assertIsInstance(provider, OpenRouterProvider)
        self.assertTrue(provider.is_remote)
        self.assertIn("OpenRouter", provider.display_name)
        self.assertIn("cloud", provider.details.lower())
        self.assertIn("sent", provider.details.lower())
        self.assertNotIn(secret, provider.details)
        self.assertNotIn(secret, provider.display_name)
        self.assertNotIn(secret, repr(provider))

    def test_provider_reads_project_dotenv(self):
        config = self.make_config(provider="openrouter", model="openrouter/free")
        (config.root / ".env").write_text("OPENROUTER_API_KEY=sk-or-v1-dotenv-secret-123456\n", encoding="utf-8")
        with mock.patch.dict("os.environ", {}, clear=False):
            import os

            os.environ.pop("OPENROUTER_API_KEY", None)
            provider = create_provider(config)
        self.assertIsInstance(provider, OpenRouterProvider)

    def test_generate_sends_context_and_parses_reply(self):
        config = self.make_config(provider="openrouter", model="openrouter/free")
        secret = "sk-or-v1-test-secret-1234567890"
        provider = create_provider(config, environ={"OPENROUTER_API_KEY": f"Bearer {secret}"})
        captured = {}

        def fake_urlopen(request, timeout):
            captured["request"] = request
            captured["timeout"] = timeout
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return FakeHttpResponse({"choices": [{"message": {"content": "  Hello from the model.  "}}]})

        history = [HistoryMessage(1, "user", "old question", "t"), HistoryMessage(2, "assistant", "old answer", "t")]
        with mock.patch("app.providers.urllib.request.urlopen", side_effect=fake_urlopen):
            reply = provider.generate("SYSTEM PROMPT", history, "new question")

        self.assertEqual(reply, "Hello from the model.")
        self.assertEqual(captured["timeout"], 60.0)
        request = captured["request"]
        self.assertEqual(request.full_url, "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), f"Bearer {secret}")
        body = captured["body"]
        self.assertEqual(body["model"], "openrouter/free")
        self.assertEqual(
            body["messages"],
            [
                {"role": "system", "content": "SYSTEM PROMPT"},
                {"role": "user", "content": "old question"},
                {"role": "assistant", "content": "old answer"},
                {"role": "user", "content": "new question"},
            ],
        )

    def test_http_errors_are_friendly_and_never_include_key(self):
        config = self.make_config(provider="openrouter", model="openrouter/free")
        secret = "sk-or-v1-test-secret-1234567890"
        provider = create_provider(config, environ={"OPENROUTER_API_KEY": secret})

        def http_error(code, body):
            return urllib.error.HTTPError(
                provider.base_url, code, "error", {}, io.BytesIO(body.encode("utf-8"))
            )

        cases = [
            (401, b'{"error":{"message":"bad key"}}', "rejected the API key"),
            (402, b'{"error":{"message":"credits"}}', "out of credits"),
            (404, b'{"error":{"message":"model"}}', "can't use the model"),
            (429, b'{"error":{"message":"free-models-per-day limit"}}', "daily limit"),
            (500, b"server down", "server problem"),
            (400, b'{"error":{"message":"bad request"}}', "HTTP 400"),
        ]
        for code, body, expected in cases:
            with self.subTest(code=code):
                with mock.patch("app.providers.urllib.request.urlopen", side_effect=http_error(code, body.decode())):
                    with self.assertRaises(ProviderError) as caught:
                        provider.generate("system", [], "hello")
                message = str(caught.exception)
                self.assertIn(expected, message)
                self.assertNotIn(secret, message)

    def test_network_and_bad_reply_errors_are_friendly(self):
        config = self.make_config(provider="openrouter", model="openrouter/free")
        provider = create_provider(config, environ={"OPENROUTER_API_KEY": "sk-or-v1-test-secret-1234567890"})

        with mock.patch("app.providers.urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            with self.assertRaises(ProviderError) as caught:
                provider.generate("system", [], "hello")
        self.assertIn("couldn't reach OpenRouter", str(caught.exception))

        with mock.patch("app.providers.urllib.request.urlopen", return_value=FakeHttpResponse({"unexpected": True})):
            with self.assertRaises(ProviderError) as caught:
                provider.generate("system", [], "hello")
        self.assertIn("couldn't read", str(caught.exception))

        with mock.patch(
            "app.providers.urllib.request.urlopen",
            return_value=FakeHttpResponse({"choices": [{"message": {"content": "   "}}]}),
        ):
            with self.assertRaises(ProviderError) as caught:
                provider.generate("system", [], "hello")
        self.assertIn("empty reply", str(caught.exception))

    def test_content_parts_reply_is_joined(self):
        config = self.make_config(provider="openrouter", model="openrouter/free")
        provider = create_provider(config, environ={"OPENROUTER_API_KEY": "sk-or-v1-test-secret-1234567890"})
        payload = {"choices": [{"message": {"content": [{"text": "Hello"}, {"text": "world"}]}}]}
        with mock.patch("app.providers.urllib.request.urlopen", return_value=FakeHttpResponse(payload)):
            self.assertEqual(provider.generate("system", [], "hello"), "Hello world")


class OllamaProviderTests(unittest.TestCase):
    def test_create_provider_returns_ollama_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = load_config(
                write_config(
                    Path(tmp),
                    config_dict(
                        llm={
                            "provider": "ollama",
                            "model": "llama3.2:1b",
                            "base_url": DEFAULT_OLLAMA_URL,
                        }
                    ),
                )
            )
            provider = create_provider(config)
            self.assertIsInstance(provider, OllamaProvider)
            self.assertFalse(provider.is_remote)
            self.assertIn("Ollama local (llama3.2:1b)", provider.display_name)

    def test_ollama_generate_and_error_handling(self):
        provider = OllamaProvider(model="llama3.2:1b")
        payload = {"message": {"content": "Ohayo! I'm running locally."}}
        with mock.patch("app.providers.urllib.request.urlopen", return_value=FakeHttpResponse(payload)):
            self.assertEqual(provider.generate("sys", [], "hi"), "Ohayo! I'm running locally.")

        with mock.patch(
            "app.providers.urllib.request.urlopen",
            side_effect=urllib.error.URLError("connection refused"),
        ):
            with self.assertRaises(ProviderError) as caught:
                provider.generate("sys", [], "hi")
            self.assertIn("Ollama", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
