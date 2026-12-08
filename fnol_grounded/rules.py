"""Offline extractor: regex and keyword rules over caller turns.

Good enough for the sample transcripts, not for production calls. Every proposal carries
the exact character offset of its quote, so the verifier can check it precisely.
"""

import re

from .claim import NUMBER_WORDS, Proposal, parse

I = re.IGNORECASE
NAME = r"[A-Z][A-Za-z'-]+(?: [A-Z][A-Za-z'-]+)+"
CAPS = r"[A-Z][\w&]*(?: [A-Z][\w&]*)*"
STREET = (r"(?:[A-Z][a-z]+|\d+(?:st|nd|rd|th))(?: [A-Z][a-z]+)* "
          r"(?:Street|St|Avenue|Ave|Road|Rd|Drive|Dr|Boulevard|Blvd|Lane|Ln|Way|Parkway|Pkwy|Pike|Court|Ct)\b")
PHONE = r"\(?\b\d{3}\)?[-. ]\d{3}[-. ]\d{4}\b"
NUM = r"(?:\d{1,2}(?!\d|st|nd|rd|th)|" + "|".join(NUMBER_WORDS) + r"\b)"
MER = r"[ap]\.?m\b\.?"
DAYPART = r"(?:morning|afternoon|evening|night)"
NOT_A_TIME = r"(?! ?(?:feet|foot|inch|inches|minutes|hours|days|weeks|people|cars|point|of|percent)\b)"
WEEKDAY = r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"

DATE_RE = re.compile(
    r"\b(?:day before yesterday|yesterday|today|tonight|last night|this (?:morning|afternoon|evening)"
    rf"|(?:\d+|two|three|four|five|six) days ago|(?:last |this past )?{WEEKDAY}"
    rf"|{MONTH} \d{{1,2}}(?:st|nd|rd|th)?(?:,? \d{{4}})?|\d{{1,2}}/\d{{1,2}}(?:/\d{{2,4}})?"
    r"|the \d{1,2}(?:st|nd|rd|th))\b", I)
TIME_RE = re.compile(
    rf"(?:\b(?:this|last|yesterday|that) {DAYPART},? )?"
    rf"(?:\b(?:around|about|at|by) (?:\d{{1,2}}:\d{{2}}|{NUM})(?: ?{MER}| o'clock)?{NOT_A_TIME}"
    rf"|(?<![:\d])\b\d{{1,2}}:\d{{2}}(?: ?{MER})?|(?<![:\d])\b{NUM} ?{MER}|\b{NUM} o'clock|\bnoon\b|\bmidnight\b)"
    rf"(?: (?:in the|this|that|last) {DAYPART}| tonight| last night)?", I)

LOSS_KEYWORDS = {
    "auto_collision": r"rear-ended|t-boned|hit my car|(?:got|been) hit|collision|accident|crash(?:ed)?|ran a red",
    "theft": r"stol(?:e|en)|broke into|break-in|theft|burglar",
    "water_damage": r"flood(?:ed|ing)?|(?:pipe|heater) burst|burst pipe|leak(?:ing|ed)?|water damage",
    "fire": r"\bfire\b|smoke damage",
    "wind_hail": r"\bhail\b|tree fell|wind damage",
    "vandalism": r"vandali[sz]|keyed my|graffiti",
}
LOSS_RE = re.compile("|".join(f"(?P<{k}>{v})" for k, v in LOSS_KEYWORDS.items()), I)

# (field, pattern); group 1 is the value, the whole match is the quote
PATTERNS = [
    ("policyholder_name", re.compile(rf"\b(?:my name is|my name's|this is|I'm|under the name) ({NAME})")),
    ("other_party_name", re.compile(rf"\b(?:[Hh]is|[Hh]er|[Tt]heir) name(?: was| is|'s) ({NAME})")),
    ("other_party_name", re.compile(rf"\bother (?:driver|party)(?:'s name)? (?:was|is) ({NAME})")),
    ("other_party_insurer", re.compile(
        rf"\b(?:insured (?:with|by|through)|(?:he|she|they|guy|driver)(?:'s| is| are| was)(?: insured)? with) ({CAPS})")),
    ("police_report_number", re.compile(
        r"\b(?:report|case)(?: number| #| no\.?)?(?: is| was|:|,)? ([A-Z]*-?\d[\dA-Z-]{3,})", I)),
    ("loss_location", re.compile(rf"\b(\d{{1,5}} {STREET}(?:,? (?:in )?[A-Z][a-z]+)?)")),
    ("loss_location", re.compile(rf"\b({STREET} (?:and|&) {STREET})")),
    ("loss_location", re.compile(rf"\b(?:on|at) ({STREET})")),
    ("involved_property", re.compile(r"\b((?:19|20)\d{2} [A-Z][a-z]+(?: [A-Z0-9][\w-]*)?)")),
    ("involved_property", re.compile(
        r"\b(basement|drywall|carpet|water heater|laptop|gym bag|wallet|purse|bike|tools)\b", I)),
]
NO_INJURY = re.compile(
    r"\b(?:no(?:body| ?one)(?:'s| was| got| is)? (?:hurt|injured)|no injuries|not hurt"
    r"|(?:I'm|I am|we're|everyone's|everybody's) (?:fine|okay|ok))\b", I)
YES_INJURY = re.compile(
    r"\b(?:whiplash|urgent care|ambulance|hospital|emergency room|(?:is|was|got) (?:hurt|injured)"
    r"|killing me|bleeding|sore)\b", I)
POLICY_TOKEN = re.compile(r"\b[A-Z]{1,4}[- ]?\d{3,}(?:[- ]\d{2,})*\b|\b\d{6,}\b")

# What the agent just asked, so a bare answer ("Marcus Tillery.", "No.") can be attributed.
ASKED = {
    "name": re.compile(r"^(?!.*\b(?:other|his|her|their|driver)\b).*\bname\b", I),
    "policy": re.compile(r"\bpolicy\b", I),
    "callback": re.compile(r"\b(?:reach you|call ?back|call you|phone|best number|contact)\b", I),
    "injuries": re.compile(r"\b(?:hurt|injur)", I),
}
OWN_PHONE = re.compile(r"\b(?:reach me|call me|my (?:cell|number|phone|work line))\b", I)


def extract(text):
    _, turns = parse(text)
    out = []

    def add(field, value, m, turn):
        out.append(Proposal(field, value, m.group(0), turn.start + m.start()))

    asked = set()
    for turn in turns:
        if turn.role != "caller":
            asked = {k for k, r in ASKED.items() if r.search(turn.text)}
            continue
        t = turn.text
        for field, rx in PATTERNS:
            for m in rx.finditer(t):
                add(field, m.group(1), m, turn)
        no_spans = [m.span() for m in NO_INJURY.finditer(t)]
        for m in NO_INJURY.finditer(t):
            add("injuries", "no", m, turn)
        for m in YES_INJURY.finditer(t):
            if not any(s <= m.start() < e for s, e in no_spans):  # "nobody was hurt" is not "was hurt"
                add("injuries", "yes", m, turn)
        for m in DATE_RE.finditer(t):
            add("loss_date", None, m, turn)
        for m in TIME_RE.finditer(t):
            add("loss_time", None, m, turn)
        if "name" in asked and (m := re.search(NAME, t)):
            add("policyholder_name", m.group(0), m, turn)
        if "policy" in asked or re.search(r"\bpolicy\b", t, I):
            for m in POLICY_TOKEN.finditer(t):
                if not re.fullmatch(PHONE, m.group(0)):
                    add("policy_number", m.group(0), m, turn)
        if "callback" in asked or OWN_PHONE.search(t):
            for m in re.finditer(PHONE, t):
                add("callback_number", m.group(0), m, turn)
        if "injuries" in asked and (m := re.match(r"(no|nope|nah|yes|yeah|yep)\b[^.!?]*", t, I)):
            add("injuries", "no" if m.group(1).lower().startswith("n") else "yes", m, turn)

    # The narrative is the longest caller turn that mentions a kind of loss.
    story = max((t for t in turns if t.role == "caller" and LOSS_RE.search(t.text)),
                key=lambda t: len(t.text), default=None)
    if story:
        m = LOSS_RE.search(story.text)
        add("loss_type", m.lastgroup, m, story)
        out.append(Proposal("description", story.text, story.text, story.start))
    return out
