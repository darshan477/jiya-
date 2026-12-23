from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app.config import load_config
from app.speech import (
    DEFAULT_KOKORO_VOICE,
    KokoroTts,
    SpeechGateway,
    SpeechUnavailable,
    TtsError,
    create_tts_adapter,
    format_speech_status_lines,
)
from tests.helpers import config_dict, write_config


WORKER_PATH = Path(__file__).resolve().parent.parent / "app" / "speech" / "kokoro_worker.py"


def write_wav(path: Path, *, seconds: float = 0.5, rate: int = 24000) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = int(seconds * rate)
    with wave.open(str(path), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(rate)
        wav_file.writeframes(b"\x00\x00" * frames)


def fake_kokoro_runner(calls, *, voices=("af_heart", "af_nicole"), wav_seconds=0.5):
    def runner(command, **kwargs):
        calls.append({"command": list(command), "kwargs": dict(kwargs)})
        action = command[2]
        if action == "list":
            return SimpleNamespace(
                returncode=0,
                stdout="".join(f"VOICE={name}\n" for name in voices),
                stderr="",
            )
        if action == "synthesize":
            output = Path(command[command.index("--output") + 1])
            write_wav(output, seconds=wav_seconds)
            voice = command[command.index("--voice") + 1]
            return SimpleNamespace(returncode=0, stdout=f"VOICE={voice}\n", stderr="")
        raise AssertionError(f"unexpected worker action: {action}")

    return runner


class KokoroAdapterTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.python_path = self.root / "venv" / "python.exe"
        self.model_path = self.root / "models" / "kokoro" / "kokoro-v1.0.onnx"
        self.voices_path = self.root / "models" / "kokoro" / "voices-v1.0.bin"
        for path in (self.python_path, self.model_path, self.voices_path):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"placeholder")

    def make_adapter(self, runner, **kwargs):
        return KokoroTts(
            python_path=self.python_path,
            model_path=self.model_path,
            voices_path=self.voices_path,
            worker_path=WORKER_PATH,
            runner=runner,
            **kwargs,
        )

    def test_factory_builds_kokoro_adapter(self):
        path = write_config(
            self.root,
            config_dict(
                speech={
                    "tts_enabled": True,
                    "tts_provider": "kokoro",
                    "voice_id": "af_nicole",
                    "speed": 0.95,
                }
            ),
        )
        config = load_config(path)
        self.assertEqual(config.speech.tts_provider, "kokoro")
        adapter = create_tts_adapter(config.speech)
        self.assertIsInstance(adapter, KokoroTts)
        self.assertEqual(adapter.provider_name, "kokoro")
        self.assertTrue(adapter.is_local)

    def test_list_voices_runs_worker_parses_deduplicates_and_caches(self):
        calls = []

        def runner(command, **kwargs):
            calls.append((command, kwargs))
            return SimpleNamespace(
                returncode=0,
                stdout=(
                    "\ufeffVOICE=af_heart\n"
                    "VOICE=af_nicole\n"
                    "VOICE=AF_HEART\n"
                    "unrelated output\n"
                ),
                stderr="",
            )

        with mock.patch.dict("os.environ", {"OPENROUTER_API_KEY": "should-not-leak"}):
            adapter = self.make_adapter(runner)
            self.assertEqual(adapter.list_voices(), ["af_heart", "af_nicole"])
            self.assertEqual(adapter.list_voices(), ["af_heart", "af_nicole"])

        self.assertEqual(len(calls), 1)
        command, kwargs = calls[0]
        self.assertEqual(
            command,
            [str(self.python_path), str(WORKER_PATH), "list", "--voices", str(self.voices_path)],
        )
        self.assertEqual(kwargs["encoding"], "utf-8")
        self.assertEqual(kwargs["timeout"], 30.0)
        self.assertTrue(kwargs["capture_output"])
        self.assertNotIn("input", kwargs)
        self.assertNotIn("OPENROUTER_API_KEY", kwargs["env"])
        self.assertEqual(kwargs["env"]["PYTHONIOENCODING"], "utf-8")

    def test_list_voices_failure_uses_stable_worker_error_line(self):
        def runner(command, **kwargs):
            return SimpleNamespace(
                returncode=1,
                stdout="",
                stderr="noisy warning\nKOKORO_ERROR: Kokoro voices file was not found: x.bin\n",
            )

        adapter = self.make_adapter(runner)
        with self.assertRaises(TtsError) as caught:
            adapter.list_voices()
        message = str(caught.exception)
        self.assertIn("couldn't list its voices", message)
        self.assertIn("Kokoro voices file was not found: x.bin", message)
        self.assertIn("Text-only mode still works", message)
        self.assertIsNone(adapter._voices_cache)

    def test_list_voices_with_no_voices_is_friendly(self):
        adapter = self.make_adapter(
            lambda command, **kwargs: SimpleNamespace(returncode=0, stdout="", stderr="")
        )
        with self.assertRaises(TtsError) as caught:
            adapter.list_voices()
        self.assertIn("no usable voices", str(caught.exception))

    def test_missing_runtime_or_models_is_friendly_and_never_runs_worker(self):
        never = mock.Mock(side_effect=AssertionError("runner must not be called"))
        missing_python = KokoroTts(
            python_path=self.root / "missing-python.exe",
            model_path=self.model_path,
            voices_path=self.voices_path,
            worker_path=WORKER_PATH,
            runner=never,
        )
        with self.assertRaises(TtsError) as caught:
            missing_python.list_voices()
        message = str(caught.exception)
        self.assertIn("runtime wasn't found", message)
        self.assertIn("Text-only mode still works", message)

        missing_model = KokoroTts(
            python_path=self.python_path,
            model_path=self.root / "missing.onnx",
            voices_path=self.voices_path,
            worker_path=WORKER_PATH,
            runner=never,
        )
        with self.assertRaises(TtsError) as caught:
            missing_model.synthesize("Hello", self.root / "out" / "x.wav")
        self.assertIn("model files are missing", str(caught.exception))
        self.assertIn("windows_sapi", str(caught.exception))
        never.assert_not_called()

    def test_synthesize_passes_text_via_stdin_not_command_line_and_validates_wav(self):
        output_path = self.root / "voice_output" / "reply.wav"
        text = 'Hello "Jiya"! Ohayo! <tag> & 100% line1\nline2'
        calls = []
        with mock.patch.dict("os.environ", {"OPENROUTER_API_KEY": "should-not-leak"}):
            adapter = self.make_adapter(fake_kokoro_runner(calls))
            result = adapter.synthesize(
                text,
                output_path,
                voice_id="af_nicole",
                speed=0.95,
            )

        self.assertEqual(len(calls), 1)
        command = calls[0]["command"]
        kwargs = calls[0]["kwargs"]
        self.assertEqual(command[2], "synthesize")
        self.assertIn("--model", command)
        self.assertEqual(command[command.index("--model") + 1], str(self.model_path))
        self.assertEqual(command[command.index("--voices") + 1], str(self.voices_path))
        self.assertEqual(command[command.index("--voice") + 1], "af_nicole")
        self.assertEqual(command[command.index("--speed") + 1], "0.95")
        self.assertEqual(command[command.index("--lang") + 1], "en-us")
        self.assertEqual(command[command.index("--output") + 1], str(output_path.resolve()))
        self.assertNotIn(text, " ".join(command))
        self.assertEqual(kwargs["input"], text)
        self.assertNotIn("OPENROUTER_API_KEY", kwargs["env"])
        self.assertEqual(result.provider, "kokoro")
        self.assertEqual(result.voice_id, "af_nicole")
        self.assertEqual(result.audio_path, output_path)
        self.assertAlmostEqual(result.duration_seconds, 0.5, places=2)
        self.assertTrue(output_path.exists())

    def test_blank_voice_uses_default_af_nicole(self):
        calls = []
        adapter = self.make_adapter(fake_kokoro_runner(calls))
        result = adapter.synthesize("Hello", self.root / "out" / "default.wav", voice_id="", speed=1.0)
        command = calls[0]["command"]
        self.assertEqual(command[command.index("--voice") + 1], DEFAULT_KOKORO_VOICE)
        self.assertEqual(command[command.index("--speed") + 1], "1")
        self.assertEqual(result.voice_id, "af_nicole")

    def test_worker_failure_cleans_partial_wav_and_reports_message(self):
        output_path = self.root / "out" / "failed.wav"

        def runner(command, **kwargs):
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"partial")
            return SimpleNamespace(
                returncode=1,
                stdout="",
                stderr="KOKORO_ERROR: The voice 'ghost' isn't in Kokoro's voices file.\n",
            )

        adapter = self.make_adapter(runner)
        with self.assertRaises(TtsError) as caught:
            adapter.synthesize("Hello", output_path, voice_id="ghost")
        message = str(caught.exception)
        self.assertIn("couldn't generate audio", message)
        self.assertIn("ghost", message)
        self.assertIn("shown as text", message)
        self.assertFalse(output_path.exists())

    def test_unreadable_or_empty_wav_is_rejected_and_removed(self):
        for label, writer, expected in (
            ("garbage", lambda path: path.write_bytes(b"not a wav file"), "readable WAV"),
            ("empty", lambda path: write_wav(path, seconds=0), "empty audio file"),
        ):
            with self.subTest(label=label):
                output_path = self.root / "out" / f"bad_{label}.wav"

                def runner(command, **kwargs):
                    output = Path(command[command.index("--output") + 1])
                    output.parent.mkdir(parents=True, exist_ok=True)
                    writer(output)
                    return SimpleNamespace(returncode=0, stdout="VOICE=af_nicole\n", stderr="")

                adapter = self.make_adapter(runner)
                with self.assertRaises(TtsError) as caught:
                    adapter.synthesize("Hello", output_path)
                self.assertIn(expected, str(caught.exception))
                self.assertFalse(output_path.exists())

    def test_timeout_and_empty_text_are_friendly(self):
        output_path = self.root / "out" / "slow.wav"

        def timeout_runner(command, **kwargs):
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])

        adapter = self.make_adapter(timeout_runner, timeout_seconds=5.0)
        with self.assertRaises(TtsError) as caught:
            adapter.synthesize("Hello", output_path)
        self.assertIn("took too long", str(caught.exception))
        self.assertIn("shown as text", str(caught.exception))
        self.assertFalse(output_path.exists())

        with self.assertRaises(TtsError) as empty:
            adapter.synthesize("   ", output_path)
        self.assertIn("no text", str(empty.exception).lower())

    def test_worker_script_reports_missing_files_as_single_friendly_error(self):
        missing = self.root / "missing"
        completed = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                str(WORKER_PATH),
                "list",
                "--voices",
                str(missing / "voices.bin"),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        self.assertEqual(completed.returncode, 1)
        self.assertIn("KOKORO_ERROR: Kokoro voices file was not found", completed.stderr)

        output_path = self.root / "out" / "never.wav"
        completed = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                str(WORKER_PATH),
                "synthesize",
                "--model",
                str(missing / "model.onnx"),
                "--voices",
                str(missing / "voices.bin"),
                "--output",
                str(output_path),
                "--voice",
                "af_nicole",
            ],
            input="Hello",
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        self.assertEqual(completed.returncode, 1)
        self.assertIn("KOKORO_ERROR: Kokoro model file was not found", completed.stderr)
        self.assertFalse(output_path.exists())


class KokoroGatewayTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.python_path = self.root / "venv" / "python.exe"
        self.model_path = self.root / "models" / "kokoro" / "kokoro-v1.0.onnx"
        self.voices_path = self.root / "models" / "kokoro" / "voices-v1.0.bin"
        for path in (self.python_path, self.model_path, self.voices_path):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"placeholder")

    def make_gateway(self, *, voice_id="af_nicole", calls=None):
        path = write_config(
            self.root,
            config_dict(
                speech={
                    "tts_enabled": True,
                    "tts_provider": "kokoro",
                    "voice_id": voice_id,
                    "speed": 0.95,
                    "output_folder": "voice_output",
                    "retain_audio": False,
                }
            ),
            name=f"assistant_{voice_id or 'blank'}.json",
        )
        config = load_config(path)
        calls = calls if calls is not None else []
        adapter = KokoroTts(
            python_path=self.python_path,
            model_path=self.model_path,
            voices_path=self.voices_path,
            worker_path=WORKER_PATH,
            runner=fake_kokoro_runner(calls),
        )
        played = []

        def player(audio_path):
            audio_path = Path(audio_path)
            played.append(
                {
                    "path": audio_path,
                    "existed": audio_path.exists(),
                    "bytes": audio_path.read_bytes() if audio_path.exists() else b"",
                }
            )

        gateway = SpeechGateway(config.speech, adapter=adapter, player=player)
        return config, gateway, adapter, played, calls

    def test_status_reports_kokoro_preset_honestly_and_speak_round_trip(self):
        config, gateway, adapter, played, calls = self.make_gateway()
        status = gateway.status()
        self.assertTrue(status.tts_available)
        self.assertFalse(status.stt_available)
        self.assertEqual(status.tts_provider, "kokoro")
        self.assertEqual(status.voice_id, "af_nicole")
        self.assertEqual(status.speed, 0.95)
        self.assertTrue(status.tts_local)
        self.assertIn("Kokoro-82M preset", status.voice_note)
        self.assertIn("not a custom-trained Jiya voice or a cloned anime character", status.voice_note)

        lines = "\n".join(format_speech_status_lines(status))
        self.assertIn("TTS: on - kokoro (local), voice: af_nicole, speed: 0.95", lines)
        self.assertIn("generated locally on this PC", lines)
        self.assertIn("never sent online", lines)
        self.assertIn("Kokoro-82M preset (Apache-2.0)", lines)
        self.assertIn("not a custom-trained Jiya voice or a cloned anime character", lines)
        self.assertIn("Temporary WAVs are deleted after playback", lines)
        self.assertIn("STT: off", lines)

        result = gateway.speak("Hello! Ehehe. It's Jiya.")
        self.assertTrue(result.played)
        self.assertFalse(result.retained)
        self.assertIsNone(result.audio_path)
        self.assertEqual(result.provider, "kokoro")
        self.assertEqual(result.voice_id, "af_nicole")
        self.assertAlmostEqual(result.duration_seconds, 0.5, places=2)
        self.assertEqual(len(played), 1)
        self.assertTrue(played[0]["existed"])
        self.assertTrue(played[0]["bytes"].startswith(b"RIFF"))
        self.assertFalse(played[0]["path"].exists())
        synth_calls = [call for call in calls if call["command"][2] == "synthesize"]
        self.assertEqual(len(synth_calls), 1)
        self.assertEqual(synth_calls[0]["kwargs"]["input"], "Hello! Ehehe. It's Jiya.")
        self.assertEqual(
            synth_calls[0]["command"][synth_calls[0]["command"].index("--voice") + 1],
            "af_nicole",
        )

    def test_missing_configured_kokoro_voice_falls_back_to_text_and_lists_voices(self):
        config, gateway, adapter, played, calls = self.make_gateway(voice_id="ghost_voice")
        status = gateway.status()
        self.assertFalse(status.tts_available)
        self.assertIn("Text-only fallback", status.reason)
        self.assertIn("ghost_voice", status.reason)
        self.assertIn("af_heart", status.reason)
        self.assertIn("af_nicole", status.reason)
        self.assertIn("Kokoro default voice", status.reason)
        with self.assertRaises(SpeechUnavailable):
            gateway.speak("hello")
        self.assertEqual(played, [])
        self.assertFalse(any(call["command"][2] == "synthesize" for call in calls))

    def test_missing_kokoro_runtime_gives_text_only_status(self):
        config = load_config(
            write_config(
                self.root,
                config_dict(speech={"tts_enabled": True, "tts_provider": "kokoro"}),
                name="missing_runtime.json",
            )
        )
        adapter = KokoroTts(
            python_path=self.root / "missing-python.exe",
            model_path=self.model_path,
            voices_path=self.voices_path,
            worker_path=WORKER_PATH,
        )
        gateway = SpeechGateway(config.speech, adapter=adapter, player=lambda path: None)
        status = gateway.status()
        self.assertFalse(status.tts_available)
        self.assertIn("Text-only fallback", status.reason)
        self.assertIn("runtime wasn't found", status.reason)
        self.assertIn("TTS: text-only", "\n".join(format_speech_status_lines(status)))
        with self.assertRaises(SpeechUnavailable):
            gateway.speak("hello")


if __name__ == "__main__":
    unittest.main()
