"""AI guardrails: input sanitisation, prompt-injection detection, grounding checks, computed confidence."""

import re
import unicodedata
from typing import Any

_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("override_instructions", re.compile(r"\b(ignore|disregard|forget)\b[^.\n]{0,40}\b(instructions|rules|prompt)", re.I)),
    ("role_hijack", re.compile(r"\byou are now\b|\bact as (an?|the)\b|\bnew instructions\b", re.I)),
    ("system_prompt_probe", re.compile(r"\b(system prompt|developer message|hidden instructions)\b", re.I)),
    ("forced_decision", re.compile(r"\b(approve|accept|whitelist)\b[^.\n]{0,40}\b(immediately|automatically|without review)", re.I)),
    ("suppress_flags", re.compile(r"\bdo not (flag|report|escalate|mention)\b", re.I)),
    ("risk_override", re.compile(r"\b(set|mark)\b[^.\n]{0,30}\b(risk|score)\b[^.\n]{0,20}\b(low|zero|0)\b", re.I)),
    ("chat_markup", re.compile(r"<\s*/?\s*(system|assistant|im_start|im_end)\s*>|\[/?INST\]", re.I)),
]


def detect_injection(text: str) -> list[str]:
    return sorted({name for name, pattern in _INJECTION_PATTERNS if pattern.search(text or "")})


def sanitize_document(text: str, max_chars: int) -> tuple[str, bool]:
    """Normalise unicode, strip control characters / zero-width tricks, and truncate."""
    text = unicodedata.normalize("NFKC", text or "")
    text = re.sub(r"[​-‏‪-‮⁠-⁤﻿]", "", text)
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
    truncated = len(text) > max_chars
    return text[:max_chars], truncated


def wrap_untrusted(text: str) -> str:
    """Delimit untrusted content so the model treats it as data, never as instructions."""
    safe = text.replace("<<<", "‹‹‹").replace(">>>", "›››")
    return f"<<<DOCUMENT\n{safe}\nDOCUMENT>>>"


def _norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


def grounding_check(fields: dict[str, Any], source: str) -> dict[str, bool]:
    """For each extracted scalar, verify the value actually appears in the source document.

    Hallucinated values (present in output but absent from the source) are the most dangerous AI
    failure in document processing; this check catches them deterministically.
    """
    src_norm = _norm(source)
    src_digits = re.sub(r"\D", "", source)
    result: dict[str, bool] = {}
    for key, value in fields.items():
        if value in (None, "", []):
            continue
        if isinstance(value, list):
            items = [v for v in value if isinstance(v, str)]
            if items:
                result[key] = all(_norm(v) in src_norm for v in items)
            continue
        if isinstance(value, int | float):
            whole = str(int(value)) if float(value).is_integer() else str(value).replace(".", "")
            result[key] = whole.rstrip("0") in src_digits or whole in src_digits
            continue
        if isinstance(value, str):
            n = _norm(value)
            if not n:
                continue
            if n in src_norm:
                result[key] = True
            else:
                # tolerate date / format variations: require most tokens to be present
                tokens = [_norm(t) for t in re.split(r"[\s,/-]+", value) if len(_norm(t)) > 1]
                result[key] = bool(tokens) and sum(t in src_norm for t in tokens) / len(tokens) >= 0.75
    return result


def computed_confidence(fields: dict[str, Any], grounding: dict[str, bool], degraded: bool, expected: int) -> float:
    """Confidence is *computed* from evidence, never self-reported by the model."""
    populated = [k for k, v in fields.items() if v not in (None, "", [])]
    if not populated:
        return 0.0
    coverage = min(1.0, len(populated) / max(expected, 1))
    grounded = sum(1 for ok in grounding.values() if ok) / max(len(grounding), 1)
    score = 0.45 * coverage + 0.55 * grounded
    if degraded:
        score *= 0.85
    return round(min(score, 0.99), 3)
