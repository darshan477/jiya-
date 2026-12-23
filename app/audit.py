"""Local JSONL audit log for OS actions and memory deletions (VoiceOS-inspired)."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from .privacy import detect_sensitive


class AuditLog:
    """Append-only local audit log under data/audit.jsonl (never sent online)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def record(self, action: str, detail: str = "", *, outcome: str = "ok") -> None:
        safe_detail = detail.strip()
        if safe_detail and detect_sensitive(safe_detail):
            safe_detail = "[redacted sensitive detail]"
        if len(safe_detail) > 200:
            safe_detail = safe_detail[:197].rstrip() + "..."
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "action": action,
            "outcome": outcome,
            "detail": safe_detail,
        }
        line = json.dumps(entry, ensure_ascii=False)
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
            except OSError:
                pass

    def recent(self, limit: int = 10) -> list[dict[str, str]]:
        if limit < 1:
            return []
        with self._lock:
            if not self.path.is_file():
                return []
            try:
                lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                return []
        entries: list[dict[str, str]] = []
        for raw in lines[-limit:]:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    entries.append(parsed)
            except json.JSONDecodeError:
                continue
        return entries
