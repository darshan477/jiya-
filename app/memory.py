"""Local SQLite storage for saved memories and conversation history."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .privacy import SensitiveContentError, detect_sensitive

MAX_MEMORY_LENGTH = 1000
MAX_MESSAGE_LENGTH = 12000


def now_timestamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass(frozen=True)
class Memory:
    id: int
    content: str
    created_at: str


@dataclass(frozen=True)
class HistoryMessage:
    id: int
    role: str
    content: str
    created_at: str


@dataclass
class MigrationReport:
    imported_messages: int = 0
    imported_memories: int = 0
    skipped_sensitive: int = 0
    sources: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.sources or self.imported_messages or self.imported_memories)

    def summary(self) -> str | None:
        if not self.changed:
            return None
        parts: list[str] = []
        if self.imported_messages:
            parts.append(f"{self.imported_messages} old chat messages")
        if self.imported_memories:
            parts.append(f"{self.imported_memories} old saved memories")
        if self.skipped_sensitive:
            parts.append(f"skipped {self.skipped_sensitive} sensitive items")
        detail = ", ".join(parts) if parts else "no new items"
        return (
            f"Imported {detail} from the old Jiya files into SQLite. "
            "The old files were left unchanged, and API keys were not imported."
        )


class MemoryStore:
    """A small SQLite store. Each operation opens a short-lived connection."""

    def __init__(self, database_path: str | Path):
        self.path = Path(database_path)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise RuntimeError(
                f"I couldn't create the memory folder {self.path.parent}: {error}. "
                "Check that the project folder is writable."
            ) from None
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        try:
            connection = sqlite3.connect(str(self.path), timeout=5)
        except sqlite3.Error as error:
            raise RuntimeError(
                f"I couldn't open the local memory database {self.path}: {error}. "
                "Check that the data folder is writable."
            ) from None
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _connection(self):
        """Open, commit or roll back, and always close a short-lived connection."""
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            try:
                connection.rollback()
            except sqlite3.Error:
                pass
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        schema = """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS conversation_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
        try:
            with self._connection() as connection:
                connection.executescript(schema)
        except sqlite3.Error as error:
            raise RuntimeError(
                f"I couldn't prepare the local memory database {self.path}: {error}. "
                "The file may be damaged or not writable."
            ) from None

    # ----- meta (used by the one-time legacy import) -----
    def get_meta(self, key: str) -> str | None:
        with self._connection() as connection:
            row = connection.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return None if row is None else str(row["value"])

    def set_meta(self, key: str, value: str) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    # ----- saved memories -----
    def add_memory(self, content: str, created_at: str | None = None) -> int:
        """Save one explicit memory. Raises SensitiveContentError if unsafe."""
        if not isinstance(content, str):
            raise ValueError("Memory must be text.")
        text = content.strip()
        if not text:
            raise ValueError("Memory cannot be empty.")
        if len(text) > MAX_MEMORY_LENGTH:
            raise ValueError(f"Memory is too long (maximum {MAX_MEMORY_LENGTH} characters).")
        category = detect_sensitive(text)
        if category:
            raise SensitiveContentError(category)
        timestamp = created_at or now_timestamp()
        with self._connection() as connection:
            cursor = connection.execute(
                "INSERT INTO memories (content, created_at) VALUES (?, ?)",
                (text, timestamp),
            )
            return int(cursor.lastrowid)

    def list_memories(self) -> list[Memory]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT id, content, created_at FROM memories ORDER BY id ASC"
            ).fetchall()
        return [Memory(int(row["id"]), str(row["content"]), str(row["created_at"])) for row in rows]

    def memory_count(self) -> int:
        with self._connection() as connection:
            row = connection.execute("SELECT COUNT(*) AS total FROM memories").fetchone()
        return int(row["total"])

    def delete_memory(self, memory_id: int) -> bool:
        if isinstance(memory_id, bool) or not isinstance(memory_id, int):
            raise ValueError("Memory id must be a whole number.")
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            return cursor.rowcount > 0

    def delete_all_memories(self) -> int:
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM memories")
            return int(cursor.rowcount)

    # ----- conversation history -----
    def add_message(self, role: str, content: str, created_at: str | None = None) -> int:
        """Save one user/assistant message, refusing sensitive content."""
        if role not in {"user", "assistant"}:
            raise ValueError("Message role must be 'user' or 'assistant'.")
        if not isinstance(content, str):
            raise ValueError("Message must be text.")
        text = content.strip()
        if not text:
            raise ValueError("Message cannot be empty.")
        if len(text) > MAX_MESSAGE_LENGTH:
            raise ValueError(f"Message is too long to save (maximum {MAX_MESSAGE_LENGTH} characters).")
        category = detect_sensitive(text)
        if category:
            raise SensitiveContentError(category)
        timestamp = created_at or now_timestamp()
        with self._connection() as connection:
            cursor = connection.execute(
                "INSERT INTO conversation_history (role, content, created_at) VALUES (?, ?, ?)",
                (role, text, timestamp),
            )
            return int(cursor.lastrowid)

    def recent_messages(self, limit: int = 20) -> list[HistoryMessage]:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError("Limit must be a positive whole number.")
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT id, role, content, created_at FROM ("
                "  SELECT id, role, content, created_at FROM conversation_history "
                "  ORDER BY id DESC LIMIT ?"
                ") ORDER BY id ASC",
                (limit,),
            ).fetchall()
        return [
            HistoryMessage(int(row["id"]), str(row["role"]), str(row["content"]), str(row["created_at"]))
            for row in rows
        ]

    def history_count(self) -> int:
        with self._connection() as connection:
            row = connection.execute("SELECT COUNT(*) AS total FROM conversation_history").fetchone()
        return int(row["total"])

    def clear_history(self) -> int:
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM conversation_history")
            return int(cursor.rowcount)


def _legacy_timestamp(value: Any) -> str:
    """Turn old 'YYYY-MM-DD HH:MM' strings into ISO text, falling back safely."""
    if isinstance(value, str) and value.strip():
        try:
            return datetime.fromisoformat(value.strip()).isoformat(timespec="seconds")
        except ValueError:
            pass
    return now_timestamp()


def _pairs_from_legacy_history(history: Any) -> list[tuple[Any, Any]]:
    """Old Jiya stored alternating user/assistant strings in one list."""
    if not isinstance(history, list):
        return []
    pairs: list[tuple[Any, Any]] = []
    for index in range(0, len(history) - 1, 2):
        user_text, reply_text = history[index], history[index + 1]
        if isinstance(user_text, str) and isinstance(reply_text, str):
            pairs.append((user_text, reply_text))
    return pairs


def migrate_legacy_files(
    store: MemoryStore,
    memory_jsonl: str | Path,
    friend_json: str | Path,
) -> MigrationReport:
    """Import Jiya's old JSONL chat log and legacy notes once, safely.

    Old files are read-only. API key fields are ignored completely. Sensitive
    exchanges are skipped, and meta markers keep the import idempotent.
    """
    report = MigrationReport()
    jsonl_path = Path(memory_jsonl)
    friend_path = Path(friend_json)

    marker = "legacy_jsonl_imported"
    if store.get_meta(marker) is None and jsonl_path.exists():
        imported_messages = 0
        skipped = 0
        try:
            lines = jsonl_path.read_text(encoding="utf-8-sig").splitlines()
        except (OSError, UnicodeDecodeError):
            lines = []
            # Do not mark as imported when the file could not be read.
        if not lines and jsonl_path.exists():
            try:
                size = jsonl_path.stat().st_size
            except OSError:
                size = 1
            if size == 0:
                store.set_meta(marker, now_timestamp())
        if lines:
            for raw_line in lines:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue
                user_text = entry.get("user")
                reply_text = entry.get("jiya")
                if not isinstance(user_text, str) or not isinstance(reply_text, str):
                    continue
                user_text, reply_text = user_text.strip(), reply_text.strip()
                if not user_text or not reply_text:
                    continue
                if detect_sensitive(user_text) or detect_sensitive(reply_text):
                    skipped += 1
                    continue
                timestamp = _legacy_timestamp(entry.get("date"))
                try:
                    store.add_message("user", user_text, created_at=timestamp)
                    store.add_message("assistant", reply_text, created_at=timestamp)
                    imported_messages += 2
                except (SensitiveContentError, ValueError):
                    skipped += 1
            store.set_meta(marker, now_timestamp())
            if imported_messages or skipped:
                report.sources.append("old chat log")
            report.imported_messages += imported_messages
            report.skipped_sensitive += skipped

    marker = "legacy_friend_json_imported"
    if store.get_meta(marker) is None and friend_path.exists():
        imported_memories = 0
        imported_messages = 0
        skipped = 0
        try:
            raw = json.loads(friend_path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, ValueError):
            raw = None
        if isinstance(raw, dict):
            # Only these two non-secret fields are read. Key fields are ignored.
            for user_text, reply_text in _pairs_from_legacy_history(raw.get("history")):
                user_text, reply_text = user_text.strip(), reply_text.strip()
                if not user_text or not reply_text:
                    continue
                if detect_sensitive(user_text) or detect_sensitive(reply_text):
                    skipped += 1
                    continue
                try:
                    store.add_message("user", user_text)
                    store.add_message("assistant", reply_text)
                    imported_messages += 2
                except (SensitiveContentError, ValueError):
                    skipped += 1
            notes = raw.get("notes")
            if isinstance(notes, list):
                for note in notes:
                    if not isinstance(note, str) or not note.strip():
                        continue
                    try:
                        store.add_memory(note)
                        imported_memories += 1
                    except (SensitiveContentError, ValueError):
                        skipped += 1
            store.set_meta(marker, now_timestamp())
            if imported_messages or imported_memories or skipped:
                report.sources.append("old notes file")
            report.imported_memories += imported_memories
            report.imported_messages += imported_messages
            report.skipped_sensitive += skipped
        elif raw is not None:
            # A valid JSON file with an unexpected shape: mark it so we do not
            # try to import it on every launch.
            store.set_meta(marker, now_timestamp())
    return report
