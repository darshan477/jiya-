from __future__ import annotations

import unittest

from app.privacy import contains_sensitive, detect_sensitive


class PrivacyTests(unittest.TestCase):
    def test_passwords_and_pins_are_detected(self):
        for text in (
            "my password is hunter2",
            "password: CorrectHorseBattery",
            "my PIN = 4821",
            "passphrase is open sesame please",
        ):
            with self.subTest(text=text):
                self.assertEqual(detect_sensitive(text), "a password")

    def test_api_keys_and_tokens_are_detected(self):
        for text in (
            "here is my key sk-or-v1-1234567890abcdefghijklmnop",
            "token ghp_abcdefghijklmnopqrstuvwxyz0123456789",
            "Authorization: Bearer abcdef1234567890secret",
            "api_key=abcdef1234567890",
            "OPENROUTER_API_KEY=some-secret-value",
            "my access token is abcdef1234567890",
        ):
            with self.subTest(text=text):
                self.assertEqual(detect_sensitive(text), "an API key or token")

    def test_card_numbers_are_detected(self):
        for text in (
            "my card number is 4111 1111 1111 1111",
            "4111111111111111",
            "card: 5555-5555-5555-4444",
        ):
            with self.subTest(text=text):
                self.assertEqual(detect_sensitive(text), "a card number")

    def test_government_ids_are_detected(self):
        for text in (
            "my SSN is 123-45-6789",
            "Aadhaar 1234 5678 9012",
            "passport number is A1234567",
        ):
            with self.subTest(text=text):
                self.assertEqual(detect_sensitive(text), "a government ID number")

    def test_bank_details_are_detected(self):
        for text in (
            "my IBAN is GB82WEST12345698765432",
            "bank account number is 123456789012345",
            "IFSC SBIN0001234",
        ):
            with self.subTest(text=text):
                self.assertEqual(detect_sensitive(text), "bank account details")

    def test_personal_medical_details_are_detected(self):
        for text in (
            "I was diagnosed with asthma",
            "my doctor prescribed amoxicillin",
            "I take metformin 500mg daily",
            "I have diabetes",
            "I'm pregnant",
            "my blood pressure is high",
        ):
            with self.subTest(text=text):
                self.assertEqual(detect_sensitive(text), "medical information")

    def test_ordinary_chat_is_not_flagged(self):
        for text in (
            "How do I reset my password?",
            "Why is my password required?",
            "What is diabetes?",
            "I have a question about diabetes.",
            "Can you explain credit cards?",
            "Tell me about Japan and its language.",
            "I am taking a break for five minutes.",
            "Where can I find my account number online?",
            "What is the capital of France?",
            "Remember that I like green tea.",
            "Write a short poem about rain.",
            "",
        ):
            with self.subTest(text=text):
                self.assertIsNone(detect_sensitive(text), msg=f"unexpectedly flagged: {text!r}")
                self.assertFalse(contains_sensitive(text))


if __name__ == "__main__":
    unittest.main()
