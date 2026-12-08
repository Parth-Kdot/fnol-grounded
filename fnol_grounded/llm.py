"""Optional extractor backed by Anthropic or OpenAI. Its proposals get no special trust:
they go through the same verifier as the rule extractor."""

import json
import os
import urllib.error
import urllib.request

from .claim import Proposal

SYSTEM = """You read first notice of loss transcripts for an insurance carrier and propose claim fields.
Return only JSON: {"proposals": [{"field": "...", "value": "...", "quote": "..."}]}

Rules:
- quote is copied character for character from a Caller or Customer line. Do not fix typos,
  punctuation or casing. Make it the shortest span that supports the value.
- Only propose what the caller actually said. Never infer or fill in a likely value.
- If the caller gives two different values for the same field, propose both.
- For loss_date and loss_time, quote the caller's own words ("yesterday around 6"). The date and time
  are computed from the quote by code, so the value you give is ignored.

Fields:
- policyholder_name, policy_number, callback_number (the caller's own number)
- loss_date, loss_time, loss_location
- loss_type: one of auto_collision, theft, water_damage, fire, wind_hail, vandalism, other
- description: a short span where the caller describes what happened; value is that same span
- injuries: yes or no
- involved_property: a vehicle (year make model) or damaged or stolen item; one proposal per item
- other_party_name, other_party_insurer, police_report_number"""

ANTHROPIC_MODEL = "claude-sonnet-4-5"
OPENAI_MODEL = "gpt-4.1-mini"


def _post(url, headers, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"content-type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"API error {e.code}: {e.read().decode(errors='replace')[:300]}") from e


def _complete(transcript):
    model = os.environ.get("FNOL_MODEL")
    if key := os.environ.get("ANTHROPIC_API_KEY"):
        r = _post("https://api.anthropic.com/v1/messages",
                  {"x-api-key": key, "anthropic-version": "2023-06-01"},
                  {"model": model or ANTHROPIC_MODEL, "max_tokens": 4000, "system": SYSTEM,
                   "messages": [{"role": "user", "content": transcript}]})
        return r["content"][0]["text"]
    if key := os.environ.get("OPENAI_API_KEY"):
        r = _post("https://api.openai.com/v1/chat/completions",
                  {"authorization": f"Bearer {key}"},
                  {"model": model or OPENAI_MODEL, "response_format": {"type": "json_object"},
                   "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": transcript}]})
        return r["choices"][0]["message"]["content"]
    raise RuntimeError("Set ANTHROPIC_API_KEY or OPENAI_API_KEY to use the llm extractor.")


def extract(text):
    raw = _complete(text)
    try:
        data = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
    except ValueError as e:
        raise RuntimeError(f"Model did not return JSON: {raw[:200]}") from e
    # Model output is untrusted: coerce shapes here, let the verifier judge content.
    return [Proposal(str(p.get("field", "")), p.get("value"), str(p.get("quote") or ""))
            for p in data.get("proposals") or [] if isinstance(p, dict)]
