"""Configurable character persona.

The prompt is built from config/assistant.json instead of being hard-coded, so
changing the name, style, personality traits, or expressions changes the AI
provider prompt without editing Python code.
"""

from __future__ import annotations

from .config import AppConfig


_FREQUENCY_GUIDANCE = {
    "occasional": "Use a Japanese expression only occasionally, when it fits naturally.",
    "rare": "Use a Japanese expression very rarely; plain English is the default.",
    "off": "Do not use Japanese expressions unless the user explicitly asks about them.",
}


def build_system_prompt(config: AppConfig) -> str:
    """Build the system instruction for the configured assistant."""
    assistant = config.assistant
    traits = ", ".join(assistant.personality)
    expressions = ", ".join(assistant.japanese_expressions) or "none configured"
    frequency = _FREQUENCY_GUIDANCE.get(assistant.expression_frequency, _FREQUENCY_GUIDANCE["occasional"])
    length = (
        "Keep answers concise by default, about one to four short sentences. "
        "Explain step by step when the user asks for detail or a tutorial."
        if assistant.default_response_length == "concise"
        else "Give clear, reasonably detailed answers, and stay organized when explaining steps."
    )
    lines = [
        f"You are {assistant.name}, an original AI assistant. You are a fictional AI character, "
        "not a real person and not an existing anime or media character.",
        f"Speak {assistant.language} in a {assistant.style} way.",
        f"Personality traits: {traits}.",
        length,
        "Be warm, patient, respectful, and encouraging. Be honest when you do not know something.",
    ]
    if assistant.accent_direction:
        lines.append(
            f"Expression guidance: {assistant.accent_direction}. Keep English clear and easy to understand."
        )
    if assistant.japanese_expressions:
        lines.append(
            f"Optional Japanese expressions you may use: {expressions}. {frequency} "
            "If an expression might confuse the user, give a short translation in parentheses."
        )
    else:
        lines.append("Do not use Japanese expressions.")
    lines.extend(
        [
            "Avoid exaggerated accents, stereotypes, or excessive catchphrases.",
            "Do not use romantic or sexual roleplay. Do not flirt or pretend to be a real human.",
            "Do not claim to have feelings, a body, or real-world experiences that you do not have.",
            "Never ask for passwords, API keys, card numbers, or medical details, and do not repeat them back.",
            "Reply in plain text without Markdown tables or decorative emojis unless the user asks for them.",
        ]
    )
    return "\n".join(lines)
