from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
import wave
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app.config import load_config
from app.speech import (
    MAX_TTS_TEXT_LENGTH,
    SpeechGateway,
    SpeechUnavailable,
    TtsError,
    WindowsSapiTts,
    create_tts_adapter,
    format_speech_status_lines,
    sapi_rate_for_speed,
)
from tests.helpers import FakeTtsAdapter, config_dict, write_config


def write_test_wav(path: Path, *, seconds: float = 0.5, rate: int = 22050) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = int(seconds * rate)
    with wave.open(str(path), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(rate)
        wav_file.writeframes(b"\x00\x00" * frames)


def speech_config(
    root: Path,
    *,
    speech_updates=None,
    name: str = "assistant.json",
):
    updates = {
        "tts_enabled": True,
        "tts_provider": "windows_sapi",
        "voice_id": "Microsoft Zira Desktop",
        "speed": 1.25,
        "output_folder": "voice_output",
        "retain_audio": False,
    }
    if speech_updates:
        updates.update(speech_updates)
    path = write_config(root, config_dict(speech=updates), name=name)
    return load_config(path)


class WindowsSapiAdapterTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_list_voices_reads_utf8_lines_deduplicates_and_caches(self):
        calls = []

        def fake_runner(command, **kwargs):
            calls.append((command, kwargs))
            return SimpleNamespace(
                returncode=0,
                stdout=(
                    "\ufeffVOICE=Microsoft Zira Desktop\n"
                    "VOICE=Microsoft David Desktop\n"
                    "VOICE=microsoft zira desktop\n"
                    "unrelated output\n"
                ),
                stderr="",
            )

        adapter = WindowsSapiTts(powershell_path="powershell.exe", runner=fake_runner)
        self.assertEqual(
            adapter.list_voices(),
            ["Microsoft Zira Desktop", "Microsoft David Desktop"],
        )
        self.assertEqual(
            adapter.list_voices(),
            ["Microsoft Zira Desktop", "Microsoft David Desktop"],
        )
        self.assertEqual(len(calls), 1)
        command, kwargs = calls[0]
        self.assertEqual(command[0], "powershell.exe")
        self.assertIn("-NoProfile", command)
        self.assertIn("-NonInteractive", command)
        self.assertIn("-EncodedCommand", command)
        self.assertEqual(kwargs["encoding"], "utf-8")
        self.assertEqual(kwargs["timeout"], 30.0)
        self.assertTrue(kwargs["capture_output"])

    def test_list_voices_failure_is_friendly(self):
        def fake_runner(command, **kwargs):
            return SimpleNamespace(
                returncode=1,
                stdout="",
                stderr="System.Speech is not available\nAt line:1 char:1\n+ Add-Type\n",
            )

        adapter = WindowsSapiTts(powershell_path="powershell.exe", runner=fake_runner)
        with self.assertRaises(TtsError) as caught:
            adapter.list_voices()
        message = str(caught.exception)
        self.assertIn("couldn't list its installed voices", message)
        self.assertIn("System.Speech is not available", message)
        self.assertIn("Text-only mode still works", message)

    def test_synthesize_passes_text_safely_and_validates_wav(self):
        output_path = self.root / "voice_output" / "sample.wav"
        text = 'Hello "Jiya"! Ohayō! Yatta! <tag> & 100% line1\nline2'
        captured = {}

        def fake_runner(command, **kwargs):
            env = kwargs["env"]
            text_path = Path(env["JIYA_TTS_TEXT_FILE"])
            captured["command_text"] = " ".join(command)
            captured["text_path"] = text_path
            captured["text_during_call"] = text_path.read_text(encoding="utf-8")
            captured["voice"] = env["JIYA_TTS_VOICE"]
            captured["rate"] = env["JIYA_TTS_RATE"]
            captured["output"] = Path(env["JIYA_TTS_OUTPUT_WAV"])
            self.assertNotIn(text, " ".join(command))
            write_test_wav(Path(env["JIYA_TTS_OUTPUT_WAV"]), seconds=0.5)
            return SimpleNamespace(
                returncode=0,
                stdout="VOICE=Microsoft Zira Desktop\n",
                stderr="",
            )

        adapter = WindowsSapiTts(powershell_path="powershell.exe", runner=fake_runner)
        result = adapter.synthesize(
            text,
            output_path,
            voice_id="Microsoft Zira Desktop",
            speed=1.5,
        )
        self.assertEqual(captured["text_during_call"], text)
        self.assertEqual(captured["voice"], "Microsoft Zira Desktop")
        self.assertEqual(captured["rate"], "5")
        self.assertEqual(captured["output"], output_path.resolve())
        self.assertFalse(captured["text_path"].exists())
        self.assertTrue(output_path.exists())
        self.assertEqual(result.provider, "windows_sapi")
        self.assertEqual(result.voice_id, "Microsoft Zira Desktop")
        self.assertEqual(result.audio_path, output_path)
        self.assertAlmostEqual(result.duration_seconds, 0.5, places=2)

    def test_synthesize_uses_output_voice_name_when_default_was_requested(self):
        output_path = self.root / "out" / "default.wav"

        def fake_runner(command, **kwargs):
            write_test_wav(Path(kwargs["env"]["JIYA_TTS_OUTPUT_WAV"]), seconds=0.25)
            return SimpleNamespace(returncode=0, stdout="VOICE=Microsoft David Desktop\n", stderr="")

        adapter = WindowsSapiTts(powershell_path="powershell.exe", runner=fake_runner)
        result = adapter.synthesize("Hello", output_path, voice_id="", speed=1.0)
        self.assertEqual(result.voice_id, "Microsoft David Desktop")
        self.assertAlmostEqual(result.duration_seconds, 0.25, places=2)

    def test_synthesis_failure_cleans_partial_wav_and_reports_error(self):
        output_path = self.root / "out" / "failed.wav"
        seen_text_path = {}

        def fake_runner(command, **kwargs):
            env = kwargs["env"]
            seen_text_path["path"] = Path(env["JIYA_TTS_TEXT_FILE"])
            Path(env["JIYA_TTS_OUTPUT_WAV"]).write_bytes(b"partial")
            return SimpleNamespace(
                returncode=1,
                stdout="",
                stderr=(
                    "The configured voice 'Missing Voice' is not installed or enabled.\n"
                    "At line:1 char:1\n+ throw\n"
                ),
            )

        adapter = WindowsSapiTts(powershell_path="powershell.exe", runner=fake_runner)
        with self.assertRaises(TtsError) as caught:
            adapter.synthesize("Hello", output_path, voice_id="Missing Voice", speed=1.0)
        message = str(caught.exception)
        self.assertIn("couldn't generate audio", message)
        self.assertIn("Missing Voice", message)
        self.assertIn("shown as text", message)
        self.assertFalse(output_path.exists())
        self.assertFalse(seen_text_path["path"].exists())

    def test_unreadable_or_empty_wav_is_rejected_and_removed(self):
        for payload, expected in ((b"not a wav file", "readable WAV"), (None, "readable WAV")):
            with self.subTest(payload=payload):
                output_path = self.root / "out" / f"bad_{payload is None}.wav"

                def fake_runner(command, **kwargs):
                    Path(kwargs["env"]["JIYA_TTS_OUTPUT_WAV"]).write_bytes(payload or b"")
                    return SimpleNamespace(returncode=0, stdout="VOICE=Microsoft Zira Desktop\n", stderr="")

                adapter = WindowsSapiTts(powershell_path="powershell.exe", runner=fake_runner)
                with self.assertRaises(TtsError) as caught:
                    adapter.synthesize("Hello", output_path)
                self.assertIn(expected, str(caught.exception))
                self.assertFalse(output_path.exists())

    def test_empty_audio_frames_are_rejected(self):
        output_path = self.root / "out" / "empty.wav"

        def fake_runner(command, **kwargs):
            write_test_wav(Path(kwargs["env"]["JIYA_TTS_OUTPUT_WAV"]), seconds=0)
            return SimpleNamespace(returncode=0, stdout="VOICE=Microsoft Zira Desktop\n", stderr="")

        adapter = WindowsSapiTts(powershell_path="powershell.exe", runner=fake_runner)
        with self.assertRaises(TtsError) as caught:
            adapter.synthesize("Hello", output_path)
        self.assertIn("empty audio", str(caught.exception))
        self.assertFalse(output_path.exists())

    def test_synthesis_timeout_and_empty_text_are_friendly(self):
        def timeout_runner(command, **kwargs):
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])

        adapter = WindowsSapiTts(
            powershell_path="powershell.exe",
            runner=timeout_runner,
            timeout_seconds=0.01,
        )
        with self.assertRaises(TtsError) as caught:
            adapter.synthesize("Hello", self.root / "out" / "slow.wav")
        self.assertIn("took too long", str(caught.exception))
        self.assertIn("shown as text", str(caught.exception))

        with self.assertRaises(TtsError) as empty:
            adapter.synthesize("   ", self.root / "out" / "empty.wav")
        self.assertIn("no text", str(empty.exception).lower())

    def test_missing_powershell_is_reported_with_text_fallback(self):
        tmp_missing = self.root / "no_windows_here"
        adapter = WindowsSapiTts(runner=mock.Mock(side_effect=AssertionError("must not run")))
        with mock.patch("app.speech.tts_windows.shutil.which", return_value=None):
            with mock.patch.dict(os.environ, {"SystemRoot": str(tmp_missing)}):
                with self.assertRaises(TtsError) as caught:
                    adapter.list_voices()
        self.assertIn("PowerShell 5.1 wasn't found", str(caught.exception))
        self.assertIn("Text-only mode still works", str(caught.exception))
        self.assertIsNone(adapter._voices_cache)

    def test_speed_maps_to_sapi_rate_and_clamps(self):
        self.assertEqual(sapi_rate_for_speed(0.5), -5)
        self.assertEqual(sapi_rate_for_speed(0.75), -2)
        self.assertEqual(sapi_rate_for_speed(1.0), 0)
        self.assertEqual(sapi_rate_for_speed(1.25), 2)
        self.assertEqual(sapi_rate_for_speed(1.5), 5)
        self.assertEqual(sapi_rate_for_speed(2.0), 10)
        self.assertEqual(sapi_rate_for_speed(0.01), -10)
        self.assertEqual(sapi_rate_for_speed(9.0), 10)


class TtsFactoryAndGatewayTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def make_gateway(self, *, speech_updates=None, voices=None, **adapter_kwargs):
        config = speech_config(self.root, speech_updates=speech_updates)
        adapter = FakeTtsAdapter(
            voices if voices is not None else ("Microsoft Zira Desktop", "Microsoft David Desktop"),
            **adapter_kwargs,
        )
        played = []

        def player(path):
            path = Path(path)
            played.append(
                {
                    "path": path,
                    "existed": path.exists(),
                    "bytes": path.read_bytes() if path.exists() else b"",
                }
            )

        gateway = SpeechGateway(config.speech, adapter=adapter, player=player)
        return config, gateway, adapter, played

    def test_factory_returns_windows_adapter_or_none(self):
        config = speech_config(self.root)
        adapter = create_tts_adapter(config.speech)
        self.assertIsInstance(adapter, WindowsSapiTts)
        off = replace(config.speech, tts_provider="none")
        self.assertIsNone(create_tts_adapter(off))
        bad = replace(config.speech, tts_provider="unknown_engine")
        with self.assertRaises(TtsError) as caught:
            create_tts_adapter(bad)
        self.assertIn("Unknown TTS provider", str(caught.exception))

    def test_status_reports_local_preset_and_not_custom_trained(self):
        config, gateway, adapter, played = self.make_gateway()
        status = gateway.status()
        self.assertTrue(status.tts_available)
        self.assertFalse(status.stt_available)
        self.assertTrue(status.tts_local)
        self.assertEqual(status.tts_provider, "fake_local")
        self.assertEqual(status.voice_id, "Microsoft Zira Desktop")
        self.assertEqual(status.speed, 1.25)
        self.assertEqual(status.output_folder, config.root / "voice_output")
        self.assertFalse(status.retain_audio)
        self.assertIn("Test audio stays local", status.reason)
        self.assertEqual(gateway.status(), status)
        self.assertEqual(adapter.list_calls, 1)

        lines = "\n".join(format_speech_status_lines(status))
        self.assertIn("TTS: on - fake_local (local), voice: Microsoft Zira Desktop, speed: 1.25", lines)
        self.assertIn("generated locally on this PC", lines)
        self.assertIn("never sent online", lines)
        self.assertIn("generic Windows preset", lines)
        self.assertIn("not a custom-trained Jiya voice", lines)
        self.assertIn("Temporary WAVs are deleted after playback", lines)
        self.assertIn("STT: off", lines)
        self.assertIn("no audio is recorded", lines)

    def test_configured_voice_matching_is_case_insensitive_and_uses_canonical_name(self):
        config, gateway, adapter, played = self.make_gateway(
            speech_updates={"voice_id": "microsoft zira desktop"}
        )
        status = gateway.status()
        self.assertTrue(status.tts_available)
        self.assertEqual(status.voice_id, "Microsoft Zira Desktop")
        self.assertEqual(adapter.list_calls, 1)

    def test_blank_voice_uses_windows_default_and_adapter_reports_actual_voice(self):
        config, gateway, adapter, played = self.make_gateway(
            speech_updates={"voice_id": ""},
            chosen_voice="Microsoft David Desktop",
        )
        status = gateway.status()
        self.assertTrue(status.tts_available)
        self.assertEqual(status.voice_id, "")
        self.assertIn("Windows default voice", "\n".join(format_speech_status_lines(status)))
        result = gateway.speak("Hello from the default voice.")
        self.assertEqual(result.voice_id, "Microsoft David Desktop")
        self.assertEqual(adapter.calls[0]["voice_id"], "")

    def test_missing_configured_voice_falls_back_to_text_and_lists_installed(self):
        config, gateway, adapter, played = self.make_gateway(
            speech_updates={"voice_id": "Missing Voice"}
        )
        status = gateway.status()
        self.assertFalse(status.tts_available)
        self.assertIn("Missing Voice", status.reason)
        self.assertIn("Microsoft Zira Desktop", status.reason)
        self.assertIn("Microsoft David Desktop", status.reason)
        self.assertIn("Text-only fallback", status.reason)
        self.assertIn("text-only", "\n".join(format_speech_status_lines(status)))
        with self.assertRaises(SpeechUnavailable) as caught:
            gateway.speak("hello")
        self.assertIn("Missing Voice", str(caught.exception))
        self.assertEqual(adapter.calls, [])
        self.assertEqual(played, [])

    def test_voice_enumeration_failure_falls_back_to_text(self):
        config, gateway, adapter, played = self.make_gateway(
            list_error=TtsError("speech subsystem unavailable")
        )
        status = gateway.status()
        self.assertFalse(status.tts_available)
        self.assertIn("Text-only fallback", status.reason)
        self.assertIn("speech subsystem unavailable", status.reason)
        self.assertEqual(status.tts_provider, "fake_local")
        with self.assertRaises(SpeechUnavailable):
            gateway.speak("hello")
        self.assertEqual(adapter.list_calls, 1)

    def test_no_enabled_voices_falls_back_to_text(self):
        config, gateway, adapter, played = self.make_gateway(voices=[])
        status = gateway.status()
        self.assertFalse(status.tts_available)
        self.assertIn("no usable voices", status.reason)
        self.assertIn("Text-only fallback", status.reason)

    def test_speak_non_retained_plays_temporary_wav_then_deletes_it(self):
        config, gateway, adapter, played = self.make_gateway()
        result = gateway.speak("Hello! Yatta! This is Jiya.")
        self.assertTrue(result.played)
        self.assertFalse(result.retained)
        self.assertIsNone(result.audio_path)
        self.assertEqual(result.provider, "fake_local")
        self.assertEqual(result.voice_id, "Microsoft Zira Desktop")
        self.assertEqual(result.duration_seconds, 1.25)
        self.assertEqual(len(played), 1)
        self.assertTrue(played[0]["existed"])
        self.assertEqual(played[0]["bytes"], b"RIFF-fake-wav-data")
        self.assertFalse(played[0]["path"].exists())
        self.assertEqual(list((config.root / "voice_output").glob("*.wav")), [])
        self.assertEqual(len(adapter.calls), 1)
        call = adapter.calls[0]
        self.assertEqual(call["text"], "Hello! Yatta! This is Jiya.")
        self.assertEqual(call["voice_id"], "Microsoft Zira Desktop")
        self.assertEqual(call["speed"], 1.25)

    def test_speak_retained_keeps_wav_in_configured_output_folder(self):
        config, gateway, adapter, played = self.make_gateway(
            speech_updates={"retain_audio": True, "output_folder": "saved_voice"}
        )
        result = gateway.speak("Hello! Ohayo!")
        self.assertTrue(result.played)
        self.assertTrue(result.retained)
        self.assertIsNotNone(result.audio_path)
        self.assertTrue(result.audio_path.exists())
        self.assertEqual(result.audio_path.parent, (config.root / "saved_voice").resolve())
        self.assertEqual(result.audio_path.name[:9], "jiya_tts_")
        self.assertEqual(result.audio_path.suffix, ".wav")
        self.assertEqual(played[0]["path"], result.audio_path)
        self.assertIn("retain_audio is false", "\n".join(format_speech_status_lines(
            replace(gateway.status(), retain_audio=False)
        )))
        status_lines = "\n".join(format_speech_status_lines(
            replace(gateway.status(), retain_audio=True)
        ))
        self.assertIn("Generated WAVs are kept in:", status_lines)

    def test_speak_without_playback_does_not_call_player(self):
        config, gateway, adapter, played = self.make_gateway(
            speech_updates={"retain_audio": True}
        )
        result = gateway.speak("No playback please.", play=False)
        self.assertFalse(result.played)
        self.assertTrue(result.retained)
        self.assertTrue(result.audio_path.exists())
        self.assertEqual(played, [])

    def test_synthesis_error_cleans_temp_wav_and_keeps_text_fallback(self):
        config, gateway, adapter, played = self.make_gateway(
            synth_error=TtsError("simulated synthesis failure")
        )
        with self.assertRaises(SpeechUnavailable) as caught:
            gateway.speak("hello")
        self.assertIn("simulated synthesis failure", str(caught.exception))
        self.assertEqual(played, [])
        output_dir = config.root / "voice_output"
        self.assertEqual(list(output_dir.glob("*.wav")), [])

    def test_player_failure_cleans_temp_or_keeps_retained_wav(self):
        for retained in (False, True):
            with self.subTest(retained=retained):
                output_name = f"out_{retained}"
                config = speech_config(
                    self.root,
                    speech_updates={
                        "retain_audio": retained,
                        "output_folder": output_name,
                        "voice_id": "Microsoft Zira Desktop",
                    },
                    name=f"assistant_{retained}.json",
                )
                adapter = FakeTtsAdapter()
                played = []

                def failing_player(path):
                    played.append(Path(path))
                    raise TtsError("no speaker device")

                gateway = SpeechGateway(config.speech, adapter=adapter, player=failing_player)
                with self.assertRaises(SpeechUnavailable) as caught:
                    gateway.speak("Hello")
                message = str(caught.exception)
                self.assertIn("no speaker device", message)
                self.assertEqual(len(played), 1)
                if retained:
                    self.assertTrue(played[0].exists())
                    self.assertIn(str(played[0]), message)
                else:
                    self.assertFalse(played[0].exists())
                    self.assertNotIn("kept at", message)

    def test_too_long_or_empty_text_is_not_sent_to_adapter(self):
        config, gateway, adapter, played = self.make_gateway()
        with self.assertRaises(SpeechUnavailable) as caught:
            gateway.speak("x" * (MAX_TTS_TEXT_LENGTH + 1))
        self.assertIn("too long to speak", str(caught.exception))
        self.assertIn("shown as text", str(caught.exception))
        with self.assertRaises(SpeechUnavailable) as empty:
            gateway.speak("   ")
        self.assertIn("no text", str(empty.exception).lower())
        self.assertEqual(adapter.calls, [])
        self.assertEqual(played, [])

    def test_force_text_only_skips_adapter_and_player(self):
        config, gateway, adapter, played = self.make_gateway()
        gated = SpeechGateway(config.speech, adapter=adapter, player=played.append, force_text_only=True)
        status = gated.status()
        self.assertFalse(status.tts_available)
        self.assertIn("--no-voice", status.reason)
        with self.assertRaises(SpeechUnavailable) as caught:
            gated.speak("hello")
        self.assertIn("--no-voice", str(caught.exception))
        self.assertEqual(adapter.list_calls, 0)
        self.assertEqual(adapter.calls, [])
        self.assertEqual(played, [])

    def test_listen_stays_disabled_when_stt_is_off(self):
        config, gateway, adapter, played = self.make_gateway()
        self.assertTrue(gateway.status().tts_available)
        self.assertFalse(gateway.status().stt_available)
        with self.assertRaises(SpeechUnavailable) as caught:
            gateway.listen()
        self.assertIn("microphone", str(caught.exception).lower())
        self.assertIn("no audio is recorded", str(caught.exception).lower())

    def test_provider_none_with_gateway_falls_back_to_text(self):
        config = speech_config(self.root)
        settings = replace(config.speech, tts_enabled=True, tts_provider="none")
        gateway = SpeechGateway(settings)
        status = gateway.status()
        self.assertFalse(status.tts_available)
        self.assertIn("tts_provider is 'none'", status.reason)


if __name__ == "__main__":
    unittest.main()
