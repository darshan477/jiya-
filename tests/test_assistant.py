from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.assistant import Assistant
from app.config import load_config
from app.memory import MemoryStore
from app.providers import LlmProvider, ProviderError
from tests.helpers import config_dict, write_config


class FakeProvider(LlmProvider):
    display_name = "Fake test provider (local)"
    details = "Local fake provider used only by tests."
    is_remote = False

    def __init__(self, reply="Fake reply.", error=None):
        self.reply = reply
        self.error = error
        self.calls = []

    def generate(self, system_prompt, history, user_text):
        self.calls.append(
            {
                "system_prompt": system_prompt,
                "history": [(item.role, item.content) for item in history],
                "user_text": user_text,
            }
        )
        if self.error is not None:
            raise self.error
        return self.reply


class AssistantTestBase(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.make_assistant()

    def make_assistant(self, provider=None, **section_updates):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        data = config_dict(**section_updates)
        self.config_path = write_config(self.root, data)
        self.config = load_config(self.config_path)
        self.memory = MemoryStore(self.config.memory.database_path)
        self.provider = provider if provider is not None else FakeProvider()
        self.assistant = Assistant(self.config, self.memory, self.provider)
        return self.assistant


class AssistantCommandTests(AssistantTestBase):
    def test_help_lists_required_commands_and_active_mode(self):
        reply = self.assistant.handle_input("/help").text
        for command in ("/help", "/memory", "/forget", "/clear-history", "/exit", "/status", "/history", "/confirm", "/cancel"):
            self.assertIn(command, reply)
        self.assertIn("Fake test provider", reply)

    def test_status_shows_provider_and_counts_without_secrets(self):
        self.memory.add_memory("I like tea.")
        self.assistant.handle_input("hello")
        reply = self.assistant.handle_input("/status").text
        self.assertIn("Jiya", reply)
        self.assertIn("Fake test provider", reply)
        self.assertIn("Saved memories: 1", reply)
        self.assertIn("Conversation history messages: 2", reply)
        self.assertIn("TTS: text-only", reply)
        self.assertIn("STT: off", reply)

    def test_remember_memory_and_forget_by_number(self):
        reply = self.assistant.handle_input("/remember I prefer short answers").text
        self.assertIn("saved memory #1", reply)
        self.assertEqual([m.content for m in self.memory.list_memories()], ["I prefer short answers"])

        listing = self.assistant.handle_input("/memory").text
        self.assertIn("#1", listing)
        self.assertIn("I prefer short answers", listing)

        ask = self.assistant.handle_input("/forget").text
        self.assertIn("Which memory", ask)
        self.assertIn("#1", ask)

        missing = self.assistant.handle_input("/forget 99").text
        self.assertIn("couldn't find memory #99", missing)

        deleted = self.assistant.handle_input("/forget #1").text
        self.assertIn("Deleted memory #1", deleted)
        self.assertIn("No saved memories", self.assistant.handle_input("/memory").text)

    def test_sensitive_memory_is_rejected(self):
        reply = self.assistant.handle_input("/remember my password is hunter2").text
        self.assertIn("won't save", reply)
        self.assertIn("a password", reply)
        self.assertEqual(self.memory.memory_count(), 0)

    def test_natural_remember_does_not_call_provider(self):
        reply = self.assistant.handle_input("remember that I like green tea").text
        self.assertIn("saved memory #1", reply)
        self.assertEqual(self.memory.list_memories()[0].content, "I like green tea")
        self.assertEqual(self.provider.calls, [])

        reply = self.assistant.handle_input("take a note buy milk").text
        self.assertIn("saved memory #2", reply)
        self.assertEqual(self.memory.memory_count(), 2)

    def test_forget_all_requires_confirmation_and_cancel_keeps_data(self):
        self.memory.add_memory("one")
        self.memory.add_memory("two")
        prompt = self.assistant.handle_input("/forget all").text
        self.assertIn("Delete all 2 saved memories", prompt)
        self.assertEqual(self.memory.memory_count(), 2)
        cancelled = self.assistant.handle_input("/cancel").text
        self.assertIn("Cancelled", cancelled)
        self.assertEqual(self.memory.memory_count(), 2)

        self.assistant.handle_input("/forget all")
        confirmed = self.assistant.handle_input("/confirm").text
        self.assertIn("deleted 2 saved memories", confirmed.lower())
        self.assertEqual(self.memory.memory_count(), 0)

    def test_plain_yes_and_no_work_for_confirmation(self):
        self.memory.add_memory("one")
        self.assistant.handle_input("/forget all")
        self.assertIn("Cancelled", self.assistant.handle_input("no").text)
        self.assertEqual(self.memory.memory_count(), 1)
        self.assistant.handle_input("/forget all")
        self.assertIn("Done", self.assistant.handle_input("yes").text)
        self.assertEqual(self.memory.memory_count(), 0)

    def test_other_input_cancels_pending_deletion(self):
        self.memory.add_memory("one")
        self.assistant.handle_input("/forget all")
        # Moving on to another command must cancel the old confirmation prompt.
        help_reply = self.assistant.handle_input("/help").text
        self.assertIn("/clear-history", help_reply)
        self.assertEqual(self.memory.memory_count(), 1)
        later = self.assistant.handle_input("/confirm").text
        self.assertIn("nothing waiting for confirmation", later)
        self.assertEqual(self.memory.memory_count(), 1)

    def test_clear_history_requires_confirmation(self):
        self.assistant.handle_input("hello")
        self.assertEqual(self.memory.history_count(), 2)
        prompt = self.assistant.handle_input("/clear-history").text
        self.assertIn("Delete all 2 messages", prompt)
        self.assertEqual(self.memory.history_count(), 2)
        self.assertIn("Cancelled", self.assistant.handle_input("/cancel").text)
        self.assertEqual(self.memory.history_count(), 2)

        self.assistant.handle_input("/clear-history")
        done = self.assistant.handle_input("/confirm").text
        self.assertIn("deleted 2 messages", done.lower())
        self.assertEqual(self.memory.history_count(), 0)
        self.assertIn("already empty", self.assistant.handle_input("/clear-history").text)

    def test_history_command_and_limit_validation(self):
        self.assertEqual(self.assistant.handle_input("/history").text, "No conversation history yet.")
        self.assistant.handle_input("first")
        self.assistant.handle_input("second")
        reply = self.assistant.handle_input("/history 2").text
        self.assertIn("You: second", reply)
        self.assertNotIn("You: first", reply)
        self.assertIn("Fake reply.", reply)
        self.assertIn("between 1 and 50", self.assistant.handle_input("/history 0").text)
        self.assertIn("between 1 and 50", self.assistant.handle_input("/history 51").text)
        self.assertIn("Use /history", self.assistant.handle_input("/history abc").text)

    def test_unknown_command_is_friendly(self):
        reply = self.assistant.handle_input("/dance").text
        self.assertIn("Unknown command", reply)
        self.assertIn("/help", reply)

    def test_exit_sets_should_exit(self):
        response = self.assistant.handle_input("/exit")
        self.assertTrue(response.should_exit)
        self.assertIn("Bye", response.text)


class AssistantChatTests(AssistantTestBase):
    def test_chat_calls_provider_saves_history_and_passes_context(self):
        self.provider.reply = "Hello! Nice to meet you."
        reply = self.assistant.handle_input("Hi, I am learning Python.")
        self.assertEqual(reply.text, "Hello! Nice to meet you.")
        self.assertEqual(self.memory.history_count(), 2)
        self.assertEqual(self.memory.recent_messages(2)[0].content, "Hi, I am learning Python.")

        self.provider.reply = "Python is a great language."
        self.assistant.handle_input("What do you think?")
        self.assertEqual(len(self.provider.calls), 2)
        second = self.provider.calls[1]
        self.assertIn("Jiya", second["system_prompt"])
        self.assertIn("cheerful, curious, patient, respectful", second["system_prompt"])
        self.assertEqual(
            second["history"],
            [("user", "Hi, I am learning Python."), ("assistant", "Hello! Nice to meet you.")],
        )
        self.assertEqual(second["user_text"], "What do you think?")
        self.assertEqual(self.memory.history_count(), 4)

    def test_sensitive_chat_is_not_sent_or_saved(self):
        reply = self.assistant.handle_input("my password is hunter2").text
        self.assertIn("won't save or send", reply)
        self.assertIn("a password", reply)
        self.assertEqual(self.provider.calls, [])
        self.assertEqual(self.memory.history_count(), 0)

    def test_sensitive_provider_reply_is_not_saved(self):
        self.provider.reply = "Here is a token: sk-or-v1-1234567890abcdefghijklmnop"
        reply = self.assistant.handle_input("Give me an example token")
        self.assertIn("not saved", reply.text)
        self.assertEqual(self.memory.history_count(), 0)
        self.assertNotIn("sk-or-v1-1234567890abcdefghijklmnop".encode(), self.memory.path.read_bytes())

    def test_provider_error_is_explained_and_not_saved(self):
        provider = FakeProvider(error=ProviderError("The network is unavailable."))
        assistant = self.make_assistant(provider=provider)
        reply = assistant.handle_input("hello").text
        self.assertIn("couldn't get a reply", reply)
        self.assertIn("The network is unavailable.", reply)
        self.assertEqual(self.memory.history_count(), 0)

    def test_yes_without_pending_prompt_does_not_delete(self):
        self.memory.add_memory("keep me")
        self.memory.add_message("user", "keep this chat")
        reply = self.assistant.handle_input("yes").text
        self.assertIn("nothing waiting", reply)
        self.assertEqual(self.memory.memory_count(), 1)
        self.assertEqual(self.memory.history_count(), 1)

    def test_natural_forget_everything_confirms_both(self):
        self.memory.add_memory("one")
        self.assistant.handle_input("hello")
        prompt = self.assistant.handle_input("forget everything").text
        self.assertIn("1 saved memories", prompt)
        self.assertIn("2 conversation history messages", prompt)
        self.assertEqual(self.memory.memory_count(), 1)
        self.assertEqual(self.memory.history_count(), 2)
        done = self.assistant.handle_input("/confirm").text
        self.assertIn("1 saved memories", done)
        self.assertIn("2 conversation history messages", done)
        self.assertEqual(self.memory.memory_count(), 0)
        self.assertEqual(self.memory.history_count(), 0)

    def test_store_history_false_skips_history_writes(self):
        assistant = self.make_assistant(memory={"store_history": False})
        reply = assistant.handle_input("hello")
        self.assertEqual(reply.text, "Fake reply.")
        self.assertEqual(self.memory.history_count(), 0)
        self.assertEqual(len(self.provider.calls), 1)

    def test_custom_persona_is_used_in_prompt(self):
        assistant = self.make_assistant(assistant={"name": "Momo"})
        assistant.handle_input("hello")
        self.assertIn("Momo", self.provider.calls[0]["system_prompt"])
        self.assertNotIn("You are Jiya", self.provider.calls[0]["system_prompt"])
        self.assertIn("Momo", assistant.handle_input("/status").text)

    def test_chat_exposes_reply_for_speech_without_storage_note(self):
        self.provider.reply = "Here is a token: sk-or-v1-1234567890abcdefghijklmnop"
        response = self.assistant.handle_input("Give me an example token")
        self.assertEqual(response.speak_text, self.provider.reply)
        self.assertIn("not saved", response.text)
        self.assertNotIn("not saved", response.speak_text)

        self.provider.reply = "Fake reply."
        normal = self.assistant.handle_input("hello")
        self.assertEqual(normal.speak_text, "Fake reply.")
        self.assertIsNone(self.assistant.handle_input("/help").speak_text)
        self.assertIsNone(self.assistant.handle_input("/memory").speak_text)


if __name__ == "__main__":
    unittest.main()
