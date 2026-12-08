import json
from pathlib import Path

from fnol_grounded import cli, llm, rules
from fnol_grounded.claim import Proposal, build_claim

EXAMPLES = Path(__file__).parent.parent / "examples"


def run(name, proposals=None):
    text = (EXAMPLES / name).read_text()
    return text, build_claim(text, rules.extract(text) if proposals is None else proposals)


def test_fabricated_quote_and_unsupported_value_are_dropped():
    _, out = run("03_theft_missing_policy.txt", [
        Proposal("policy_number", "PA-1234-5678", "my policy number is PA-1234-5678"),  # never said
        Proposal("policyholder_name", "Marcus Tillman", "Marcus Tillery"),  # real quote, wrong value
        Proposal("injuries", "no", "Was anyone hurt?"),  # agent line, not the caller
    ])
    assert out["claim"]["policy_number"] is None
    assert out["claim"]["policyholder_name"] is None
    assert out["claim"]["injuries"] is None
    assert [d["reason"] for d in out["dropped"]] == [
        "quote not found in transcript",
        "value is not supported by the quote",
        "quote is not from a caller turn",
    ]
    reasons = {q["field"]: q["reason"] for q in out["follow_up_questions"]}
    assert reasons["policy_number"] == "unverified"


def test_llm_proposals_go_through_the_same_verifier(monkeypatch):
    reply = {"proposals": [
        {"field": "policy_number", "value": "HO-9999-0000", "quote": "policy HO-9999-0000"},
        {"field": "policy_number", "value": "HO-2208-5513", "quote": "policy HO-2208-5513"},
    ]}
    monkeypatch.setattr(llm, "_complete", lambda text: "Here you go:\n" + json.dumps(reply))
    text = (EXAMPLES / "02_water_damage_relative_date.txt").read_text()
    out = build_claim(text, llm.extract(text))
    assert out["claim"]["policy_number"]["value"] == "HO-2208-5513"
    assert out["dropped"][0]["value"] == "HO-9999-0000"


def test_relative_date_resolved_against_call_start_and_quote_kept():
    _, out = run("02_water_damage_relative_date.txt")
    assert out["call_started"] == "2026-11-09T10:05"
    assert out["claim"]["loss_date"]["value"] == "2026-11-08"
    assert out["claim"]["loss_date"]["quote"] == "yesterday"
    # "around 6" has no am or pm, so the time is asked about rather than guessed
    assert out["claim"]["loss_time"] is None
    assert {"field": "loss_time", "reason": "ambiguous",
            "question": 'You said "around 6". Was that morning or evening?'} in out["follow_up_questions"]


def test_contradiction_is_flagged_not_resolved():
    _, out = run("04_messy_contradiction.txt")
    conflicts = {c["field"]: [e["value"] for e in c["candidates"]] for c in out["conflicts"]}
    assert conflicts["loss_date"] == ["2026-11-03", "2026-11-02"]  # "Tuesday" vs "the 2nd"
    assert out["claim"]["loss_date"] is None
    assert out["follow_up_questions"][0]["reason"] == "conflict"


def test_missing_required_fields_become_ordered_questions():
    _, out = run("03_theft_missing_policy.txt")
    fields = [q["field"] for q in out["follow_up_questions"]]
    assert fields == ["policy_number", "loss_time", "police_report_number"]  # report is required for theft
    assert all(q["reason"] == "missing" for q in out["follow_up_questions"])


def test_every_example_runs_without_a_key_and_every_span_matches(monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    for path in sorted(EXAMPLES.glob("*.txt")):
        cli.main([str(path)])
        out = json.loads(capsys.readouterr().out)
        text = path.read_text()
        entries = [e for v in out["claim"].values() if v for e in (v if isinstance(v, list) else [v])]
        entries += [e for c in out["conflicts"] for e in c["candidates"]]
        assert entries
        for e in entries:
            assert text[e["span"][0]:e["span"][1]] == e["quote"]
        assert out == json.loads((EXAMPLES / "output" / f"{path.stem}.json").read_text())
