import argparse
import json
import re
import sys

from . import llm, rules
from .claim import build_claim

EXTRACTORS = {"rules": rules.extract, "llm": llm.extract}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fnol-grounded", description="Extract a grounded FNOL claim from a transcript.")
    ap.add_argument("transcript", help="path to a transcript file")
    ap.add_argument("--extractor", choices=EXTRACTORS, default="rules")
    args = ap.parse_args(argv)
    with open(args.transcript, encoding="utf-8") as f:
        text = f.read()
    try:
        proposals = EXTRACTORS[args.extractor](text)
    except RuntimeError as e:
        sys.exit(f"fnol-grounded: {e}")
    result = {"extractor": args.extractor, **build_claim(text, proposals)}
    print(re.sub(r"\[\s+(\d+),\s+(\d+)\s+\]", r"[\1, \2]", json.dumps(result, indent=2)))  # spans on one line


if __name__ == "__main__":
    main()
