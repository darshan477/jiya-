from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.config import (
    ConfigError,
    build_environ,
    load_config,
    load_dotenv_file,
    save_env_value,
)
from app.persona import build_system_prompt
from tests.helpers import config_dict, write_config


class ConfigTests(unittest.TestCase):
    def test_project_config_is_valid(self):
        config = load_config()
        self.assertEqual(config.assistant.name, "Jiya")
        self.assertEqual(config.memory.backend, "sqlite")
        self.assertEqual(config.memory.database_path, (Path.cwd() / "data" / "airi_memory.sqlite3").resolve())
        self.assertFalse(config.memory.store_sensitive_information)
        self.assertTrue(config.speech.tts_enabled)
        self.assertEqual(config.speech.tts_provider, "windows_sapi")
        self.assertEqual(config.speech.voice_id, "Microsoft Zira Desktop")
        self.assertEqual(config.speech.speed, 1.1)
        self.assertEqual(
            config.speech.output_folder, (Path.cwd() / "output").resolve()
        )
        self.assertFalse(config.speech.retain_audio)
        self.assertTrue(config.speech.stt_enabled)
        self.assertEqual(config.speech.stt_provider, "windows_sapi")
        self.assertTrue(config.speech.push_to_talk)
        self.assertEqual(config.speech.max_listen_seconds, 8.0)
        self.assertEqual(config.llm.provider, "openrouter")
        self.assertEqual(config.llm.api_key_env, "OPENROUTER_API_KEY")

    def test_valid_temp_config_and_relative_database_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = write_config(root, config_dict(assistant={"name": "Momo"}))
            config = load_config(path)
            self.assertEqual(config.assistant.name, "Momo")
            self.assertEqual(config.root, root.resolve())
            self.assertEqual(config.memory.database_path, (root / "data" / "test_memory.sqlite3").resolve())
            self.assertEqual(config.llm.provider, "demo")

    def test_missing_file_has_friendly_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ConfigError) as caught:
                load_config(Path(tmp) / "config" / "assistant.json")
            self.assertIn("couldn't find", str(caught.exception).lower())

    def test_invalid_json_has_line_information(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "config" / "assistant.json"
            path.parent.mkdir(parents=True)
            path.write_text('{"assistant": {oops}}', encoding="utf-8")
            with self.assertRaises(ConfigError) as caught:
                load_config(path)
            self.assertIn("not valid JSON", str(caught.exception))
            self.assertIn("line", str(caught.exception))

    def test_missing_section_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = config_dict()
            del data["memory"]
            path = write_config(Path(tmp), data)
            with self.assertRaises(ConfigError) as caught:
                load_config(path)
            self.assertIn("memory", str(caught.exception))

    def test_blank_assistant_name_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(Path(tmp), config_dict(assistant={"name": "   "}))
            with self.assertRaises(ConfigError) as caught:
                load_config(path)
            self.assertIn("assistant.name", str(caught.exception))

    def test_wrong_type_for_expression_frequency_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(Path(tmp), config_dict(assistant={"expression_frequency": "sometimes"}))
            with self.assertRaises(ConfigError) as caught:
                load_config(path)
            self.assertIn("assistant.expression_frequency", str(caught.exception))

    def test_romantic_roleplay_must_be_false(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(Path(tmp), config_dict(assistant={"allow_romantic_roleplay": True}))
            with self.assertRaises(ConfigError) as caught:
                load_config(path)
            self.assertIn("allow_romantic_roleplay", str(caught.exception))

    def test_unknown_provider_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(Path(tmp), config_dict(llm={"provider": "magic"}))
            with self.assertRaises(ConfigError) as caught:
                load_config(path)
            self.assertIn("llm.provider", str(caught.exception))

    def test_openrouter_requires_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(Path(tmp), config_dict(llm={"provider": "openrouter", "model": ""}))
            with self.assertRaises(ConfigError) as caught:
                load_config(path)
            self.assertIn("llm.model", str(caught.exception))

    def test_database_path_cannot_escape_project_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(Path(tmp), config_dict(memory={"database_path": "../outside.sqlite3"}))
            with self.assertRaises(ConfigError) as caught:
                load_config(path)
            self.assertIn("inside the project folder", str(caught.exception))

    def test_absolute_database_path_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(Path(tmp), config_dict(memory={"database_path": str(Path(tmp) / "x.db")}))
            with self.assertRaises(ConfigError) as caught:
                load_config(path)
            self.assertIn("relative", str(caught.exception))

    def test_sensitive_storage_must_stay_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(Path(tmp), config_dict(memory={"store_sensitive_information": True}))
            with self.assertRaises(ConfigError) as caught:
                load_config(path)
            self.assertIn("store_sensitive_information", str(caught.exception))

    def test_stt_enabled_requires_provider_and_push_to_talk(self):
        with tempfile.TemporaryDirectory() as tmp:
            ok_path = write_config(
                Path(tmp),
                config_dict(
                    speech={
                        "stt_enabled": True,
                        "stt_provider": "windows_sapi",
                        "push_to_talk": True,
                        "max_listen_seconds": 10,
                    }
                ),
            )
            config = load_config(ok_path)
            self.assertTrue(config.speech.stt_enabled)
            self.assertEqual(config.speech.stt_provider, "windows_sapi")
            self.assertTrue(config.speech.push_to_talk)
            self.assertEqual(config.speech.max_listen_seconds, 10.0)

            no_provider = write_config(
                Path(tmp),
                config_dict(speech={"stt_enabled": True, "stt_provider": "none"}),
                name="no_provider.json",
            )
            with self.assertRaises(ConfigError) as caught:
                load_config(no_provider)
            self.assertIn("speech.stt_provider", str(caught.exception))

            no_ptt = write_config(
                Path(tmp),
                config_dict(
                    speech={
                        "stt_enabled": True,
                        "stt_provider": "windows_sapi",
                        "push_to_talk": False,
                    }
                ),
                name="no_ptt.json",
            )
            with self.assertRaises(ConfigError) as caught:
                load_config(no_ptt)
            self.assertIn("push_to_talk", str(caught.exception))

            bad_provider = write_config(
                Path(tmp),
                config_dict(speech={"stt_provider": "cloud_mic"}),
                name="bad_provider.json",
            )
            with self.assertRaises(ConfigError) as caught:
                load_config(bad_provider)
            self.assertIn("speech.stt_provider", str(caught.exception))

            bad_seconds = write_config(
                Path(tmp),
                config_dict(speech={"max_listen_seconds": 60}),
                name="bad_seconds.json",
            )
            with self.assertRaises(ConfigError) as caught:
                load_config(bad_seconds)
            self.assertIn("max_listen_seconds", str(caught.exception))

    def test_unknown_tts_provider_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(Path(tmp), config_dict(speech={"tts_provider": "cloud_magic"}))
            with self.assertRaises(ConfigError) as caught:
                load_config(path)
            self.assertIn("speech.tts_provider", str(caught.exception))

    def test_tts_enabled_requires_non_none_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(
                Path(tmp),
                config_dict(speech={"tts_enabled": True, "tts_provider": "none"}),
            )
            with self.assertRaises(ConfigError) as caught:
                load_config(path)
            self.assertIn("cannot be 'none'", str(caught.exception))

    def test_windows_sapi_voice_speed_folder_and_retention_are_configurable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = write_config(
                root,
                config_dict(
                    speech={
                        "tts_enabled": True,
                        "tts_provider": "windows_sapi",
                        "voice_id": "Microsoft David Desktop",
                        "speed": 1.5,
                        "output_folder": "voice_out",
                        "retain_audio": True,
                    }
                ),
            )
            config = load_config(path)
            self.assertTrue(config.speech.tts_enabled)
            self.assertEqual(config.speech.tts_provider, "windows_sapi")
            self.assertEqual(config.speech.voice_id, "Microsoft David Desktop")
            self.assertEqual(config.speech.speed, 1.5)
            self.assertTrue(config.speech.retain_audio)
            self.assertEqual(config.speech.raw_output_folder, "voice_out")
            self.assertEqual(config.speech.output_folder, (root / "voice_out").resolve())

    def test_speech_output_folder_defaults_to_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = config_dict(speech={"tts_enabled": False, "tts_provider": "none"})
            del data["speech"]["output_folder"]
            path = write_config(root, data)
            config = load_config(path)
            self.assertEqual(config.speech.raw_output_folder, "output")
            self.assertEqual(config.speech.output_folder, (root / "output").resolve())

    def test_speech_output_folder_cannot_escape_project_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(
                Path(tmp),
                config_dict(speech={"output_folder": "../outside"}),
            )
            with self.assertRaises(ConfigError) as caught:
                load_config(path)
            self.assertIn("speech.output_folder", str(caught.exception))
            self.assertIn("inside the project folder", str(caught.exception))

    def test_absolute_speech_output_folder_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(
                Path(tmp),
                config_dict(speech={"output_folder": str(Path(tmp) / "audio")}),
            )
            with self.assertRaises(ConfigError) as caught:
                load_config(path)
            self.assertIn("speech.output_folder", str(caught.exception))
            self.assertIn("relative", str(caught.exception))

    def test_speech_speed_must_stay_in_range(self):
        for speed in (0.4, 2.1, "fast", True):
            with self.subTest(speed=speed), tempfile.TemporaryDirectory() as tmp:
                path = write_config(Path(tmp), config_dict(speech={"speed": speed}))
                with self.assertRaises(ConfigError) as caught:
                    load_config(path)
                self.assertIn("speech.speed", str(caught.exception))

    def test_invalid_api_key_env_name_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(Path(tmp), config_dict(llm={"api_key_env": "not a name!"}))
            with self.assertRaises(ConfigError) as caught:
                load_config(path)
            self.assertIn("api_key_env", str(caught.exception))

    def test_config_saved_with_windows_bom_is_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = write_config(root)
            path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
            config = load_config(path)
            self.assertEqual(config.assistant.name, "Jiya")


class DotenvTests(unittest.TestCase):
    def test_load_dotenv_handles_comments_quotes_and_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text(
                "# comment\nOPENROUTER_API_KEY='abc123'\nexport OTHER=\"hello world\"\n"
                "PLAIN=value # trailing comment\n",
                encoding="utf-8",
            )
            values = load_dotenv_file(env_path)
            self.assertEqual(values["OPENROUTER_API_KEY"], "abc123")
            self.assertEqual(values["OTHER"], "hello world")
            self.assertEqual(values["PLAIN"], "value")

    def test_missing_dotenv_returns_empty_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(load_dotenv_file(Path(tmp) / ".env"), {})

    def test_dotenv_saved_with_windows_bom_is_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_bytes(b"\xef\xbb\xbfOPENROUTER_API_KEY=from-bom\n")
            self.assertEqual(load_dotenv_file(env_path)["OPENROUTER_API_KEY"], "from-bom")

    def test_invalid_dotenv_line_has_line_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text("# ok\nthis is not valid\n", encoding="utf-8")
            with self.assertRaises(ConfigError) as caught:
                load_dotenv_file(env_path)
            self.assertIn("line 2", str(caught.exception))

    def test_save_env_value_updates_without_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            save_env_value(env_path, "OPENROUTER_API_KEY", "first-value")
            save_env_value(env_path, "OTHER_SETTING", "kept")
            save_env_value(env_path, "OPENROUTER_API_KEY", "second-value")
            text = env_path.read_text(encoding="utf-8")
            self.assertEqual(text.count("OPENROUTER_API_KEY="), 1)
            self.assertIn("OTHER_SETTING=kept", text)
            self.assertEqual(load_dotenv_file(env_path)["OPENROUTER_API_KEY"], "second-value")

    def test_save_env_value_rejects_spaces_and_newlines(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            with self.assertRaises(ConfigError):
                save_env_value(env_path, "OPENROUTER_API_KEY", "key with spaces")
            with self.assertRaises(ConfigError):
                save_env_value(env_path, "OPENROUTER_API_KEY", "line1\nline2")
            self.assertFalse(env_path.exists())

    def test_build_environ_gives_process_environment_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text("OPENROUTER_API_KEY=from-dotenv\nOTHER=dotenv\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "from-process"}, clear=False):
                env = build_environ(root)
                self.assertEqual(env["OPENROUTER_API_KEY"], "from-process")
                self.assertEqual(env["OTHER"], "dotenv")
            explicit = build_environ(root, environ={"OPENROUTER_API_KEY": "explicit"})
            self.assertEqual(explicit, {"OPENROUTER_API_KEY": "explicit"})


class PersonaTests(unittest.TestCase):
    def test_persona_is_built_from_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(
                Path(tmp),
                config_dict(
                    assistant={
                        "name": "Momo",
                        "personality": ["calm", "curious"],
                        "japanese_expressions": ["Yatta!"],
                        "expression_frequency": "rare",
                        "default_response_length": "detailed",
                    }
                ),
            )
            prompt = build_system_prompt(load_config(path))
            self.assertIn("Momo", prompt)
            self.assertIn("calm, curious", prompt)
            self.assertIn("Yatta!", prompt)
            self.assertIn("very rarely", prompt)
            self.assertIn("reasonably detailed", prompt)
            self.assertIn("romantic or sexual roleplay", prompt)
            self.assertNotIn("You are Jiya", prompt)

    def test_expression_off_removes_expression_guidance(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(
                Path(tmp),
                config_dict(assistant={"expression_frequency": "off", "japanese_expressions": []}),
            )
            prompt = build_system_prompt(load_config(path))
            self.assertIn("Do not use Japanese expressions", prompt)


if __name__ == "__main__":
    unittest.main()
