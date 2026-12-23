"""Offline tests for app/doctor.py, app/audit.py, and OS control skills."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app import cli
from app.audit import AuditLog
from app.config import load_config
from app.doctor import format_doctor_report, run_doctor
from app.skills import SkillRouter
from tests.helpers import write_config


class DoctorAndAuditTests(unittest.TestCase):
    def test_doctor_passes_on_valid_config_and_cli_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = write_config(Path(tmp))
            checks, code = run_doctor(cfg_path)
            self.assertEqual(code, 0)
            report = format_doctor_report(checks)
            self.assertIn("[PASS] Python:", report)
            self.assertIn("[PASS] Config:", report)

            lines: list[str] = []
            cli_code = cli.main(["--config", str(cfg_path), "--doctor"], output=lines.append)
            self.assertEqual(cli_code, 0)
            self.assertIn("Jiya System Doctor:", "\n".join(lines))

    def test_audit_log_redacts_sensitive_details(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = AuditLog(Path(tmp) / "audit.jsonl")
            log.record("open_app", "notepad")
            log.record("clipboard_write", "my password is supersecret123", outcome="blocked")
            recent = log.recent(5)
            self.assertEqual(len(recent), 2)
            self.assertEqual(recent[0]["detail"], "notepad")
            self.assertEqual(recent[1]["detail"], "[redacted sensitive detail]")

    def test_os_control_skills_screenshot_volume_clipboard_sysinfo(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = AuditLog(Path(tmp) / "audit.jsonl")
            copied: list[str] = []
            router = SkillRouter(
                screenshot_taker=lambda out_dir: out_dir / "screenshots" / "shot.png",
                volume_controller=lambda action: f"vol:{action}",
                clipboard_reader=lambda: "hello clipboard",
                clipboard_writer=copied.append,
                output_dir=Path(tmp),
                audit_log=log,
            )
            self.assertIn("shot.png", router.handle("take a screenshot").text)
            self.assertEqual(router.handle("volume up").text, "vol:up")
            self.assertEqual(router.handle("mute volume").text, "vol:mute")
            self.assertIn("hello clipboard", router.handle("read clipboard").text)
            self.assertIn("Copied to clipboard", router.handle("copy test note").text)
            self.assertEqual(copied, ["test note"])
            self.assertIn("Disk:", router.handle("system info").text)
            # Privacy blocks copying sensitive text
            self.assertIn("won't copy", router.handle("copy my password is secret123").text)
            self.assertEqual(len(copied), 1)
            self.assertTrue(len(log.recent(10)) >= 5)
