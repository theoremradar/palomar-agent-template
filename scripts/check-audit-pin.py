#!/usr/bin/env python3
"""Pin and verify SHA-256 digests of BOTH Challenge.lean and comparator.json.

Prevents silent statement or target-list drift after Statement Audit.

Usage:
  scripts/check-audit-pin.py --record --auditor "<model/name>" --drafter "<model/name>"   # after Statement Audit passes
  scripts/check-audit-pin.py [--require]                         # verify pins match working tree
"""
import argparse
import datetime
import hashlib
import json
import re
import pathlib
import sys


def sha256_file(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--record", action="store_true", help="Record Challenge.lean + comparator.json SHA-256 to .audit-pin")
    parser.add_argument("--auditor", default="", help="Auditor identifier (required with --record)")
    parser.add_argument("--drafter", default="", help="Who or what drafted the statement, model or person (required with --record)")
    parser.add_argument("--require", action="store_true", help="Fail if .audit-pin is missing")
    args = parser.parse_args()

    root = pathlib.Path(__file__).resolve().parents[1]
    challenge = root / "Challenge.lean"
    comparator = root / "comparator.json"
    pin_path = root / ".audit-pin"

    for p in (challenge, comparator):
        if not p.is_file():
            print(f"FAIL: {p.name} not found", file=sys.stderr)
            return 1

    actual_challenge = sha256_file(challenge)
    actual_comparator = sha256_file(comparator)

    if args.record:
        if not args.auditor.strip():
            print("error: --auditor is required with --record", file=sys.stderr)
            return 2
        drafter = args.drafter.strip()
        if not drafter:
            print("error: --drafter is required with --record: name the model or person that wrote the statement", file=sys.stderr)
            return 2
        # Names are written loosely ("Opus 5.5", "claude-opus-5-5 (fresh context)"), so compare
        # only letters and digits, and treat one name containing the other as the same model.
        a, d = (re.sub(r"[^a-z0-9]", "", s.casefold()) for s in (args.auditor, drafter))
        same = bool(a) and bool(d) and (a == d or (min(len(a), len(d)) >= 4 and (a in d or d in a)))
        payload = {
            "challenge_sha256": actual_challenge,
            "comparator_sha256": actual_comparator,
            "auditor": args.auditor.strip(),
            "drafter": drafter,
            "same_model_audit": same,
            "recorded_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        pin_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(
            f"Recorded audit pin: Challenge.lean ({actual_challenge[:12]}...) + "
            f"comparator.json ({actual_comparator[:12]}...) by {payload['auditor']}."
        )
        if same:
            print(
                "WARNING: the drafter and the auditor look like the same model. This is recorded as a "
                "same-model audit: say so to the owner and in review.notes. If they are in fact "
                "different models, name them more exactly and record again.",
                file=sys.stderr,
            )
        return 0

    if not pin_path.is_file():
        if args.require:
            print("FAIL: .audit-pin is missing; run Statement Audit and record pin before submitting.", file=sys.stderr)
            return 1
        print("OK: no .audit-pin present yet (skipping drift check).")
        return 0

    try:
        data = json.loads(pin_path.read_text(encoding="utf-8"))
        expected_challenge = data["challenge_sha256"]
        expected_comparator = data["comparator_sha256"]
        if not isinstance(expected_challenge, str) or not isinstance(expected_comparator, str):
            raise TypeError("the two digests must be strings")
    except (OSError, KeyError, TypeError, ValueError, RecursionError) as exc:
        print(f"FAIL: invalid .audit-pin (must pin both challenge_sha256 and comparator_sha256): {exc}", file=sys.stderr)
        return 1

    failed = False
    if actual_challenge != expected_challenge:
        print("FAIL: Challenge.lean changed after Statement Audit!", file=sys.stderr)
        print(f"  pinned: {expected_challenge}", file=sys.stderr)
        print(f"  actual: {actual_challenge}", file=sys.stderr)
        failed = True
    if actual_comparator != expected_comparator:
        print("FAIL: comparator.json changed after Statement Audit!", file=sys.stderr)
        print(f"  pinned: {expected_comparator}", file=sys.stderr)
        print(f"  actual: {actual_comparator}", file=sys.stderr)
        failed = True

    if failed:
        print("Re-run Statement Audit and update .audit-pin with scripts/check-audit-pin.py --record.", file=sys.stderr)
        return 1

    print(
        f"PASS: Challenge.lean ({actual_challenge[:12]}...) and "
        f"comparator.json ({actual_comparator[:12]}...) match audited SHA-256."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
