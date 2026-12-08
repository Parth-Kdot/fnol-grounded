"""Turn extractor proposals into a claim where every field is traceable to the transcript.

Extractors propose. This module decides: a proposal survives only if its quote is an
exact substring of a caller turn and its value is supported by that quote.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

# Each field and its follow-up question, in the order an agent should ask them.
# Safety and a way to call back come first, then identity, then the loss itself.
FIELDS = {
    "injuries": "Was anyone hurt, even a little?",
    "callback_number": "What's the best number to reach you if we get disconnected?",
    "policyholder_name": "Can I get the full name on the policy?",
    "policy_number": "Do you have your policy number handy? It's on your ID card or declarations page.",
    "loss_type": "Can you tell me in a sentence what happened?",
    "loss_date": "What day did this happen?",
    "loss_location": "Where did it happen? An address or the nearest intersection is fine.",
    "description": "Can you walk me through what happened?",
    "loss_time": "About what time did it happen?",
    "involved_property": "What was damaged or taken? For a vehicle, the year, make and model helps.",
    "other_party_name": "Did you get the other driver's name?",
    "other_party_insurer": "Do you know which insurance company the other driver has?",
    "police_report_number": "Was a police report filed? If so, do you have the report number?",
}
REQUIRED = {
    "injuries", "callback_number", "policyholder_name", "policy_number", "loss_type",
    "loss_date", "loss_location", "description", "loss_time", "involved_property",
}
REQUIRED_BY_LOSS_TYPE = {
    "auto_collision": {"other_party_name", "other_party_insurer"},
    "theft": {"police_report_number"},
}
LOSS_TYPES = {"auto_collision", "theft", "water_damage", "fire", "wind_hail", "vandalism", "other"}
ENUMS = {"loss_type": LOSS_TYPES, "injuries": {"yes", "no"}}
MULTI = {"involved_property"}

CALLER_ROLES = {"caller", "customer", "insured", "claimant"}
TURN_RE = re.compile(r"^([A-Za-z]+):[ \t]*(.*)$", re.MULTILINE)
START_RE = re.compile(r"^(?:Call|Chat) started:\s*(.+)$", re.MULTILINE)


@dataclass
class Proposal:
    field: str
    value: object
    quote: str
    start: int | None = None  # character offset, if the extractor knows it


@dataclass
class Turn:
    role: str  # "caller" or the raw speaker label, lowercased
    start: int
    end: int
    text: str


def parse(text):
    """Return (call_started, turns). Turn offsets index into the full transcript text."""
    m = START_RE.search(text)
    started = datetime.fromisoformat(m.group(1).strip()) if m else None
    turns = []
    for t in TURN_RE.finditer(text):
        label = t.group(1).lower()
        turns.append(Turn("caller" if label in CALLER_ROLES else label, t.start(2), t.end(2), t.group(2)))
    return started, turns


# --- dates and times, always computed here from the quote, never taken from the extractor

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
NUMBER_WORDS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]


def _num(s):
    return int(s) if s.isdigit() else NUMBER_WORDS.index(s) + 1


def resolve_date(quote, started):
    """Resolve a spoken date against the call start. Returns a date or None."""
    q, today = quote.lower(), started.date()
    if "day before yesterday" in q:
        return today - timedelta(2)
    if "yesterday" in q or "last night" in q:
        return today - timedelta(1)
    if re.search(r"\b(today|tonight|this (morning|afternoon|evening))\b", q):
        return today
    if m := re.search(r"\b(\d+|" + "|".join(NUMBER_WORDS) + r") days ago\b", q):
        return today - timedelta(_num(m.group(1)))
    if m := re.search(r"\b(" + "|".join(WEEKDAYS) + r")\b", q):
        back = (today.weekday() - WEEKDAYS.index(m.group(1))) % 7
        return today - timedelta(back or 7)  # same weekday as the call means last week
    if m := re.search(r"\b(" + "|".join(MONTHS) + r")[a-z]*\.? (\d{1,2})(?:st|nd|rd|th)?(?:,? (\d{4}))?", q):
        d = _safe_date(int(m.group(3) or today.year), MONTHS.index(m.group(1)) + 1, int(m.group(2)))
        return d if m.group(3) or not d or d <= today else _safe_date(d.year - 1, d.month, d.day)
    if m := re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", q):
        year = int(m.group(3)) if m.group(3) else today.year
        return _safe_date(year + 2000 if year < 100 else year, int(m.group(1)), int(m.group(2)))
    if m := re.search(r"\bthe (\d{1,2})(?:st|nd|rd|th)\b", q):
        d = _safe_date(today.year, today.month, int(m.group(1)))
        if d and d > today:  # "the 28th" said on the 3rd means last month
            prev = today.replace(day=1) - timedelta(1)
            d = _safe_date(prev.year, prev.month, int(m.group(1)))
        return d
    return None


def _safe_date(y, m, d):
    try:
        return date(y, m, d)
    except ValueError:
        return None


def resolve_time(quote):
    """Return (value, candidates). value is "HH:MM" when certain; candidates when am/pm is unclear."""
    q = quote.lower()
    if "noon" in q:
        return "12:00", None
    if "midnight" in q:
        return "00:00", None
    m = re.search(r"\b(\d{1,2}|" + "|".join(NUMBER_WORDS) + r")(?::(\d{2}))?(?: ?([ap])\.?m\b)?", q)
    if not m:
        return None, None
    hour, minute, mer = _num(m.group(1)), int(m.group(2) or 0), m.group(3)
    if hour > 23 or minute > 59 or (mer and not 1 <= hour <= 12):
        return None, None
    pm = None
    if mer:
        pm = mer == "p"
    elif hour == 0 or hour > 12:
        return f"{hour:02d}:{minute:02d}", None
    elif "morning" in q:
        pm = False
    elif "afternoon" in q or "evening" in q:
        pm = True
    elif "night" in q:
        pm = hour >= 6
    am_hour = hour % 12
    if pm is None:
        return None, [f"{am_hour:02d}:{minute:02d}", f"{am_hour + 12:02d}:{minute:02d}"]
    return f"{am_hour + 12 * pm:02d}:{minute:02d}", None


# --- verification


def _tokens(s):
    return re.findall(r"[a-z0-9]+", str(s).lower())


def locate(text, turns, quote, start=None):
    """Find the quote inside a caller turn. Returns (start, end) or a reason string."""
    if not quote:
        return "empty quote"
    hits = [start] if isinstance(start, int) and text[start:start + len(quote)] == quote else []
    i = text.find(quote)
    while i != -1:
        hits.append(i)
        i = text.find(quote, i + 1)
    if not hits:
        return "quote not found in transcript"
    for s in hits:
        if any(t.role == "caller" and t.start <= s and s + len(quote) <= t.end for t in turns):
            return s, s + len(quote)
    return "quote is not from a caller turn"


def verify(text, turns, started, p):
    """Return (entry, None) for a grounded value, or (None, reason). Ambiguous times return
    an entry with "candidates" instead of "value"."""
    if p.field not in FIELDS:
        return None, "unknown field"
    span = locate(text, turns, p.quote, p.start)
    if isinstance(span, str):
        return None, span
    entry = {"quote": p.quote, "span": list(span)}
    if p.field == "loss_date":
        if not started:
            return None, "no call start time to resolve the date against"
        d = resolve_date(p.quote, started)
        if not d:
            return None, "no date in quote"
        if d > started.date():
            return None, "date is after the call"
        return {"value": d.isoformat(), **entry}, None
    if p.field == "loss_time":
        value, candidates = resolve_time(p.quote)
        if value:
            return {"value": value, **entry}, None
        if candidates:
            return {"candidates": candidates, **entry}, None
        return None, "no time in quote"
    if p.field in ENUMS:
        value = str(p.value).lower()
        return ({"value": value, **entry}, None) if value in ENUMS[p.field] else (None, "value not allowed")
    value_tokens = _tokens(p.value)
    if not value_tokens:
        return None, "empty value"
    if not set(value_tokens) <= set(_tokens(p.quote)):
        return None, "value is not supported by the quote"
    return {"value": str(p.value).strip(), **entry}, None


def _merge(entries, exact):
    """Collapse repeats. For free text, a value contained in a longer one is a refinement,
    not a conflict ("Keystone Avenue" then "Keystone Avenue and 86th Street")."""
    kept = []
    for e in sorted(entries, key=lambda e: -len(_tokens(e["value"]))):
        if exact:
            repeat = any(k["value"] == e["value"] for k in kept)
        else:
            toks = set(_tokens(e["value"]))
            repeat = any(toks <= set(_tokens(k["value"])) for k in kept)
        if not repeat:
            kept.append(e)
    return sorted(kept, key=lambda e: e["span"][0])


def build_claim(text, proposals):
    started, turns = parse(text)
    accepted, ambiguous, dropped = {}, {}, []
    for p in proposals:
        entry, reason = verify(text, turns, started, p)
        if reason:
            dropped.append({"field": p.field, "value": p.value, "quote": p.quote, "reason": reason})
        elif "candidates" in entry:
            ambiguous.setdefault(p.field, entry)
        else:
            accepted.setdefault(p.field, []).append(entry)

    claim, conflicts = dict.fromkeys(FIELDS), []
    for field, entries in accepted.items():
        kept = _merge(entries, exact=field in ENUMS or field in ("loss_date", "loss_time"))
        if field in MULTI:
            claim[field] = kept
        elif len(kept) == 1:
            claim[field] = kept[0]
        else:
            conflicts.append({"field": field, "candidates": kept})

    order = list(FIELDS)
    loss_type = (claim["loss_type"] or {}).get("value")
    required = REQUIRED | REQUIRED_BY_LOSS_TYPE.get(loss_type, set())
    questions = []
    for c in conflicts:
        said = " and also ".join(f'"{e["quote"]}"' for e in c["candidates"])
        questions.append({"field": c["field"], "reason": "conflict",
                          "question": f"I want to make sure I have this right. You said {said}. Which is correct?"})
    conflicted = {c["field"] for c in conflicts}
    for field in order:
        if claim[field] or field in conflicted:
            continue
        if field in ambiguous:
            questions.append({"field": field, "reason": "ambiguous",
                              "question": f'You said "{ambiguous[field]["quote"]}". Was that morning or evening?'})
        elif field in required:
            reason = "unverified" if any(d["field"] == field for d in dropped) else "missing"
            questions.append({"field": field, "reason": reason, "question": FIELDS[field]})
    questions.sort(key=lambda q: (q["reason"] != "conflict", order.index(q["field"])))

    return {
        "call_started": started.isoformat(timespec="minutes") if started else None,
        "claim": claim,
        "conflicts": conflicts,
        "follow_up_questions": questions,
        "dropped": dropped,
    }
