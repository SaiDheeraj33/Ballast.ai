"""Deterministic natural-language understanding for conversational agents.

Used in two ways:
  * as the full dialog brain when no LLM is available (heuristic / degraded mode), and
  * as a *validator* for LLM output - every value a model claims to have extracted is re-parsed and
    type-checked here, so a hallucinated email or an impossible date never reaches the CRM.
"""

import re
from datetime import date, datetime, timedelta
from typing import Any

WORD_NUMBERS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "hundred": 100,
}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]

_INTENT_PATTERNS: dict[str, re.Pattern[str]] = {
    "opt_out": re.compile(
        r"\b(not interested|no interest|stop calling|don'?t call|do not call|remove (me|my number)|unsubscribe|"
        r"leave me alone)\b", re.I),
    "callback": re.compile(
        r"\b(call (me )?(back|later)|busy right now|i'?m (busy|driving|in a meeting)|not a good time|"
        r"another time|later please|catch you later)\b", re.I),
    "human": re.compile(
        r"\b(human|real person|representative|speak to (someone|a person|an agent)|talk to (someone|a person|an agent)|"
        r"manager|supervisor|customer care)\b", re.I),
    "wrong_number": re.compile(r"\b(wrong number|you have the wrong|no one by that name)\b", re.I),
    "goodbye": re.compile(r"\b(bye|goodbye|that'?s all|nothing else|thank you,? bye|hang up)\b", re.I),
    "affirm": re.compile(
        r"^\s*(yes|yeah|yep|yup|sure|ok|okay|correct|right|absolutely|definitely|please do|go ahead|sounds good|"
        r"that works|perfect|haan|ha|ji)\b", re.I),
    "deny": re.compile(r"^\s*(no|nope|nah|not really|never|neither|none)\b", re.I),
}
_QUESTION_START = re.compile(
    r"^\s*(what|how|when|where|why|which|who|do|does|did|can|could|is|are|will|would|should|may|tell me)\b", re.I
)

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:\+?\d[\d\s-]{8,}\d)")
_NAME_INTRO = re.compile(
    r"\b(?:my name is|my name's|this is|i am|i'm|it'?s|call me|name is)\s+([A-Za-z][A-Za-z'.-]+(?:\s+[A-Za-z][A-Za-z'.-]+){0,3})",
    re.I,
)
_NAME_STOP = {"busy", "driving", "interested", "fine", "good", "okay", "ok", "not", "here", "calling", "looking",
              "sorry", "sure", "the", "a", "in", "at", "just", "very", "really", "so", "going", "available"}


def detect_intents(text: str) -> set[str]:
    t = text or ""
    intents = {name for name, pat in _INTENT_PATTERNS.items() if pat.search(t)}
    if "?" in t or _QUESTION_START.search(t):
        intents.add("question")
    if "opt_out" in intents:
        intents.discard("affirm")
    return intents


# ------------------------------------------------------------------ value parsers
def parse_email(text: str) -> str | None:
    m = EMAIL_RE.search(text or "")
    if m:
        return m.group(0).lower().rstrip(".")
    # spoken form: "rahul dot mehta at gmail dot com"
    m = re.search(r"\b([a-z0-9]+(?:\s+(?:dot|underscore)\s+[a-z0-9]+)*)\s+at\s+([a-z0-9]+(?:\s+dot\s+[a-z0-9]+)+)\b",
                  (text or "").lower())
    if not m:
        return None
    local = re.sub(r"\s+dot\s+", ".", m.group(1))
    local = re.sub(r"\s+underscore\s+", "_", local)
    candidate = f"{local}@{re.sub(r'\s+dot\s+', '.', m.group(2))}"
    return candidate if EMAIL_RE.fullmatch(candidate) else None


def parse_phone(text: str) -> str | None:
    m = PHONE_RE.search(text or "")
    if not m:
        return None
    digits = re.sub(r"\D", "", m.group(0))
    return ("+" if m.group(0).strip().startswith("+") else "") + digits if 10 <= len(digits) <= 13 else None


def _number_token(tok: str) -> float | None:
    tok = tok.lower().replace(",", "")
    if tok in WORD_NUMBERS:
        return float(WORD_NUMBERS[tok])
    try:
        return float(tok)
    except ValueError:
        return None


_MONEY_RE = re.compile(
    r"(?:rs\.?|inr|₹|\$|usd|gbp|£)?\s*(\d[\d,]*(?:\.\d+)?|" + "|".join(WORD_NUMBERS) + r")\s*"
    r"(crores?|cr|lakhs?|lacs?|l|k|thousand|million|mn|m|hundred)?\b",
    re.I,
)
_MULTIPLIERS = {"crore": 1e7, "crores": 1e7, "cr": 1e7, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "l": 1e5,
                "k": 1e3, "thousand": 1e3, "million": 1e6, "mn": 1e6, "m": 1e6, "hundred": 100}


def parse_money(text: str) -> float | None:
    best = None
    for m in _MONEY_RE.finditer(text or ""):
        value = _number_token(m.group(1))
        if value is None:
            continue
        mult = _MULTIPLIERS.get((m.group(2) or "").lower(), 1)
        amount = value * mult
        if best is None or amount > best:
            best = amount
    return round(best, 2) if best is not None else None


def parse_number(text: str) -> float | None:
    m = re.search(r"-?\d+(?:\.\d+)?", (text or "").replace(",", ""))
    if m:
        return float(m.group(0))
    for tok in re.findall(r"[a-z]+", (text or "").lower()):
        if tok in WORD_NUMBERS:
            return float(WORD_NUMBERS[tok])
    return None


def parse_date(text: str, today: date) -> date | None:
    t = (text or "").lower()
    if re.search(r"\btoday\b", t):
        return today
    if re.search(r"\bday after tomorrow\b", t):
        return today + timedelta(days=2)
    if re.search(r"\btomorrow\b", t):
        return today + timedelta(days=1)
    m = re.search(r"\bin\s+(\d+|a|an|one|two|three|four|five|ten|fifteen|twenty|thirty)\s+(day|week|month)s?\b", t)
    if m:
        n = 1 if m.group(1) in ("a", "an") else int(_number_token(m.group(1)) or 1)
        return today + timedelta(days=n * {"day": 1, "week": 7, "month": 30}[m.group(2)])
    if re.search(r"\bnext month\b", t):
        return today + timedelta(days=30)
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", t)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.search(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{4})\b", t)  # dd/mm/yyyy (India / UK convention)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    months = "|".join(MONTHS)
    m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({months}),?\s*(\d{{4}})?\b", t) or re.search(
        rf"\b({months})\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s*(\d{{4}})?\b", t
    )
    if m:
        groups = m.groups()
        day_s, month_s = (groups[0], groups[1]) if groups[0].isdigit() else (groups[1], groups[0])
        year_s = groups[2]
        try:
            d = date(int(year_s) if year_s else today.year, MONTHS.index(month_s) + 1, int(day_s))
        except ValueError:
            return None
        if year_s or d >= today:
            return d
        return date(today.year + 1, d.month, d.day)
    nxt = bool(re.search(r"\bnext\s+(" + "|".join(WEEKDAYS) + r")", t))
    for i, wd in enumerate(WEEKDAYS):
        if re.search(rf"\b{wd}\b", t):
            delta = (i - today.weekday()) % 7 or 7
            if nxt and delta < 7:
                delta += 7 if delta <= 2 else 0
            return today + timedelta(days=delta)
    if re.search(r"\bnext week\b", t):
        return today + timedelta(days=(7 - today.weekday()))
    if re.search(r"\bthis week\b|\bsoon\b|\bearliest\b|\basap\b|\bas soon as\b", t):
        return today + timedelta(days=1)
    return None


def parse_time(text: str) -> tuple[int, int] | None:
    t = (text or "").lower()
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)", t)
    if m:
        hour, minute = int(m.group(1)), int(m.group(2) or 0)
        if m.group(3).startswith("p") and hour < 12:
            hour += 12
        if m.group(3).startswith("a") and hour == 12:
            hour = 0
        return (hour, minute) if 0 <= hour < 24 and 0 <= minute < 60 else None
    m = re.search(r"\b(\d{1,2}):(\d{2})\b", t)
    if m:
        hour, minute = int(m.group(1)), int(m.group(2))
        return (hour, minute) if 0 <= hour < 24 and 0 <= minute < 60 else None
    if "morning" in t:
        return (10, 0)
    if "afternoon" in t:
        return (14, 0)
    if "evening" in t:
        return (17, 0)
    if "noon" in t:
        return (12, 0)
    return None


def parse_name(text: str, *, asked: bool) -> str | None:
    m = _NAME_INTRO.search(text or "")
    candidate = None
    if m and m.group(1).split()[0].lower() not in _NAME_STOP:  # "I'm busy right now" is not a name
        cut: list[str] = []
        for w in m.group(1).split():
            if w.lower() in _NAME_STOP or w.lower() in {"and", "from", "with", "speaking", "here", "right", "now"}:
                break
            cut.append(w)
        candidate = " ".join(cut[:3])
    elif asked:
        cleaned = re.sub(r"[^A-Za-z' .-]", " ", text or "").strip()
        words = cleaned.split()
        if 1 <= len(words) <= 4 and not any(w.lower() in _NAME_STOP | {"yes", "no", "what", "why"} for w in words):
            candidate = " ".join(words)
    if not candidate or len(candidate) < 2:
        return None
    return " ".join(w[:1].upper() + w[1:] for w in candidate.split())


def parse_choice(text: str, options: list[str]) -> str | None:
    t = (text or "").lower()
    for opt in options:
        variants = {opt.lower(), opt.lower().replace("_", " ")}
        if any(re.search(rf"\b{re.escape(v)}\b", t) for v in variants):
            return opt
    return None


def parse_bool(text: str) -> bool | None:
    intents = detect_intents(text)
    if "affirm" in intents:
        return True
    if "deny" in intents:
        return False
    return None


def parse_value(field: dict[str, Any], text: str, *, asked: bool, today: date) -> Any:
    """Parse one field value from an utterance. Returns None when the utterance doesn't contain it."""
    ftype = field.get("type", "text")
    if ftype == "email":
        return parse_email(text)
    if ftype == "phone":
        return parse_phone(text)
    if ftype == "money":
        if not asked and not re.search(r"\d|lakh|crore|thousand|million", text or "", re.I):
            return None
        return parse_money(text)
    if ftype == "number":
        return parse_number(text) if asked else None
    if ftype == "date":
        d = parse_date(text, today)
        return d.isoformat() if d else None
    if ftype == "datetime":
        d = parse_date(text, today)
        tm = parse_time(text)
        if d is None and tm is None:
            return None
        d = d or (today + timedelta(days=1))
        hour, minute = tm or (10, 0)
        return datetime(d.year, d.month, d.day, hour, minute).isoformat()
    if ftype == "name":
        return parse_name(text, asked=asked)
    if ftype == "choice":
        return parse_choice(text, field.get("options") or [])
    if ftype == "boolean":
        return parse_bool(text) if asked else None
    if ftype == "text":
        cleaned = (text or "").strip()
        return cleaned[:300] if asked and len(cleaned) >= 2 else None
    return None


def validate_value(field: dict[str, Any], value: Any, *, today: date) -> Any:
    """Type-check a value (e.g. produced by an LLM). Returns the normalised value or None if invalid."""
    if value in (None, "", []):
        return None
    ftype = field.get("type", "text")
    try:
        if ftype == "email":
            return parse_email(str(value))
        if ftype == "phone":
            return parse_phone(str(value))
        if ftype in ("money", "number"):
            num = float(value) if isinstance(value, int | float) else (parse_money(str(value)) if ftype == "money"
                                                                       else parse_number(str(value)))
            if num is None or num < 0:
                return None
            lo, hi = field.get("min"), field.get("max")
            if (lo is not None and num < lo) or (hi is not None and num > hi):
                return None
            return num
        if ftype == "date":
            d = date.fromisoformat(str(value)[:10]) if re.match(r"\d{4}-\d{2}-\d{2}", str(value)) else parse_date(
                str(value), today)
            if d is None or d < today - timedelta(days=36500):
                return None
            return d.isoformat()
        if ftype == "datetime":
            if re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", str(value)):
                return datetime.fromisoformat(str(value)[:16]).isoformat()
            return parse_value(field, str(value), asked=True, today=today)
        if ftype == "choice":
            return parse_choice(str(value), field.get("options") or [])
        if ftype == "boolean":
            if isinstance(value, bool):
                return value
            return parse_bool(str(value))
        if ftype == "name":
            s = re.sub(r"[^A-Za-z' .-]", "", str(value)).strip()
            return s[:120] if len(s) >= 2 else None
        return str(value).strip()[:300] or None
    except (TypeError, ValueError):
        return None


def format_value(field: dict[str, Any], value: Any) -> str:
    ftype = field.get("type")
    if value is None:
        return "—"
    if ftype == "money":
        v = float(value)
        if v >= 1e7:
            return f"₹{v / 1e7:.2f} crore"
        if v >= 1e5:
            return f"₹{v / 1e5:.1f} lakh"
        return f"₹{v:,.0f}"
    if ftype == "number":
        return f"{float(value):g}"
    if ftype == "date":
        d = date.fromisoformat(value)
        if abs((d - date.today()).days) > 300:  # dates of birth etc.: say the year, skip the weekday
            return f"{d.day} {d.strftime('%B %Y')}"
        return f"{d.strftime('%A')}, {d.day} {d.strftime('%B')}"
    if ftype == "datetime":
        return datetime.fromisoformat(value).strftime("%A %d %B at %I:%M %p").replace(" 0", " ")
    if ftype == "boolean":
        return "yes" if value else "no"
    return str(value).replace("_", " ")


# ------------------------------------------------------------------ sentiment (lexicon, used by heuristic analysis)
_POS = {"great", "good", "thanks", "thank", "perfect", "awesome", "helpful", "excellent", "happy", "love", "nice",
        "wonderful", "sure", "yes", "interested", "appreciate", "glad", "fantastic"}
_NEG = {"bad", "terrible", "angry", "annoyed", "frustrated", "worst", "hate", "useless", "stop", "not", "never",
        "scam", "spam", "waste", "upset", "disappointed", "complaint", "rude", "horrible", "busy", "no"}


def sentiment_score(texts: list[str]) -> float:
    pos = neg = 0
    for text in texts:
        for tok in re.findall(r"[a-z']+", text.lower()):
            pos += tok in _POS
            neg += tok in _NEG
    total = pos + neg
    return 0.0 if total == 0 else round((pos - neg) / total, 3)
