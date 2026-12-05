"""Sensitive log and evidence redaction applied before any LLM call."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

REDACTION_RULES: list[tuple[str, re.Pattern[str], str]] = [
    (
        "connection_strings",
        re.compile(r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://[^\s'\"<>]+", re.IGNORECASE),
        "[REDACTED_CONNECTION_STRING]",
    ),
    (
        "jwts",
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
        "[REDACTED_JWT]",
    ),
    (
        "api_keys",
        re.compile(
            r"(?:\bAIza[0-9A-Za-z_-]{20,}\b|\bAQ\.[A-Za-z0-9_-]{20,}\b|\bAKIA[0-9A-Z]{16}\b|\bsk-[A-Za-z0-9_-]{16,}\b)"
        ),
        "[REDACTED_API_KEY]",
    ),
    (
        "bearer_tokens",
        re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{12,}", re.IGNORECASE),
        "Bearer [REDACTED_TOKEN]",
    ),
    (
        "passwords_and_secrets",
        re.compile(
            r"(?i)\b(password|passwd|pwd|secret|token|api_key|apikey|access_token|auth_token|credential)\s*[:=]\s*['\"]?[^\s,;'\"]{4,}['\"]?"
        ),
        r"\1=[REDACTED_SECRET]",
    ),
    (
        "emails",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (
        "ip_addresses",
        re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\b"),
        "[REDACTED_IP]",
    ),
]


def redact_text(text: str) -> tuple[str, dict[str, int]]:
    """Redact sensitive tokens, credentials, PII, and IPs from a string; return (redacted, counts)."""
    counts: Counter[str] = Counter()
    out = text
    for category, pattern, replacement in REDACTION_RULES:
        out, n = pattern.subn(replacement, out)
        if n > 0:
            counts[category] += n
    return out, dict(counts)


def redact_structure(obj: Any) -> tuple[Any, dict[str, int]]:
    """Recursively redact all string values in nested dicts/lists; return (redacted_obj, total_counts)."""
    total: Counter[str] = Counter()

    def _walk(val: Any) -> Any:
        if isinstance(val, str):
            cleaned, c = redact_text(val)
            total.update(c)
            return cleaned
        if isinstance(val, list):
            return [_walk(item) for item in val]
        if isinstance(val, dict):
            return {k: _walk(v) for k, v in val.items()}
        return val

    redacted = _walk(obj)
    return redacted, dict(total)
