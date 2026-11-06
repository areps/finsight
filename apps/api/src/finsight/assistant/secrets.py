"""Never persist (or send) passwords, API keys, PINs or full card/account numbers typed into the chat.
Scrubbed before storing *and* before anything goes to Claude; the owner is told what was removed."""

import re

_RULES: list[tuple[re.Pattern, str, str]] = [
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"), "[removed: API key]", "an API key"),
    (re.compile(r"\b(?:sk|pk|rk)[-_][A-Za-z0-9_\-]{16,}"), "[removed: API key]", "an API key"),
    (
        re.compile(r"(?i)\b(pass(?:word|wd|code)?|kata\s*laluan|pin|otp|tac|secret|token)\b(\s*(?:is|=|:|-)?\s*)(\S+)"),
        r"\1\2[removed]",
        "a password / PIN / code",
    ),
    (re.compile(r"(?<!\d)(?:\d[ -]?){12,19}(?!\d)"), "[removed: long number]", "a full card or account number"),
    (re.compile(r"\b[A-Fa-f0-9]{32,}\b"), "[removed: secret]", "a long secret-looking string"),
    (re.compile(r"\$argon2id?\$[^\s]+"), "[removed: password hash]", "a password hash"),
]


def scrub(text: str) -> tuple[str, list[str]]:
    found: list[str] = []
    for pat, repl, what in _RULES:
        text, n = pat.subn(repl, text)
        if n and what not in found:
            found.append(what)
    return text, found


def scrub_identifiers(text: str) -> str:
    """For data (transaction descriptions, document text): remove card / account numbers, API keys and hashes, but keep
    ordinary words — a merchant called "Secret Recipe" or "TAC Motors" is not a password."""
    for pat, repl, what in _RULES:
        if what != "a password / PIN / code":
            text = pat.sub(repl, text)
    return text
