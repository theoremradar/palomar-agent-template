#!/usr/bin/env python3
"""Pin and verify SHA-256 digests of BOTH Challenge.lean and comparator.json.

Prevents silent statement or target-list drift after Statement Audit.

Usage:
  scripts/check-audit-pin.py --record --auditor "<model/name>" --drafter "<model/name>"   # after Statement Audit passes
  scripts/check-audit-pin.py [--require]                         # verify pins match working tree
  scripts/check-audit-pin.py --comments-only                     # did Challenge.lean change only in its comments?
  scripts/check-audit-pin.py --record-comments --writer "<model/name>" --checker "<model/name>"
                                                                 # pin again after a change to comments alone

A change to comments alone needs no new Statement Audit: no declaration changed. `--comments-only`
compares Challenge.lean with the file the audit read, leaving comments out, and `--record-comments`
pins the new file only when that comparison finds nothing. The pin keeps the name of the model that
audited the statements and gains the hash of the file it read, who reworded the comments and who
checked them. Where the comparison cannot be sure, it says so and nothing is pinned: run the audit.
"""
import argparse
import datetime
import hashlib
import json
import re
import pathlib
import subprocess
import sys


def sha256_file(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Undecided(Exception):
    """The source has something this reader will not guess about."""


_CHAR = re.compile(r"'(?:\\(?:x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|.)|[^\\'\n])'")


def code_outside_comments(text: str) -> str:
    """Lean source with its comments left out, for comparing two versions of a file.

    Every character of a comment becomes a space, so what is left keeps its column, and a line
    left empty is dropped. Two files with the same result have the same code at the same columns
    in the same order, and differ only in comments and in blank lines. Anything that could make
    this reader see a comment where Lean sees code raises Undecided: a comment that starts right
    after another character, an interpolated string, a string over several lines.
    """
    out = []
    i, n = 0, len(text)

    def line_of(pos: int) -> int:
        return text.count("\n", 0, pos) + 1

    while i < n:
        c = text[i]
        two = text[i:i + 2]
        if two in ("--", "/-"):
            if i > 0 and not text[i - 1].isspace():
                raise Undecided(f"line {line_of(i)}: '{two}' follows another character with no space between")
            if two == "--":
                j = text.find("\n", i)
                j = n if j < 0 else j
            else:
                depth, j = 1, i + 2
                while depth and j < n:
                    if text.startswith("/-", j):
                        depth, j = depth + 1, j + 2
                    elif text.startswith("-/", j):
                        depth, j = depth - 1, j + 2
                    else:
                        j += 1
                if depth:
                    raise Undecided(f"line {line_of(i)}: a block comment is not closed")
            out.append("".join("\n" if ch == "\n" else " " for ch in text[i:j]))
            i = j
        elif c == '"':
            raw = re.search(r"(?<![A-Za-z0-9_'.])r(#*)$", text[max(0, i - 40):i])
            if i > 0 and text[i - 1] == "!":
                raise Undecided(f"line {line_of(i)}: an interpolated string")
            if raw:
                end = text.find('"' + raw.group(1), i + 1)
                if end < 0:
                    raise Undecided(f"line {line_of(i)}: a string is not closed")
                j = end + 1 + len(raw.group(1))
            else:
                j = i + 1
                while j < n and text[j] != '"':
                    j += 2 if text[j] == "\\" else 1
                if j >= n:
                    raise Undecided(f"line {line_of(i)}: a string is not closed")
                j += 1
            if "\n" in text[i:j]:
                raise Undecided(f"line {line_of(i)}: a string runs over several lines")
            out.append(text[i:j])
            i = j
        elif c == "'" and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] in "_'!?.")) and _CHAR.match(text, i):
            j = _CHAR.match(text, i).end()
            out.append(text[i:j])
            i = j
        elif c == "\u00ab":
            j = text.find("\u00bb", i)
            if j < 0 or "\n" in text[i:j]:
                raise Undecided(f"line {line_of(i)}: a quoted name is not closed")
            out.append(text[i:j + 1])
            i = j + 1
        else:
            out.append(c)
            i += 1
    lines = (line.rstrip() for line in "".join(out).split("\n"))
    return "\n".join(line for line in lines if line) + "\n"


def code_sha256(text: str) -> str:
    return hashlib.sha256(code_outside_comments(text).encode("utf-8")).hexdigest()


def same_model(a: str, b: str) -> bool:
    # Names are written loosely ("Opus 5.5", "claude-opus-5-5 (fresh context)"), so compare
    # only letters and digits, and treat one name containing the other as the same model.
    a, b = (re.sub(r"[^a-z0-9]", "", s.casefold()) for s in (a, b))
    return bool(a) and bool(b) and (a == b or (min(len(a), len(b)) >= 4 and (a in b or b in a)))


def audited_code_sha256(root: pathlib.Path, data: dict):
    """The code hash of the file the audit read: from the pin, or from that file in git's history."""
    if data.get("challenge_code_sha256"):
        return data["challenge_code_sha256"], "the pin"
    wanted = data.get("audited_challenge_sha256") or data["challenge_sha256"]
    try:
        revs = subprocess.run(
            ["git", "-C", str(root), "log", "--format=%H", "--", "Challenge.lean"],
            capture_output=True, text=True, check=True,
        ).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        return None, "git could not list this file's history"
    for rev in revs:
        blob = subprocess.run(["git", "-C", str(root), "show", f"{rev}:Challenge.lean"], capture_output=True)
        if blob.returncode == 0 and hashlib.sha256(blob.stdout).hexdigest() == wanted:
            return code_sha256(blob.stdout.decode("utf-8")), f"commit {rev[:12]}"
    return None, "the audited Challenge.lean is in no commit of this repository"


def compare_comments(root: pathlib.Path, challenge: pathlib.Path, comparator: pathlib.Path, data: dict):
    """(verdict, line): 'same', 'comments', 'code' or 'undecided'."""
    if sha256_file(comparator) != data["comparator_sha256"]:
        return "code", "comparator.json changed, and it has no comments."
    if sha256_file(challenge) == data["challenge_sha256"]:
        return "same", "Challenge.lean is the pinned file."
    try:
        audited, where = audited_code_sha256(root, data)
        if audited is None:
            return "undecided", f"Cannot compare with the audited file: {where}."
        actual = code_sha256(challenge.read_text(encoding="utf-8"))
    except (Undecided, UnicodeDecodeError) as exc:
        return "undecided", f"Cannot tell comments from code here ({exc})."
    if actual == audited:
        return "comments", f"Outside its comments, Challenge.lean is the audited file (compared with {where})."
    return "code", f"Challenge.lean differs from the audited file outside its comments (compared with {where})."


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--record", action="store_true", help="Record Challenge.lean + comparator.json SHA-256 to .audit-pin")
    parser.add_argument("--auditor", default="", help="Auditor identifier (required with --record)")
    parser.add_argument("--drafter", default="", help="Who or what drafted the statement, model or person (required with --record)")
    parser.add_argument("--require", action="store_true", help="Fail if .audit-pin is missing")
    parser.add_argument("--comments-only", action="store_true", help="Say whether Challenge.lean differs from the audited file in comments alone (exit 0 yes or unchanged, 1 no, 2 cannot tell)")
    parser.add_argument("--record-comments", action="store_true", help="Pin Challenge.lean again after a change to its comments alone; refuses anything else")
    parser.add_argument("--writer", default="", help="Who or what reworded the comments (required with --record-comments)")
    parser.add_argument("--checker", default="", help="Who or what checked the new comments against the declarations (required with --record-comments)")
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
        same = same_model(args.auditor, drafter)
        payload = {
            "challenge_sha256": actual_challenge,
            "comparator_sha256": actual_comparator,
            "auditor": args.auditor.strip(),
            "drafter": drafter,
            "same_model_audit": same,
            "recorded_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        try:
            # Lets a later change to comments alone be told from a change to the code.
            payload["challenge_code_sha256"] = code_sha256(challenge.read_text(encoding="utf-8"))
        except (Undecided, UnicodeDecodeError):
            pass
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
    except (OSError, KeyError, json.JSONDecodeError) as exc:
        print(f"FAIL: invalid .audit-pin (must pin both challenge_sha256 and comparator_sha256): {exc}", file=sys.stderr)
        return 1

    if args.comments_only or args.record_comments:
        verdict, line = compare_comments(root, challenge, comparator, data)
        if args.comments_only:
            print(line)
            if verdict == "comments":
                print("Only comments changed. Have them checked against the declarations, then pin with --record-comments.")
            return {"same": 0, "comments": 0, "code": 1, "undecided": 2}[verdict]
        writer, checker = args.writer.strip(), args.checker.strip()
        if not writer or not checker:
            print("error: --writer and --checker are required with --record-comments: who reworded the comments, and who checked them", file=sys.stderr)
            return 2
        if verdict == "same":
            print(f"{line} Nothing to record.")
            return 0
        if verdict != "comments":
            print(f"REFUSED: {line}", file=sys.stderr)
            print("That needs a new Statement Audit and --record.", file=sys.stderr)
            return 1 if verdict == "code" else 2
        same = same_model(writer, checker)
        data.setdefault("audited_challenge_sha256", expected_challenge)
        data.setdefault("challenge_code_sha256", code_sha256(challenge.read_text(encoding="utf-8")))
        data["challenge_sha256"] = actual_challenge
        data["comments_changed_after_audit"] = True
        data["comments_writer"] = writer
        data["comments_checker"] = checker
        data["same_model_comment_check"] = same
        data["comments_recorded_utc"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        pin_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(line)
        print(
            f"Recorded: Challenge.lean ({actual_challenge[:12]}...) with comments reworded by {writer} and "
            f"checked by {checker}. The statements are as audited by {data.get('auditor', 'the auditor on record')}."
        )
        if same:
            print(
                "WARNING: the writer and the checker of the comments look like the same model. This is "
                "recorded: say so to the owner and in review.notes.",
                file=sys.stderr,
            )
        return 0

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
        verdict, line = compare_comments(root, challenge, comparator, data)
        if verdict == "comments":
            print(line, file=sys.stderr)
            print(
                "Only comments changed: have them checked against the declarations, then pin with "
                "scripts/check-audit-pin.py --record-comments.",
                file=sys.stderr,
            )
        else:
            print("Re-run Statement Audit and update .audit-pin with scripts/check-audit-pin.py --record.", file=sys.stderr)
        return 1

    print(
        f"PASS: Challenge.lean ({actual_challenge[:12]}...) and "
        f"comparator.json ({actual_comparator[:12]}...) match audited SHA-256."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
