from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from app.memory import MemoryStore, migrate_legacy_files
from app.privacy import SensitiveContentError


class MemoryStoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "data" / "memory.sqlite3"
        self.store = MemoryStore(self.path)

    def test_add_read_and_delete_memory(self):
        self.assertEqual(self.store.list_memories(), [])
        first_id = self.store.add_memory("I prefer concise answers.")
        second_id = self.store.add_memory("My favorite tea is green tea.")
        self.assertGreater(second_id, first_id)
        memories = self.store.list_memories()
        self.assertEqual([m.content for m in memories], ["I prefer concise answers.", "My favorite tea is green tea."])
        self.assertEqual(self.store.memory_count(), 2)

        self.assertTrue(self.store.delete_memory(first_id))
        self.assertFalse(self.store.delete_memory(first_id))
        self.assertEqual([m.content for m in self.store.list_memories()], ["My favorite tea is green tea."])

    def test_memory_persists_in_new_store_instance(self):
        memory_id = self.store.add_memory("I am learning Python.")
        reopened = MemoryStore(self.path)
        self.assertEqual(reopened.list_memories()[0].id, memory_id)
        self.assertEqual(reopened.list_memories()[0].content, "I am learning Python.")

    def test_empty_or_too_long_memory_is_rejected(self):
        with self.assertRaises(ValueError):
            self.store.add_memory("   ")
        with self.assertRaises(ValueError):
            self.store.add_memory("x" * 1001)
        self.assertEqual(self.store.memory_count(), 0)

    def test_sensitive_memory_is_never_saved(self):
        samples = (
            "my password is hunter2",
            "MY_API_KEY=sk-or-v1-1234567890abcdefghijklmnop",
            "my card number is 4111 1111 1111 1111",
            "I was diagnosed with asthma",
        )
        for sample in samples:
            with self.subTest(sample=sample):
                with self.assertRaises(SensitiveContentError):
                    self.store.add_memory(sample)
        self.assertEqual(self.store.list_memories(), [])
        raw_bytes = self.path.read_bytes()
        for sample in samples:
            self.assertNotIn(sample.encode("utf-8"), raw_bytes)

    def test_delete_all_memories_and_history_independently(self):
        self.store.add_memory("one")
        self.store.add_memory("two")
        self.store.add_message("user", "hello")
        self.store.add_message("assistant", "hi")
        self.assertEqual(self.store.delete_all_memories(), 2)
        self.assertEqual(self.store.memory_count(), 0)
        self.assertEqual(self.store.history_count(), 2)
        self.assertEqual(self.store.clear_history(), 2)
        self.assertEqual(self.store.history_count(), 0)

    def test_history_add_read_order_and_limit(self):
        self.store.add_message("user", "first question")
        self.store.add_message("assistant", "first answer")
        self.store.add_message("user", "second question")
        self.store.add_message("assistant", "second answer")
        recent = self.store.recent_messages(2)
        self.assertEqual([(m.role, m.content) for m in recent], [("user", "second question"), ("assistant", "second answer")])
        everything = self.store.recent_messages(10)
        self.assertEqual([m.content for m in everything], [
            "first question", "first answer", "second question", "second answer"
        ])
        with self.assertRaises(ValueError):
            self.store.recent_messages(0)
        with self.assertRaises(ValueError):
            self.store.add_message("system", "not allowed")

    def test_history_persists_and_refuses_sensitive_text(self):
        self.store.add_message("user", "safe message")
        with self.assertRaises(SensitiveContentError):
            self.store.add_message("user", "my password is hunter2")
        reopened = MemoryStore(self.path)
        self.assertEqual(reopened.history_count(), 1)
        self.assertEqual(reopened.recent_messages(5)[0].content, "safe message")

    def test_clear_history_keeps_memories_and_meta(self):
        self.store.add_memory("keep me")
        self.store.set_meta("legacy_jsonl_imported", "2026-01-01T00:00:00")
        self.store.add_message("user", "hello")
        self.assertEqual(self.store.clear_history(), 1)
        self.assertEqual(self.store.history_count(), 0)
        self.assertEqual(self.store.memory_count(), 1)
        self.assertEqual(self.store.get_meta("legacy_jsonl_imported"), "2026-01-01T00:00:00")

    def test_database_is_real_sqlite(self):
        with closing(sqlite3.connect(self.path)) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
        self.assertTrue({"meta", "memories", "conversation_history"}.issubset(tables))


class LegacyMigrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.store = MemoryStore(self.root / "data" / "memory.sqlite3")
        self.jsonl = self.home / ".jiya_memory.jsonl"
        self.friend = self.home / ".jiya_friend.json"

    def test_migrates_history_and_notes_once_without_sensitive_or_keys(self):
        self.jsonl.write_text(
            "\n".join(
                [
                    json.dumps({"date": "2026-12-22 21:41", "user": "hello Jiya", "jiya": "Hi there!"}),
                    json.dumps({"date": "2026-12-22 21:42", "user": "my password is hunter2", "jiya": "I won't store that."}),
                    "not valid json",
                    json.dumps({"date": "2026-12-22 21:43", "user": "what is two plus two", "jiya": "Four."}),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        self.friend.write_text(
            json.dumps(
                {
                    "key_enc": "SECRET_ENCRYPTED_KEY_MUST_NOT_BE_IMPORTED",
                    "history": ["old user line", "old assistant line"],
                    "notes": ["buy green tea", "my API key is sk-or-v1-abcdefghijklmnopqrstuvwxyz", "call mom"],
                }
            ),
            encoding="utf-8",
        )
        original_jsonl = self.jsonl.read_bytes()
        original_friend = self.friend.read_bytes()

        report = migrate_legacy_files(self.store, self.jsonl, self.friend)
        self.assertEqual(report.imported_messages, 6)
        self.assertEqual(report.imported_memories, 2)
        self.assertEqual(report.skipped_sensitive, 2)
        self.assertTrue(report.changed)
        self.assertIn("Imported", report.summary())

        history = self.store.recent_messages(20)
        self.assertEqual(history[0].content, "hello Jiya")
        self.assertEqual(history[1].content, "Hi there!")
        self.assertEqual(history[2].content, "what is two plus two")
        self.assertEqual(history[-2].content, "old user line")
        self.assertEqual(history[-1].content, "old assistant line")
        memories = [m.content for m in self.store.list_memories()]
        self.assertEqual(memories, ["buy green tea", "call mom"])

        # Old files are read-only during import.
        self.assertEqual(self.jsonl.read_bytes(), original_jsonl)
        self.assertEqual(self.friend.read_bytes(), original_friend)
        # API keys, sensitive examples, and encrypted key material never reach SQLite.
        database_bytes = self.store.path.read_bytes()
        self.assertNotIn(b"SECRET_ENCRYPTED_KEY_MUST_NOT_BE_IMPORTED", database_bytes)
        self.assertNotIn(b"hunter2", database_bytes)
        self.assertNotIn(b"sk-or-v1-abcdefghijklmnopqrstuvwxyz", database_bytes)

        # Running again does nothing.
        again = migrate_legacy_files(self.store, self.jsonl, self.friend)
        self.assertFalse(again.changed)
        self.assertIsNone(again.summary())
        self.assertEqual(self.store.history_count(), 6)
        self.assertEqual(self.store.memory_count(), 2)

    def test_clearing_history_does_not_reimport_old_file(self):
        self.jsonl.write_text(
            json.dumps({"date": "2026-12-22 21:41", "user": "hi", "jiya": "hello"}) + "\n",
            encoding="utf-8",
        )
        migrate_legacy_files(self.store, self.jsonl, self.friend)
        self.assertEqual(self.store.history_count(), 2)
        self.store.clear_history()
        report = migrate_legacy_files(self.store, self.jsonl, self.friend)
        self.assertFalse(report.changed)
        self.assertEqual(self.store.history_count(), 0)

    def test_missing_legacy_files_do_nothing(self):
        report = migrate_legacy_files(self.store, self.jsonl, self.friend)
        self.assertFalse(report.changed)
        self.assertIsNone(report.summary())

    def test_friend_file_with_only_key_does_not_report_import(self):
        self.friend.write_text(json.dumps({"key_enc": "abc"}), encoding="utf-8")
        report = migrate_legacy_files(self.store, self.jsonl, self.friend)
        self.assertFalse(report.changed)
        self.assertIsNone(report.summary())
        self.assertEqual(self.store.history_count(), 0)

    def test_jsonl_with_windows_bom_is_imported(self):
        line = json.dumps({"date": "2026-12-22 21:41", "user": "hi with BOM", "jiya": "hello"})
        self.jsonl.write_bytes(b"\xef\xbb\xbf" + line.encode("utf-8") + b"\n")
        report = migrate_legacy_files(self.store, self.jsonl, self.friend)
        self.assertEqual(report.imported_messages, 2)
        self.assertEqual(self.store.history_count(), 2)
        self.assertEqual(self.store.recent_messages(2)[0].content, "hi with BOM")

    def test_jsonl_with_only_invalid_lines_does_not_crash(self):
        self.jsonl.write_text("not valid json\n", encoding="utf-8")
        report = migrate_legacy_files(self.store, self.jsonl, self.friend)
        self.assertFalse(report.changed)
        self.assertIsNone(report.summary())
        self.assertEqual(self.store.history_count(), 0)


if __name__ == "__main__":
    unittest.main()
