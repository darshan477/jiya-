"""Small privacy filter used before any text is sent or saved.

The assistant does not try to detect every possible secret. It blocks common
high-risk patterns: passwords, API keys/tokens, card numbers, government IDs,
bank details, and personal medical details.
"""

from __future__ import annotations

import re


class SensitiveContentError(ValueError):
    """Raised when text looks sensitive and must not be stored."""

    def __init__(self, category: str):
        self.category = category
        super().__init__(f"Text looks like it contains {category} and will not be stored.")


_TOKEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-(?:or-v1-|proj-|live-|test-)?[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}\b"),
    re.compile(r"\b[A-Za-z0-9_-]{24,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{20,}\b"),  # Discord-style token
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{12,}\b"),
)
_SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)\b(?:api[\s_-]?key|openrouter(?:[\s_-]?(?:api[\s_-]?)?key)?|"
    r"access[\s_-]?token|refresh[\s_-]?token|auth[\s_-]?token|secret(?:[\s_-]?key)?|"
    r"client[\s_-]?secret|token)\b\s*(?:is|are|was|=|:)\s*['\"]?"
    r"[A-Za-z0-9._~+/=-]{6,}"
)
_ENV_SECRET_RE = re.compile(
    r"(?i)\b(?:[A-Z0-9]+_)*(?:API_KEY|ACCESS_TOKEN|REFRESH_TOKEN|SECRET_KEY|CLIENT_SECRET|"
    r"PASSWORD|PASSCODE|TOKEN)\b\s*=\s*['\"]?[^\s'\"]{4,}"
)
_PASSWORD_ASSIGNMENT_RE = re.compile(
    r"(?i)\b(?:password|passcode|passphrase|pwd|pin)\b\s*(?:is|are|was|=|:)\s*"
    r"(?!not\b|required\b|reset\b|incorrect\b|wrong\b|correct\b|strong\b|weak\b|"
    r"missing\b|changed\b|stored\b|saved\b|protected\b|hidden\b)\S+"
)
_CARD_CONTEXT_RE = re.compile(
    r"(?i)\b(?:card(?:\s+number)?|credit\s+card|debit\s+card)\b\s*(?:number\s*)?(?:is|=|:)\s*"
    r"(?:\d[ -]?){12,18}\d\b"
)
_CARD_CANDIDATE_RE = re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_AADHAAR_RE = re.compile(r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
_PASSPORT_RE = re.compile(
    r"(?i)\bpassport(?:\s+number)?\s*(?:is|=|:)?\s*[A-Z]{1,2}\d{6,8}\b|"
    r"\bpassport(?:\s+number)?\s*(?:is|=|:)\s*[A-Z0-9]{6,9}\b"
)
_BANK_RE = re.compile(
    r"(?i)\b(?:bank\s+account|account\s+number|routing\s+number|ifsc|iban)\b"
    r"(?:\s*(?:is|number|=|:)\s*|\s+)(?=[A-Z0-9 -]*\d)[A-Z0-9][A-Z0-9 -]{5,}\b"
)

_MEDICAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)\b(?:i\s+was\s+diagnosed|i(?:'m| am)\s+diagnosed|diagnosed\s+with)\b"
    ),
    re.compile(
        r"(?i)\bmy\s+(?:doctor|diagnosis|medication|medicine|prescription|dosage|dose|"
        r"blood\s+(?:pressure|sugar|test)|medical\s+(?:condition|history|record)|"
        r"symptoms?|therapy|therapist|surgery|allergy|allergies)\b"
    ),
    re.compile(
        r"(?i)\b(?:doctor|physician)\s+(?:prescribed|said|diagnosed|told\s+me)\b"
    ),
    re.compile(
        r"(?i)\bi\s+(?:have|had|'ve\s+got|'m\s+having)\s+(?:a\s+|an\s+)?(?:type\s+\d\s+)?"
        r"(?:diabetes|cancer|asthma|hiv|aids|depression|anxiety|migraine|pregnan(?:t|cy)|"
        r"fever|cough|infection|fracture|medical\s+condition)\b"
    ),
    re.compile(
        r"(?i)\bi(?:'m| am)?\s+(?:take|taking|use|using)\b.{0,30}\b"
        r"(?:\d+\s?mg|medication|medicine|tablet|pills?|insulin|inhaler|prescription)\b"
    ),
    re.compile(r"(?i)\bi(?:'m| am)\s+pregnan(?:t|cy)?\b|\bi\s+am\s+pregnant\b"),
    re.compile(r"(?i)\b(?:my|i\s+have)\s+[A-Za-z ]{0,20}\b(?:prescription|medication)\b"),
)


def _luhn_valid(digits: str) -> bool:
    total = 0
    for index, character in enumerate(reversed(digits)):
        value = ord(character) - 48
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _contains_card_number(text: str) -> bool:
    if _CARD_CONTEXT_RE.search(text):
        return True
    for match in _CARD_CANDIDATE_RE.finditer(text):
        digits = re.sub(r"[ -]", "", match.group(0))
        if 13 <= len(digits) <= 19 and _luhn_valid(digits):
            return True
    return False


def detect_sensitive(text: str) -> str | None:
    """Return a friendly category if text looks sensitive, otherwise None."""
    if not isinstance(text, str) or not text.strip():
        return None
    for pattern in _TOKEN_PATTERNS:
        if pattern.search(text):
            return "an API key or token"
    if _SECRET_ASSIGNMENT_RE.search(text) or _ENV_SECRET_RE.search(text):
        return "an API key or token"
    if _PASSWORD_ASSIGNMENT_RE.search(text):
        return "a password"
    if _contains_card_number(text):
        return "a card number"
    if _SSN_RE.search(text) or _AADHAAR_RE.search(text) or _PASSPORT_RE.search(text):
        return "a government ID number"
    if _BANK_RE.search(text):
        return "bank account details"
    for pattern in _MEDICAL_PATTERNS:
        if pattern.search(text):
            return "medical information"
    return None


def contains_sensitive(text: str) -> bool:
    return detect_sensitive(text) is not None
