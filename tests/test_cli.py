from __future__ import annotations

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from app import cli
from app.assistant import Assistant
from app.config import load_config
from app.memory import MemoryStore
from app.providers import DemoProvider, OpenRouterProvider, create_provider
from app.speech import SpeechGateway, SpeechUnavailable, TtsError
from tests.helpers import FakeTtsAdapter, config_dict, write_config


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "project"
        self.home = Path(self._tmp.name) / "home"
        self.home.mkdir()
        self.config_path = write_config(self.root, config_dict(llm={"provider": "openrouter", "model": "openrouter/free"}))

    def test_main_runs_demo_mode_conversation_loop(self):
        inputs = iter(["/help", "hello", "/status", "/exit"])
        output_lines = []

        def fake_input(prompt):
            output_lines.append(prompt)
            try:
                return next(inputs)
            except StopIteration:
                raise EOFError

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OPENROUTER_API_KEY", None)
            code = cli.main(
                ["--config", str(self.config_path), "--terminal"],
                input_fn=fake_input,
                output=output_lines.append,
                home=self.home,
            )
        self.assertEqual(code, 0)
        transcript = "\n".join(output_lines)
        self.assertIn("Jiya - Phase 3 assistant", transcript)
        self.assertIn("Local Demo mode", transcript)
        self.assertIn("TTS: text-only", transcript)
        self.assertIn("STT: off", transcript)
        self.assertIn("/clear-history", transcript)
        self.assertIn("Demo mode reply", transcript)
        self.assertIn("Saved memories: 0", transcript)
        self.assertIn("Bye for now", transcript)

        # The demo exchange was saved locally in SQLite.
        config = load_config(self.config_path)
        store = MemoryStore(config.memory.database_path)
        self.assertEqual(store.history_count(), 2)

    def test_main_handles_eof_gracefully(self):
        output_lines = []

        def fake_input(prompt):
            raise EOFError

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OPENROUTER_API_KEY", None)
            code = cli.main(
                ["--config", str(self.config_path)],
                input_fn=fake_input,
                output=output_lines.append,
                home=self.home,
            )
        self.assertEqual(code, 0)
        self.assertIn("Goodbye", "\n".join(output_lines))

    def test_missing_config_prints_friendly_error_and_exits_one(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            code = cli.main(["--config", str(self.root / "config" / "missing.json")], home=self.home)
        self.assertEqual(code, 1)
        self.assertIn("Configuration problem", stderr.getvalue())
        self.assertIn("couldn't find", stderr.getvalue())

    def test_invalid_config_prints_friendly_error(self):
        config_path = write_config(self.root, config_dict(llm={"provider": "invalid"}), name="bad.json")
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            code = cli.main(["--config", str(config_path)], home=self.home)
        self.assertEqual(code, 1)
        self.assertIn("llm.provider", stderr.getvalue())

    def test_startup_migrates_legacy_files_from_home(self):
        (self.home / ".jiya_memory.jsonl").write_text(
            '{"date":"2026-12-22 21:41","user":"hello old Jiya","jiya":"Hi!"}\n', encoding="utf-8"
        )
        output_lines = []

        def fake_input(prompt):
            return "/exit"

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OPENROUTER_API_KEY", None)
            code = cli.main(
                ["--config", str(self.config_path)],
                input_fn=fake_input,
                output=output_lines.append,
                home=self.home,
            )
        self.assertEqual(code, 0)
        transcript = "\n".join(output_lines)
        self.assertIn("Imported 2 old chat messages", transcript)
        config = load_config(self.config_path)
        store = MemoryStore(config.memory.database_path)
        self.assertEqual(store.history_count(), 2)

    def test_set_key_saves_to_dotenv_only_and_never_prints_it(self):
        secret = "sk-or-v1-cli-secret-1234567890"
        stdout = io.StringIO()
        with mock.patch("app.cli.getpass.getpass", return_value=secret), redirect_stdout(stdout):
            code = cli.set_api_key_interactive(str(self.config_path))
        self.assertEqual(code, 0)
        text = stdout.getvalue()
        self.assertNotIn(secret, text)
        self.assertIn("saved to .env", text.lower())
        env_path = self.root / ".env"
        self.assertTrue(env_path.exists())
        self.assertIn(f"OPENROUTER_API_KEY={secret}", env_path.read_text(encoding="utf-8"))

        # It is not stored in the SQLite database or config.
        db_path = self.root / "data" / "test_memory.sqlite3"
        if db_path.exists():
            self.assertNotIn(secret.encode(), db_path.read_bytes())
        self.assertNotIn(secret, self.config_path.read_text(encoding="utf-8"))

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OPENROUTER_API_KEY", None)
            provider = create_provider(load_config(self.config_path))
        self.assertIsInstance(provider, OpenRouterProvider)
        self.assertNotIn(secret, provider.details)

    def test_set_key_blank_cancels_without_writing_env(self):
        stdout = io.StringIO()
        with mock.patch("app.cli.getpass.getpass", return_value="  "), redirect_stdout(stdout):
            code = cli.set_api_key_interactive(str(self.config_path))
        self.assertEqual(code, 1)
        self.assertFalse((self.root / ".env").exists())
        self.assertIn("Nothing was changed", stdout.getvalue())

    def test_set_key_with_spaces_is_rejected(self):
        stdout = io.StringIO()
        with mock.patch("app.cli.getpass.getpass", return_value="bad key with spaces"), redirect_stdout(stdout):
            code = cli.set_api_key_interactive(str(self.config_path))
        self.assertEqual(code, 1)
        self.assertFalse((self.root / ".env").exists())


class SpeechGatewayTests(unittest.TestCase):
    def test_speech_off_gives_clear_text_only_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = load_config(write_config(Path(tmp)))
            gateway = SpeechGateway(config.speech)
            status = gateway.status()
            self.assertFalse(status.tts_available)
            self.assertFalse(status.stt_available)
            self.assertIn("Voice output is off", status.reason)
            with self.assertRaises(SpeechUnavailable):
                gateway.speak("hello")
            with self.assertRaises(SpeechUnavailable) as caught:
                gateway.listen()
            self.assertIn("microphone", str(caught.exception).lower())
            self.assertIn("no audio is recorded", str(caught.exception).lower())


class VoiceCliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "project"
        self.home = Path(self._tmp.name) / "home"
        self.home.mkdir()
        self.config_path = write_config(self.root, config_dict(llm={"provider": "demo", "model": ""}))
        self.voice_config_path = write_config(
            self.root,
            config_dict(
                llm={"provider": "demo", "model": ""},
                speech={
                    "tts_enabled": True,
                    "tts_provider": "windows_sapi",
                    "voice_id": "Microsoft Zira Desktop",
                },
            ),
            name="assistant_voice.json",
        )

    def make_fake_gateway(self, config_path, *, synth_error=None, retain_audio=False):
        config = load_config(config_path)
        adapter = FakeTtsAdapter(synth_error=synth_error)
        played = []

        def player(path):
            played.append(Path(path))

        gateway = SpeechGateway(
            config.speech,
            adapter=adapter,
            player=player,
        )
        return config, gateway, adapter, played

    def test_run_voice_test_speaks_english_and_japanese_expression_line(self):
        config, gateway, adapter, played = self.make_fake_gateway(self.voice_config_path)
        lines = []
        errors = []
        text = "Hello! Ohayo! Yatta! Sugoi! This is Jiya's voice test."
        code = cli.run_voice_test(
            config,
            text,
            output=lines.append,
            error_output=errors.append,
            speech=gateway,
        )
        self.assertEqual(code, 0)
        self.assertEqual(errors, [])
        transcript = "\n".join(lines)
        self.assertIn("TTS: on - fake_local (local)", transcript)
        self.assertIn("generic Windows preset", transcript)
        self.assertIn("never sent online", transcript)
        self.assertIn("Temporary WAV was deleted after playback", transcript)
        self.assertIn(text, transcript)
        self.assertEqual(len(adapter.calls), 1)
        self.assertEqual(adapter.calls[0]["text"], text)
        self.assertEqual(adapter.calls[0]["voice_id"], "Microsoft Zira Desktop")
        self.assertEqual(adapter.calls[0]["speed"], 1.0)
        self.assertEqual(len(played), 1)
        self.assertFalse(played[0].exists())

    def test_main_say_option_speaks_without_database_or_provider(self):
        config, gateway, adapter, played = self.make_fake_gateway(self.voice_config_path)
        lines = []
        with mock.patch("app.cli.SpeechGateway", return_value=gateway):
            code = cli.main(
                ["--config", str(self.voice_config_path), "--say", "Hello! Yatta! This is Jiya."],
                output=lines.append,
                home=self.home,
            )
        self.assertEqual(code, 0)
        transcript = "\n".join(lines)
        self.assertIn("Played locally with", transcript)
        self.assertIn("This is Jiya.", transcript)
        self.assertEqual(len(adapter.calls), 1)
        self.assertEqual(len(played), 1)
        self.assertFalse((self.root / "data" / "test_memory.sqlite3").exists())

    def test_say_when_tts_is_off_reports_text_only_and_returns_one(self):
        lines = []
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            code = cli.main(
                ["--config", str(self.config_path), "--say", "Hello from Jiya."],
                output=lines.append,
                home=self.home,
            )
        self.assertEqual(code, 1)
        self.assertIn("TTS: text-only", "\n".join(lines))
        self.assertIn("Text-only result: Hello from Jiya.", stderr.getvalue())
        self.assertIn("voice output is unavailable", stderr.getvalue())
        self.assertFalse((self.root / "data" / "test_memory.sqlite3").exists())

    def test_say_and_no_voice_together_is_a_friendly_error(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            code = cli.main(
                ["--config", str(self.voice_config_path), "--say", "Hello", "--no-voice"],
                home=self.home,
            )
        self.assertEqual(code, 2)
        self.assertIn("not both", stderr.getvalue())

    def test_no_voice_forces_text_only_even_when_config_enables_tts(self):
        config, gateway, adapter, played = self.make_fake_gateway(self.voice_config_path)

        def fake_factory(settings, *, force_text_only=False):
            self.assertTrue(force_text_only)
            return SpeechGateway(
                settings,
                adapter=adapter,
                player=played.append,
                force_text_only=force_text_only,
            )

        inputs = iter(["hello", "/exit"])
        lines = []
        with mock.patch("app.cli.SpeechGateway", side_effect=fake_factory):
            code = cli.main(
                ["--config", str(self.voice_config_path), "--no-voice"],
                input_fn=lambda prompt: next(inputs),
                output=lines.append,
                home=self.home,
            )
        self.assertEqual(code, 0)
        transcript = "\n".join(lines)
        self.assertIn("TTS: text-only", transcript)
        self.assertIn("--no-voice", transcript)
        self.assertEqual(adapter.calls, [])
        self.assertEqual(played, [])
        self.assertIn("Demo mode reply", transcript)

    def test_interactive_chat_speaks_reply_only_and_not_commands(self):
        config, gateway, adapter, played = self.make_fake_gateway(self.voice_config_path)
        inputs = iter(["hello", "/help", "/status", "/exit"])
        lines = []
        with mock.patch("app.cli.SpeechGateway", return_value=gateway):
            code = cli.main(
                ["--config", str(self.voice_config_path)],
                input_fn=lambda prompt: next(inputs),
                output=lines.append,
                home=self.home,
            )
        self.assertEqual(code, 0)
        transcript = "\n".join(lines)
        self.assertIn("TTS: on - fake_local (local)", transcript)
        self.assertIn("TTS: on - fake_local (local), voice: Microsoft Zira Desktop", transcript)
        self.assertEqual(len(adapter.calls), 1)
        self.assertIn("Demo mode reply", adapter.calls[0]["text"])
        self.assertNotIn("/clear-history", adapter.calls[0]["text"])
        self.assertEqual(len(played), 1)
        self.assertFalse(played[0].exists())

    def test_voice_failure_falls_back_to_text_and_is_not_retried_every_turn(self):
        config, gateway, adapter, played = self.make_fake_gateway(
            self.voice_config_path,
            synth_error=TtsError("simulated voice failure"),
        )
        inputs = iter(["hello", "how are you", "/exit"])
        lines = []
        with mock.patch("app.cli.SpeechGateway", return_value=gateway):
            code = cli.main(
                ["--config", str(self.voice_config_path)],
                input_fn=lambda prompt: next(inputs),
                output=lines.append,
                home=self.home,
            )
        self.assertEqual(code, 0)
        transcript = "\n".join(lines)
        self.assertIn("Voice output failed, so replies will stay text-only", transcript)
        self.assertIn("simulated voice failure", transcript)
        self.assertIn("I'm running fine in local Demo mode", transcript)
        self.assertEqual(len(adapter.calls), 1)
        self.assertEqual(played, [])

    def test_retained_audio_path_is_reported_to_user(self):
        retained_path = write_config(
            self.root,
            config_dict(
                llm={"provider": "demo", "model": ""},
                speech={
                    "tts_enabled": True,
                    "tts_provider": "windows_sapi",
                    "voice_id": "Microsoft Zira Desktop",
                    "retain_audio": True,
                },
            ),
            name="assistant_voice_keep.json",
        )
        config, gateway, adapter, played = self.make_fake_gateway(retained_path)
        inputs = iter(["hello", "/exit"])
        lines = []
        with mock.patch("app.cli.SpeechGateway", return_value=gateway):
            code = cli.main(
                ["--config", str(retained_path)],
                input_fn=lambda prompt: next(inputs),
                output=lines.append,
                home=self.home,
            )
        self.assertEqual(code, 0)
        transcript = "\n".join(lines)
        self.assertIn("Saved local audio:", transcript)
        self.assertEqual(len(played), 1)
        self.assertTrue(played[0].exists())
        self.assertEqual(played[0].suffix, ".wav")


if __name__ == "__main__":
    unittest.main()
