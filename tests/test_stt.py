"""Offline tests for Phase 3 push-to-talk STT adapter, gateway, and /listen CLI."""

from __future__ import annotations

import base64
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import cli
from app.assistant import Assistant
from app.config import load_config
from app.memory import MemoryStore
from app.providers import DemoProvider
from app.speech import (
    LISTEN_STATE_LISTENING,
    LISTEN_STATE_STARTING,
    SpeechGateway,
    SpeechUnavailable,
    SttError,
    WindowsSapiStt,
    create_stt_adapter,
    format_speech_status_lines,
)
from app.speech.stt_windows import parse_listener_output
from tests.helpers import FakeSttAdapter, config_dict, write_config


class _FakeProcess:
    def __init__(self, stdout: str = "", stderr: str = "", returncode: int = 0):
        self._stdout = stdout
        self._stderr = stderr
        self.returncode = returncode
        self.killed = False

    def communicate(self):
        return self._stdout, self._stderr

    def kill(self):
        self.killed = True


class ParseListenerOutputTests(unittest.TestCase):
    def test_parses_transcript_states_and_metadata(self):
        encoded = base64.b64encode("Hello Jiya!".encode("utf-8")).decode("ascii")
        stdout = "\n".join(
            [
                "\ufeffSTT_STATE=STARTING",
                "STT_STATE=LISTENING",
                f"STT_TEXT_B64={encoded}",
                "STT_CONFIDENCE=0.875",
                "STT_DURATION=2.34",
            ]
        )
        states: list[str] = []
        result = parse_listener_output(stdout, "", 0, state_callback=states.append)
        self.assertEqual(states, [LISTEN_STATE_STARTING, LISTEN_STATE_LISTENING])
        self.assertEqual(result.provider, "windows_sapi")
        self.assertEqual(result.text, "Hello Jiya!")
        self.assertAlmostEqual(result.confidence, 0.875)
        self.assertAlmostEqual(result.duration_seconds, 2.34)
        self.assertFalse(result.empty)

    def test_empty_result_is_not_an_error(self):
        stdout = "STT_STATE=STARTING\nSTT_STATE=LISTENING\nSTT_EMPTY=1\nSTT_DURATION=8.00\n"
        result = parse_listener_output(stdout, "", 0)
        self.assertTrue(result.empty)
        self.assertEqual(result.text, "")
        self.assertAlmostEqual(result.duration_seconds, 8.0)

    def test_nonzero_exit_raises_friendly_error(self):
        stderr = "STT_ERROR=No microphone available\n"
        with self.assertRaises(SttError) as caught:
            parse_listener_output("", stderr, 1)
        self.assertIn("Typed chat still works", str(caught.exception))

    def test_invalid_base64_raises_friendly_error(self):
        stdout = "STT_TEXT_B64=%%%not-base64%%%\n"
        with self.assertRaises(SttError) as caught:
            parse_listener_output(stdout, "", 0)
        self.assertIn("couldn't be read", str(caught.exception))

    def test_broken_state_callback_does_not_fail_listening(self):
        encoded = base64.b64encode("testing".encode("utf-8")).decode("ascii")
        stdout = f"STT_STATE=STARTING\nSTT_STATE=LISTENING\nSTT_TEXT_B64={encoded}\n"

        def bad_callback(_state: str) -> None:
            raise RuntimeError("boom")

        result = parse_listener_output(stdout, "", 0, state_callback=bad_callback)
        self.assertEqual(result.text, "testing")


class WindowsSapiSttAdapterTests(unittest.TestCase):
    def test_listen_uses_popen_factory_and_returns_result(self):
        captured: dict[str, object] = {}
        encoded = base64.b64encode("Ohayo Jiya".encode("utf-8")).decode("ascii")
        stdout = f"STT_STATE=STARTING\nSTT_STATE=LISTENING\nSTT_TEXT_B64={encoded}\nSTT_DURATION=1.50\n"

        def fake_popen(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["env"] = kwargs["env"]
            return _FakeProcess(stdout=stdout, returncode=0)

        adapter = WindowsSapiStt(
            powershell_path="C:/Fake/powershell.exe",
            popen_factory=fake_popen,
            max_listen_seconds=6.5,
        )
        states: list[str] = []
        result = adapter.listen(state_callback=states.append)
        self.assertEqual(result.text, "Ohayo Jiya")
        self.assertEqual(states, [LISTEN_STATE_STARTING, LISTEN_STATE_LISTENING])
        self.assertEqual(captured["cmd"][0], "C:/Fake/powershell.exe")
        self.assertEqual(captured["env"]["JIYA_STT_MAX_SECONDS"], "6.50")

    def test_missing_powershell_raises_stt_error(self):
        adapter = WindowsSapiStt(powershell_path=None)
        with mock.patch("app.speech.stt_windows.shutil.which", return_value=None):
            with mock.patch("app.speech.stt_windows.Path.is_file", return_value=False):
                with self.assertRaises(SttError) as caught:
                    adapter.listen()
        self.assertIn("PowerShell", str(caught.exception))


class GatewayAndCliSttTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "project"
        self.config_path = write_config(
            self.root,
            config_dict(
                speech={
                    "tts_enabled": False,
                    "tts_provider": "none",
                    "stt_enabled": True,
                    "stt_provider": "windows_sapi",
                    "push_to_talk": True,
                    "max_listen_seconds": 7,
                }
            ),
        )
        self.config = load_config(self.config_path)

    def test_create_stt_adapter_supports_windows_sapi_and_none(self):
        self.assertIsInstance(create_stt_adapter(self.config.speech), WindowsSapiStt)
        off_config = load_config(
            write_config(
                self.root,
                config_dict(speech={"stt_enabled": False, "stt_provider": "none"}),
                name="off.json",
            )
        )
        self.assertIsNone(create_stt_adapter(off_config.speech))

    def test_gateway_status_and_listen_with_fake_stt(self):
        fake = FakeSttAdapter(text="hello from mic")
        gateway = SpeechGateway(self.config.speech, stt_adapter=fake)
        status = gateway.status()
        self.assertTrue(status.stt_available)
        self.assertEqual(status.stt_provider, "fake_stt")
        lines = "\n".join(format_speech_status_lines(status))
        self.assertIn("STT: on (push-to-talk)", lines)
        self.assertIn("never saved to disk", lines)

        states: list[str] = []
        result = gateway.listen(state_callback=states.append)
        self.assertEqual(result.text, "hello from mic")
        self.assertEqual(states, [LISTEN_STATE_STARTING, LISTEN_STATE_LISTENING])
        self.assertEqual(fake.calls, 1)

    def test_gateway_wraps_stt_error_as_speech_unavailable(self):
        fake = FakeSttAdapter(error=SttError("No mic found."))
        gateway = SpeechGateway(self.config.speech, stt_adapter=fake)
        with self.assertRaises(SpeechUnavailable) as caught:
            gateway.listen()
        self.assertIn("No mic found", str(caught.exception))

    def test_cli_listen_shows_state_and_sends_transcript_to_chat(self):
        fake = FakeSttAdapter(text="hello")
        memory = MemoryStore(self.config.memory.database_path)
        gateway = SpeechGateway(self.config.speech, stt_adapter=fake)
        assistant = Assistant(self.config, memory, DemoProvider(self.config), speech=gateway)

        prompts = iter(["/listen", "/exit"])
        lines: list[str] = []
        code = cli.run_chat(assistant, input_fn=lambda _p: next(prompts), output=lines.append)
        self.assertEqual(code, 0)
        transcript = "\n".join(lines)
        self.assertIn("[Mic: starting...]", transcript)
        self.assertIn("[Mic: LISTENING - speak now, pause when done]", transcript)
        self.assertIn("[Mic: stopped]", transcript)
        self.assertIn("You (voice): hello", transcript)
        self.assertIn("Demo mode", transcript)
        self.assertEqual(memory.history_count(), 2)

    def test_cli_listen_empty_and_unavailable_keep_chat_alive(self):
        empty_fake = FakeSttAdapter(text="", empty=True)
        memory = MemoryStore(self.config.memory.database_path)
        gateway = SpeechGateway(self.config.speech, stt_adapter=empty_fake)
        assistant = Assistant(self.config, memory, DemoProvider(self.config), speech=gateway)

        prompts = iter(["/listen", "typed message", "/exit"])
        lines: list[str] = []
        code = cli.run_chat(assistant, input_fn=lambda _p: next(prompts), output=lines.append)
        self.assertEqual(code, 0)
        transcript = "\n".join(lines)
        self.assertIn("didn't hear any words", transcript)
        self.assertIn("Demo mode reply", transcript)

        err_fake = FakeSttAdapter(error=SttError("mic unplugged"))
        err_gateway = SpeechGateway(self.config.speech, stt_adapter=err_fake)
        err_assistant = Assistant(self.config, memory, DemoProvider(self.config), speech=err_gateway)
        prompts = iter(["/listen", "/exit"])
        err_lines: list[str] = []
        code = cli.run_chat(err_assistant, input_fn=lambda _p: next(prompts), output=err_lines.append)
        self.assertEqual(code, 0)
        self.assertIn("mic unplugged", "\n".join(err_lines))
