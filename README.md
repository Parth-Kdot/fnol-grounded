# fnol-grounded

Pulls a structured first notice of loss (FNOL) claim out of a call or chat transcript, and refuses to keep any field it can't point back to in the transcript.

This is an independent demo by Parth Kaushik. It is not affiliated with or endorsed by Strada. I built it after reading about Strada's agents, which take FNOL calls for carriers, TPAs and MGAs, because one part of that job seemed worth working through in code.

## Why grounding matters

Everything downstream of intake trusts the intake: the adjuster, coverage, subrogation, fraud review. If a claim says the loss happened on November 2nd, someone will eventually need to know who said that, and where in the call. A field that came out of a model with nothing to trace it to is a liability. You can't audit it, you can't defend it, and if it's wrong nobody finds out until it costs money.

So the model can propose, but code decides:

1. Every filled field carries the exact quote and character span it came from. Code checks that the quote is a literal substring of a caller turn, then checks the value against the quote. For names, numbers and places, every word of the value has to appear in the quote. Loss type and injuries have to be one of the allowed values. Dates and times are recomputed from the quote. Anything that fails is dropped, and the reason is recorded.
2. Required fields that are missing or were dropped become follow-up questions for the agent to ask next, in plain customer-facing wording, ordered by importance: safety and a callback number first.
3. If the caller gives two different values for a field, both are kept as a conflict and the agent is told to confirm. Nothing gets silently picked, including self-corrections.
4. Dates and times are computed in code from the quote and the call start time, never taken from the extractor. "yesterday" on a call that started 2026-11-09 10:05 becomes 2026-11-08, with the quote kept. "around 6" with no morning or evening isn't guessed. It becomes a question.

## Run it

Python 3.10 or newer. No dependencies and no API key needed.

```
python -m fnol_grounded examples/04_messy_contradiction.txt
```

Or install the command:

```
pip install .
fnol-grounded examples/02_water_damage_relative_date.txt
```

A transcript is plain text: an optional `Call started: YYYY-MM-DD HH:MM` (or `Chat started:`) line, then one turn per line with a speaker label. `Caller:`, `Customer:`, `Insured:` and `Claimant:` lines count as the customer. Anything else (`Agent:`, `Rep:`) doesn't, so an agent's question or read-back can never be cited as something the customer said.

### Extractors

An extractor is a function that takes the transcript text and returns proposals (field, value, quote). There are two, and both go through the same verifier.

- `rules` (default) uses regex and keyword rules and works offline. It was written against the five sample transcripts, not real calls.
- `llm` asks Claude or GPT for proposals as JSON. Set `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` (Anthropic wins if both are set), and optionally `FNOL_MODEL`. Its proposals get no extra trust.

```
ANTHROPIC_API_KEY=... fnol-grounded --extractor llm examples/05_upset_out_of_order.txt
```

## Examples

`examples/` has five fictional transcripts. The names are made up and the phone numbers are in the 555-01xx range reserved for fiction.

| File | What it tests |
| --- | --- |
| `01_auto_collision.txt` | A clean rear-end collision, every field present |
| `02_water_damage_relative_date.txt` | Web chat, "yesterday around 6", lowercase typing |
| `03_theft_missing_policy.txt` | Car break-in, caller doesn't have the policy number or the police case number yet |
| `04_messy_contradiction.txt` | Fillers, an inaudible gap, two different dates, a corrected callback number |
| `05_upset_out_of_order.txt` | Caller is angry about the hold time and gives details before they're asked for |

Full output for each is in `examples/output/`.

### A messy call with contradictions (04)

The caller opens with "Tuesday" and later says "the 2nd". On a call made Thursday, November 5, those are different days. He also gives one callback number and then corrects himself. Both are flagged rather than resolved. Output trimmed to the parts that matter here:

```json
{
  "extractor": "rules",
  "call_started": "2026-11-05T16:20",
  "claim": {
    "loss_date": null,
    "callback_number": null,
    "policy_number": {
      "value": "PA 5590 3318",
      "quote": "PA 5590 3318",
      "span": [475, 487]
    },
    "other_party_insurer": {
      "value": "Northdemo Insurance",
      "quote": "he's with Northdemo Insurance",
      "span": [824, 853]
    }
  },
  "conflicts": [
    {
      "field": "loss_date",
      "candidates": [
        { "value": "2026-11-03", "quote": "Tuesday", "span": [172, 179] },
        { "value": "2026-11-02", "quote": "the 2nd", "span": [705, 712] }
      ]
    },
    {
      "field": "callback_number",
      "candidates": [
        { "value": "317-555-0168", "quote": "317-555-0168", "span": [1107, 1119] },
        { "value": "317-555-0175", "quote": "317-555-0175", "span": [1152, 1164] }
      ]
    }
  ],
  "follow_up_questions": [
    {
      "field": "callback_number",
      "reason": "conflict",
      "question": "I want to make sure I have this right. You said \"317-555-0168\" and also \"317-555-0175\". Which is correct?"
    },
    {
      "field": "loss_date",
      "reason": "conflict",
      "question": "I want to make sure I have this right. You said \"Tuesday\" and also \"the 2nd\". Which is correct?"
    },
    {
      "field": "loss_time",
      "reason": "missing",
      "question": "About what time did it happen?"
    }
  ],
  "dropped": []
}
```

He said "PA 5590 3318" and then "PA-5590-3318". Those have the same characters once punctuation is stripped, so they count as one value, not a conflict.

### Theft with a missing policy number (03)

"last night" on a call that started 2026-11-12 13:30 resolves to the 11th. The policy number and police case number were never given. A police report is required for theft, so it becomes a question too. Trimmed:

```json
{
  "claim": {
    "policy_number": null,
    "loss_date": { "value": "2026-11-11", "quote": "last night", "span": [135, 145] },
    "involved_property": [
      { "value": "laptop", "quote": "laptop", "span": [159, 165] },
      { "value": "gym bag", "quote": "gym bag", "span": [172, 179] },
      { "value": "2021 Toyota RAV4", "quote": "2021 Toyota RAV4", "span": [492, 508] }
    ],
    "police_report_number": null
  },
  "follow_up_questions": [
    {
      "field": "policy_number",
      "reason": "missing",
      "question": "Do you have your policy number handy? It's on your ID card or declarations page."
    },
    {
      "field": "loss_time",
      "reason": "missing",
      "question": "About what time did it happen?"
    },
    {
      "field": "police_report_number",
      "reason": "missing",
      "question": "Was a police report filed? If so, do you have the report number?"
    }
  ]
}
```

### What gets dropped

This is the case the verifier exists for. Here are three proposals against the same theft transcript: one with a quote that was never said, one where the quote is real but the value has a different surname, and one that is fine:

```python
from fnol_grounded.claim import Proposal, build_claim

text = open("examples/03_theft_missing_policy.txt").read()
out = build_claim(text, [
    Proposal("policy_number", "PA-1234-5678", "my policy number is PA-1234-5678"),
    Proposal("policyholder_name", "Marcus Tillman", "Marcus Tillery"),
    Proposal("loss_date", "2026-11-11", "last night"),
])
```

```json
"dropped": [
  {
    "field": "policy_number",
    "value": "PA-1234-5678",
    "quote": "my policy number is PA-1234-5678",
    "reason": "quote not found in transcript"
  },
  {
    "field": "policyholder_name",
    "value": "Marcus Tillman",
    "quote": "Marcus Tillery",
    "reason": "value is not supported by the quote"
  }
]
```

The date survives, and both dropped fields come back as follow-up questions with reason `unverified`.

## Limits

- The rule extractor is a demo. Its patterns were written against these five transcripts, and on real calls it will miss things. The verifier guarantees that what it keeps was actually said by the caller. It doesn't guarantee the quote was filed under the right field.
- Every date the caller says counts as a candidate loss date. "It happened yesterday, I noticed it this morning" comes out as a conflict. That failure is safe because the agent just asks, but it's noisy.
- The value check is lexical: every word of the value has to appear in the quote. That catches invented values and swapped digits. It doesn't catch a real quote attached to the wrong field, like the other driver's name proposed as the policyholder.
- Quotes must match exactly. If a model normalizes whitespace or curly quotes, its proposal is dropped. That's deliberate, but it costs recall with the LLM extractor.
- Only the caller's words count. If the agent reads a policy number back and the caller just says "yes", the read-back isn't used.
- One value per field, except `involved_property`. A pileup with several other drivers doesn't fit.
- A bare weekday resolves to its most recent past occurrence, so a weekday that matches the call day means a week earlier. Numeric dates are read as month/day. Times after midnight aren't handled: "around 1 last night" gets yesterday's date, even though 1 am was technically today.
- No speech-to-text, no PII redaction, no storage. The LLM extractor sends the transcript to the provider you configure.
- The LLM extractor was tested with a mocked model response, not against the live APIs.

## Development

```
pip install -r requirements-dev.txt
pytest
ruff check .
```

## License

MIT, see `LICENSE`.
