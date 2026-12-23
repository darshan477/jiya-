"""Assistant logic: commands, privacy checks, memory use, provider calls."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from .audit import AuditLog
from .config import AppConfig
from .doctor import format_doctor_report, run_doctor
from .memory import (
    MAX_MESSAGE_LENGTH,
    HistoryMessage,
    Memory,
    MemoryStore,
    now_timestamp,
)
from .persona import build_system_prompt
from .privacy import SensitiveContentError, detect_sensitive
from .providers import LlmProvider, ProviderError
from .skills import SkillRouter
from .speech import SpeechGateway, format_speech_status_lines


@dataclass(frozen=True)
class AssistantResponse:
    text: str
    should_exit: bool = False
    speak_text: str | None = None


_REMEMBER_RE = re.compile(
    r"^(?:please\s+)?remember(?:\s+that)?\s*:?\s+(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_REMEMBER_ALT_RE = re.compile(
    r"^take\s+a\s+note\s*:?\s+(.+)$",
    re.IGNORECASE | re.DOTALL,
)


def _display_time(timestamp: str) -> str:
    try:
        return datetime.fromisoformat(timestamp).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return timestamp[:16]


class Assistant:
    """Stateful command/chat handler. The CLI only handles input and output."""

    def __init__(
        self,
        config: AppConfig,
        memory: MemoryStore,
        provider: LlmProvider,
        system_prompt: str | None = None,
        speech: SpeechGateway | None = None,
        skills: SkillRouter | None = None,
        audit_log: AuditLog | None = None,
    ):
        self.config = config
        self.memory = memory
        self.provider = provider
        self.system_prompt = system_prompt if system_prompt is not None else build_system_prompt(config)
        self.speech = speech if speech is not None else SpeechGateway(config.speech)
        self.audit = (
            audit_log
            if audit_log is not None
            else AuditLog(config.memory.database_path.parent / "audit.jsonl")
        )
        self.skills = (
            skills
            if skills is not None
            else SkillRouter(output_dir=config.speech.output_folder, audit_log=self.audit)
        )
        self._pending: tuple[str, int] | None = None

    @property
    def name(self) -> str:
        return self.config.assistant.name

    # ----- public entry point -----
    def handle_input(self, raw_text: str) -> AssistantResponse:
        if raw_text is None:
            return AssistantResponse("")
        text = raw_text.strip()
        if not text:
            return AssistantResponse("")
        lowered = text.lower()

        if lowered in {"/exit", "/quit"}:
            self._pending = None
            return AssistantResponse(f"Bye for now! Take care, ne. /exit closes {self.name}.", True)

        if self._pending is not None:
            if lowered in {"/confirm", "confirm", "yes", "y"}:
                return AssistantResponse(self._run_pending())
            if lowered in {"/cancel", "cancel", "no", "n"}:
                self._pending = None
                return AssistantResponse("Cancelled. Nothing was deleted.")
            # Any other typed input cancels the old prompt so a later "/confirm"
            # can never delete something the user moved on from.
            self._pending = None

        if text.startswith("/"):
            skill_result = self.skills.handle(text)
            if skill_result is not None:
                return AssistantResponse(skill_result.text, speak_text=skill_result.speak_text)
            return AssistantResponse(self._handle_command(text))

        if lowered in {"yes", "y", "no", "n", "/confirm", "/cancel", "confirm", "cancel"}:
            return AssistantResponse(
                "There's nothing waiting for confirmation right now. "
                "/clear-history and /forget all ask before deleting anything."
            )

        if lowered == "forget everything":
            memory_count = self.memory.memory_count()
            history_count = self.memory.history_count()
            if memory_count == 0 and history_count == 0:
                return AssistantResponse("There are no saved memories or conversation history to delete.")
            self._pending = ("everything", memory_count + history_count)
            return AssistantResponse(
                f"Delete all {memory_count} saved memories and all {history_count} conversation history "
                "messages? Type /confirm (or yes) to proceed, or /cancel (or no) to keep them."
            )
        if lowered == "clear history":
            return AssistantResponse(self._handle_command("/clear-history"))

        remember_match = _REMEMBER_RE.match(text)
        if remember_match and not lowered.endswith("?"):
            return AssistantResponse(self._save_memory(remember_match.group(1)))
        note_match = _REMEMBER_ALT_RE.match(text)
        if note_match:
            return AssistantResponse(self._save_memory(note_match.group(1)))

        skill_result = self.skills.handle(text)
        if skill_result is not None:
            return AssistantResponse(skill_result.text, speak_text=skill_result.speak_text)

        return self._chat(text)

    # ----- commands -----
    def _handle_command(self, text: str) -> str:
        command, _, argument = text.partition(" ")
        command = command.lower()
        argument = argument.strip()

        if command == "/help":
            return self._help_text()
        if command == "/status":
            return self._status_text()
        if command == "/memory":
            return self._memory_text()
        if command == "/remember":
            if not argument:
                return "Use /remember <text> to save a short memory. Example: /remember I prefer concise answers."
            return self._save_memory(argument)
        if command == "/forget":
            return self._forget(argument)
        if command == "/clear-history":
            count = self.memory.history_count()
            if count == 0:
                return "Conversation history is already empty."
            self._pending = ("history", count)
            return (
                f"Delete all {count} messages from conversation history? This cannot be undone. "
                "Saved memories will stay. Type /confirm (or yes) to proceed, or /cancel (or no) to keep them."
            )
        if command in {"/confirm", "/cancel"}:
            return "There's nothing waiting for confirmation right now."
        if command == "/history":
            return self._history_text(argument)
        if command == "/doctor":
            checks, _ = run_doctor(self.config.source_path)
            return format_doctor_report(checks)
        if command == "/audit":
            entries = self.audit.recent(10)
            if not entries:
                return "No local OS/deletion actions have been logged yet."
            lines = ["Recent local audit log entries:"]
            for item in entries:
                detail = f" ({item['detail']})" if item.get("detail") else ""
                lines.append(f"  [{item.get('ts', '')}] {item.get('action', '')}: {item.get('outcome', '')}{detail}")
            return "\n".join(lines)
        if command in {"/listen", "/mic"}:
            return (
                "Use /listen directly at the 'You: ' prompt in the CLI to start a "
                "one-shot push-to-talk recording (typed chat is always available)."
            )
        return f"Unknown command {command}. Type /help to see the available commands."

    def _help_text(self) -> str:
        return "\n".join(
            [
                f"{self.name} commands:",
                "  /help              Show this help",
                "  /status            Show active provider and local data counts",
                "  /doctor            Run system health checks",
                "  /audit             Show recent local OS/deletion audit log",
                "  /listen            Listen once with the microphone (push-to-talk, local)",
                "  /memory            List saved memories",
                "  /remember <text>   Save a short memory (never secrets or medical details)",
                "  /forget            Show which memory to remove",
                "  /forget <number>   Delete one saved memory",
                "  /forget all        Delete every saved memory (asks for confirmation)",
                "  /history [n]       Show the latest n conversation messages (default 10)",
                "  /clear-history     Delete all conversation history (asks for confirmation)",
                "  /confirm           Confirm a pending deletion (or type yes)",
                "  /cancel            Cancel a pending deletion (or type no)",
                "  /exit              Close the assistant",
                "Skills: time, date, timer <5 minutes>, timers, cancel timers,",
                "  stopwatch / stop stopwatch, calc <expr>, 15% of 200,",
                "  convert <10 km to miles>, weather [city], battery, sysinfo,",
                "  take a screenshot, volume up/down/mute, read clipboard, copy <text>,",
                "  flip a coin, roll a die, joke,",
                "  open <notepad|calculator|chrome|edge|vscode|youtube|...>,",
                "  search <query>, play <song> on youtube, wiki <topic>.",
                "Natural phrases: 'remember that ...' saves a memory;",
                "'forget everything' asks before deleting memories and history.",
                "Voice replies: /status shows whether local TTS is on or text-only.",
                f"Active mode: {self.provider.display_name}.",
            ]
        )

    def _status_text(self) -> str:
        lines = [
            f"Assistant: {self.name}",
            f"Provider: {self.provider.display_name}",
            f"Provider details: {self.provider.details}",
            f"Memory database: {self.memory.path} (local SQLite)",
            f"Saved memories: {self.memory.memory_count()}",
            f"Conversation history messages: {self.memory.history_count()}",
            "Speech:",
        ]
        lines.extend(f"  {line}" for line in format_speech_status_lines(self.speech.status()))
        return "\n".join(lines)

    def _memory_text(self) -> str:
        memories = self.memory.list_memories()
        if not memories:
            return "No saved memories yet. Use /remember <text> to save one."
        lines = ["Saved memories (local SQLite):"]
        lines.extend(self._format_memory(memory) for memory in memories)
        lines.append("Use /forget <number> to delete one, or /forget all to delete all after confirmation.")
        return "\n".join(lines)

    @staticmethod
    def _format_memory(memory: Memory) -> str:
        return f"#{memory.id} [{_display_time(memory.created_at)}] {memory.content}"

    def _save_memory(self, content: str) -> str:
        text = content.strip()
        if not text:
            return "Use /remember <text> to save a short memory."
        try:
            memory_id = self.memory.add_memory(text)
        except SensitiveContentError as error:
            return (
                f"I won't save that because it looks like it contains {error.category}. "
                "Please remove the sensitive part. Secrets and medical details are never saved."
            )
        except ValueError as error:
            return f"I couldn't save that memory: {error}"
        except RuntimeError as error:
            return f"I couldn't save that memory. {error}"
        return f"Got it. I saved memory #{memory_id}. Use /memory to view it or /forget {memory_id} to remove it."

    def _forget(self, argument: str) -> str:
        if not argument:
            memories = self.memory.list_memories()
            if not memories:
                return "No saved memories to remove."
            lines = ["Which memory should I remove? Use /forget <number>, or /forget all to delete all after confirmation."]
            lines.extend(self._format_memory(memory) for memory in memories)
            return "\n".join(lines)

        lowered = argument.lower()
        if lowered in {"all", "*"}:
            count = self.memory.memory_count()
            if count == 0:
                return "No saved memories to remove."
            self._pending = ("memories_all", count)
            return (
                f"Delete all {count} saved memories? This cannot be undone. "
                "Conversation history will stay. Type /confirm (or yes) to proceed, or /cancel (or no) to keep them."
            )

        raw_id = argument.lstrip("#").strip()
        if raw_id.isdigit():
            memory_id = int(raw_id)
            try:
                deleted = self.memory.delete_memory(memory_id)
            except (ValueError, RuntimeError) as error:
                return f"I couldn't delete that memory. {error}"
            if deleted:
                return f"Deleted memory #{memory_id}."
            return f"I couldn't find memory #{memory_id}. Type /memory to see saved memory numbers."
        return (
            "Please use /forget <number> to remove one memory, or /forget all to delete every "
            "saved memory after confirmation. Type /forget with no extra text to see the list."
        )

    def _history_text(self, argument: str) -> str:
        limit = 10
        if argument:
            if not argument.lstrip("+-").isdigit():
                return "Use /history or /history <number>, for example /history 10."
            limit = int(argument)
            if limit < 1 or limit > 50:
                return "Please choose a history count between 1 and 50, for example /history 10."
        messages = self.memory.recent_messages(limit)
        if not messages:
            return "No conversation history yet."
        lines = [f"Last {len(messages)} conversation message(s):"]
        for item in messages:
            speaker = "You" if item.role == "user" else self.name
            lines.append(f"[{_display_time(item.created_at)}] {speaker}: {item.content}")
        return "\n".join(lines)

    def _run_pending(self) -> str:
        assert self._pending is not None
        action, _ = self._pending
        self._pending = None
        if action == "memories_all":
            deleted = self.memory.delete_all_memories()
            self.audit.record("delete_all_memories", f"{deleted} memories")
            return f"Done. I deleted {deleted} saved memories. Conversation history was not changed."
        if action == "history":
            deleted = self.memory.clear_history()
            self.audit.record("clear_history", f"{deleted} messages")
            return (
                f"Done. I deleted {deleted} messages from the local conversation history. "
                "Saved memories were not changed."
            )
        if action == "everything":
            memories = self.memory.delete_all_memories()
            history = self.memory.clear_history()
            self.audit.record("forget_everything", f"{memories} memories, {history} messages")
            return (
                f"Done. I deleted {memories} saved memories and {history} conversation history messages."
            )
        return "Nothing was deleted."

    # ----- normal chat -----
    def _chat(self, text: str) -> AssistantResponse:
        category = detect_sensitive(text)
        if category:
            message = (
                f"I won't save or send that because it looks like it contains {category}. "
                "Please remove the sensitive part and try again."
            )
            return AssistantResponse(message, speak_text=message)

        history = self.memory.recent_messages(20)
        try:
            reply = self.provider.generate(self.system_prompt, history, text)
        except ProviderError as error:
            message = f"I couldn't get a reply from {self.provider.display_name}. {error}"
            return AssistantResponse(message, speak_text=message)
        except Exception:
            message = (
                "I couldn't get a reply from the assistant provider because of an unexpected error. "
                "Please try again. Type /status to check the active mode."
            )
            return AssistantResponse(message, speak_text=message)

        reply = (reply or "").strip() if isinstance(reply, str) else ""
        if not reply:
            message = "The provider returned an empty reply. Please try again."
            return AssistantResponse(message, speak_text=message)

        note = self._save_turn(text, reply)
        text_reply = f"{reply}\n{note}" if note else reply
        # Only the assistant's actual reply is spoken; the small storage note
        # is shown as text so it isn't read aloud every turn.
        return AssistantResponse(text_reply, speak_text=reply)

    def _save_turn(self, user_text: str, reply: str) -> str | None:
        if not self.config.memory.store_history:
            return None
        # Apply the same safety rules before writing either half of the turn.
        if detect_sensitive(reply) or len(user_text) > MAX_MESSAGE_LENGTH or len(reply) > MAX_MESSAGE_LENGTH:
            return "(This exchange was not saved to conversation history because it was too long or looked sensitive.)"
        try:
            self.memory.add_message("user", user_text)
            self.memory.add_message("assistant", reply)
        except SensitiveContentError:
            return "(This exchange was not saved to conversation history because it looked sensitive.)"
        except ValueError:
            return "(This exchange was not saved to conversation history because it was too long.)"
        except RuntimeError as error:
            return f"(Note: I couldn't save this exchange to local history. {error})"
        return None
