"""Offline unit tests for app/skills.py and assistant skill integration."""

from __future__ import annotations

import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

from app.assistant import Assistant
from app.config import load_config
from app.memory import MemoryStore
from app.providers import DemoProvider
from app.skills import SkillRouter, clean_dictation
from tests.helpers import write_config


class SkillsTests(unittest.TestCase):
    def setUp(self):
        self.opened_urls: list[str] = []
        self.launched_apps: list[list[str]] = []
        self.wiki_calls: list[str] = []
        self.notifications: list[str] = []
        self.fixed_now = datetime(2026, 12, 23, 14, 5, 0)

        self.router = SkillRouter(
            url_opener=lambda url: self.opened_urls.append(url) or True,
            app_launcher=lambda cmd: self.launched_apps.append(cmd),
            wiki_fetcher=self._fake_wiki,
            weather_fetcher=lambda loc: f"{loc or 'Local'}: Sunny +24°C",
            battery_checker=lambda: "Battery is at 82% (charging).",
            clock=lambda: self.fixed_now,
            timer_notify=self.notifications.append,
        )

    def tearDown(self):
        self.router.timers.cancel_all()

    def _fake_wiki(self, topic: str) -> str:
        self.wiki_calls.append(topic)
        return f"Summary about {topic}."

    def test_time_and_date(self):
        t = self.router.handle("what time is it?")
        self.assertIsNotNone(t)
        self.assertIn("2:05 PM", t.text)

        d = self.router.handle("/date")
        self.assertIsNotNone(d)
        self.assertIn("December 23, 2026", d.text)

    def test_timer_set_list_fire_and_cancel(self):
        res = self.router.handle("set a timer for 1 second tea")
        self.assertIsNotNone(res)
        self.assertIn("Timer #1 set for 1s (tea)", res.text)
        listed = self.router.handle("timers")
        self.assertIn("tea", listed.text)
        cancelled = self.router.handle("cancel timers")
        self.assertIn("Cancelled 1", cancelled.text)

        # Verify a very short timer fires its notifier cleanly.
        self.router.timers.start(0.05, "stretch")
        deadline = time.time() + 1.0
        while not self.notifications and time.time() < deadline:
            time.sleep(0.02)
        self.assertTrue(any("stretch" in m for m in self.notifications))

    def test_open_allowlisted_app_and_site(self):
        app_res = self.router.handle("open notepad")
        self.assertIn("Opening notepad", app_res.text)
        self.assertEqual(self.launched_apps, [["notepad.exe"]])

        site_res = self.router.handle("open youtube")
        self.assertIn("Opening youtube", site_res.text)
        self.assertEqual(self.opened_urls, ["https://www.youtube.com"])

        # Arbitrary command must not launch anything.
        blocked = self.router.handle("/open powershell")
        self.assertIn("safe apps/sites", blocked.text)
        self.assertEqual(len(self.launched_apps), 1)
        self.assertIsNone(self.router.handle("open my heart"))

    def test_search_youtube_and_wiki_with_privacy_guard(self):
        s = self.router.handle("search for python tkinter")
        self.assertIn("web search", s.text)
        self.assertIn("python+tkinter", self.opened_urls[-1])

        yt = self.router.handle("play lofi beats on youtube")
        self.assertIn("YouTube search", yt.text)
        self.assertIn("lofi+beats", self.opened_urls[-1])

        w = self.router.handle("wiki Python")
        self.assertEqual(w.text, "Summary about Python.")
        self.assertEqual(self.wiki_calls, ["Python"])

        # Privacy filter blocks sensitive text from leaving the PC.
        blocked = self.router.handle("search for my password is supersecret123")
        self.assertIn("won't search", blocked.text)
        self.assertEqual(len(self.opened_urls), 2)

        blocked_wiki = self.router.handle("wiki my api key sk-1234567890abcdefghijklmnop")
        self.assertIn("won't search Wikipedia", blocked_wiki.text)
        self.assertEqual(self.wiki_calls, ["Python"])

    def test_assistant_routes_skills_without_calling_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = load_config(write_config(Path(tmp)))
            memory = MemoryStore(config.memory.database_path)
            assistant = Assistant(config, memory, DemoProvider(config), skills=self.router)
            resp = assistant.handle_input("what is the time")
            self.assertIn("2:05 PM", resp.text)
            self.assertEqual(resp.speak_text, resp.text)
            help_resp = assistant.handle_input("/help")
            self.assertIn("Skills:", help_resp.text)
            self.assertIn("/listen", help_resp.text)

    def test_calculator_percentage_and_conversions(self):
        self.assertIn("110", self.router.handle("calculate 25 * 4 + 10").text)
        self.assertIn("30", self.router.handle("what is 15% of 200?").text)
        self.assertIn("divide by zero", self.router.handle("/calc 5 / 0").text)
        self.assertIn("212°F", self.router.handle("convert 100 c to f").text)
        self.assertIn("6.2137 miles", self.router.handle("convert 10 km to miles").text)

    def test_stopwatch_weather_battery_and_fun_helpers(self):
        self.assertIn("started", self.router.handle("start stopwatch").text)
        time.sleep(0.05)
        self.assertIn("stopped", self.router.handle("stop stopwatch").text)
        self.assertIn("Tokyo: Sunny", self.router.handle("weather in Tokyo").text)
        self.assertIn("82%", self.router.handle("battery").text)
        self.assertTrue(self.router.handle("flip a coin").text.startswith("It's "))
        self.assertIn("d20", self.router.handle("roll a d20").text)
        self.assertTrue(len(self.router.handle("tell me a joke").text) > 5)

    def test_clean_dictation_removes_fillers_and_formats(self):
        self.assertEqual(
            clean_dictation("um hello uh you know send the report. thanks"),
            "Hello send the report. Thanks.",
        )
        self.assertEqual(clean_dictation("   "), "")
