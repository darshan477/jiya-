"""Offline tests for app/web.py (Jiya Web Avatar HTTP server and API)."""

from __future__ import annotations

import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from app.assistant import Assistant
from app.config import load_config
from app.memory import MemoryStore
from app.providers import DemoProvider
from app.speech import SpeechGateway
from app.web import JiyaWebServer
from tests.helpers import FakeTtsAdapter, config_dict, write_config


class WebServerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "project"
        self.web_root = self.root / "web"
        self.web_root.mkdir(parents=True)
        (self.web_root / "index.html").write_text("<html><body>Jiya Web</body></html>", encoding="utf-8")

        config_path = write_config(
            self.root,
            config_dict(
                speech={
                    "tts_enabled": True,
                    "tts_provider": "windows_sapi",
                    "voice_id": "Microsoft Zira Desktop",
                    "speed": 1.0,
                    "output_folder": "output",
                    "stt_enabled": False,
                    "stt_provider": "none",
                    "push_to_talk": True,
                    "retain_audio": False,
                }
            ),
        )
        self.config = load_config(config_path)
        self.memory = MemoryStore(self.config.memory.database_path)
        self.tts = FakeTtsAdapter()
        self.gateway = SpeechGateway(self.config.speech, adapter=self.tts)
        self.assistant = Assistant(
            self.config,
            self.memory,
            DemoProvider(self.config.assistant.name),
            speech=self.gateway,
        )
        self.server = JiyaWebServer(self.assistant, port=0, web_root=self.web_root)
        self.server.start_background()
        self.addCleanup(self.server.close)

    def test_serves_index_and_blocks_traversal(self):
        with urllib.request.urlopen(self.server.url, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("Jiya Web", resp.read().decode("utf-8"))

        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(self.server.url + "../config/assistant.json", timeout=5)
        self.assertIn(caught.exception.code, (403, 404))

    def test_status_chat_and_tts_endpoints(self):
        with urllib.request.urlopen(self.server.url + "api/health", timeout=5) as resp:
            health = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(health["status"], "ok")
        self.assertEqual(health["name"], "Jiya")

        with urllib.request.urlopen(self.server.url + "api/status", timeout=5) as resp:
            status = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(status["name"], "Jiya")
        self.assertTrue(status["tts_available"])

        req = urllib.request.Request(
            self.server.url + "api/chat",
            data=json.dumps({"text": "hello"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            chat = json.loads(resp.read().decode("utf-8"))
        self.assertIn("Demo mode", chat["reply"])

        tts_req = urllib.request.Request(
            self.server.url + "api/tts",
            data=json.dumps({"text": "Ohayo!"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(tts_req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertTrue(resp.read().startswith(b"RIFF"))
