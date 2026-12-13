#!/usr/bin/env python3
"""Write the results table of the README, and the parts of the Palomar notes it decides, from formalization.yaml.

What each result is and how far it is formalized is said once, in `alignment.statements`
(docs/PROTOCOL.md, Stage 2, step 3), and the Statement Audit reads that table against the
statements. A README or a set of notes that says it again by hand can say more than the table
does, and nothing compares them. This script writes those words from the table instead.

  python3 scripts/render-results.py            the table, as Markdown, on standard output
  python3 scripts/render-results.py --write    put it in README.md, between the two marker lines
  python3 scripts/render-results.py --check    exit 1 if README.md's table is not the one above
  python3 scripts/render-results.py --notes    the table's parts of the Palomar notes, as plain text

The marker lines are `<!-- results-table:begin -->` and `<!-- results-table:end -->`, each on a
line of its own. `--write` replaces what is between them and nothing else, and it never chooses
a place: a README without the markers is left as it is. `--check` passes such a README too, and
says that its table is not managed.

`--notes` prints `Compared theorems (n):`, `Not included:` and `Divergences:`, in the layout of
Stage 5. Under the first there is one line for each row that names a compared theorem, with every
compared theorem the row names: a row's note is about all of them, and a theorem named in two
rows is in two lines. The first paragraph and `Related:` are yours to write. It turns the symbols
it knows into plain characters. On standard error it names any it does not know, any whose plain
form the text already uses for something else, and any row that also names a declaration that
is not compared.

It reads the files and writes nothing but README.md under `--write`. Exit 0 when done, 1 when
`--check` finds a difference or a file cannot be used, 2 for a table that still holds the
template's placeholders.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys

BEGIN = "<!-- results-table:begin -->"
END = "<!-- results-table:end -->"
# Symbols the notes may not carry (Stage 5: plain characters only), with what to write instead.
PLAIN = {
    "≥": ">=", "≤": "<=", "≠": "!=", "→": "->", "←": "<-", "↔": "<->", "⟹": "=>", "⇒": "=>",
    "×": " times ", "·": "*", "∈": " in ", "∉": " not in ", "⊆": " subseteq ", "⊂": " subset ",
    "∀": "for all ", "∃": "there exists ", "∞": "infinity", "√": "sqrt ", "≈": "~", "∑": "sum ",
    "±": "+/-", "‖": "||", "∝": " proportional to ", "≃": " simeq ", "≅": " cong ", "⋆": " star ", "∘": " circ ",
    "∏": "prod ", "∩": " intersect ", "∪": " union ", "⌊": "floor(", "⌋": ")", "⌈": "ceil(", "⌉": ")",
    # Doubled, as they are often typed: a text with the reals and a radius R must keep them apart.
    "ℝ": "RR", "ℕ": "NN", "ℤ": "ZZ", "ℚ": "QQ", "ℂ": "CC", "ℓ": "ell",
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "θ": "theta",
    "λ": "lambda", "μ": "mu", "π": "pi", "ρ": "rho", "σ": "sigma", "τ": "tau", "φ": "phi",
    "χ": "chi", "ψ": "psi", "ω": "omega", "Γ": "Gamma", "Δ": "Delta", "Λ": "Lambda",
    "Σ": "Sigma", "Φ": "Phi", "Ω": "Omega",
    "–": "-", "—": " - ", "−": "-", "‘": "'", "’": "'", "“": '"', "”": '"', "…": "...", " ": " ",
}
# Symbols whose plain form is a name or a sign that a text may already use for something else: a
# letter, or a product. The others are written as words or signs that mean the same wherever they
# stand (`in`, `>=`, `sqrt`), so a text that has both forms says nothing twice.
NAMES = set("ℝℕℤℚℂℓαβγδεθλμπρστφχψωΓΔΛΣΦΩ·×⋆∘")
# The words a status starts with (docs/PROTOCOL.md, Stage 2, step 3), as check-alignment.py reads them.
STATUS_WORDS = ("not formalized", "conditional", "adapted", "partial", "proved")
SUPERSCRIPT = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹ⁿ⁺⁻", "0123456789n+-"))
SUBSCRIPT = dict(zip("₀₁₂₃₄₅₆₇₈₉₊₋ᵢⱼₖₘₙ", "0123456789+-ijkmn"))


def load_yaml(path: pathlib.Path):
    """The file as plain data, read by Ruby's standard YAML, as the other scripts here do."""
    out = subprocess.check_output(
        [
            "ruby",
            "-rdate",
            "-ryaml",
            "-rjson",
            "-e",
            "puts JSON.generate(YAML.safe_load(File.read(ARGV[0]), permitted_classes: [Date], aliases: false))",
            str(path),
        ],
        text=True,
    )
    return json.loads(out)


def text(value) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def lean_names(value) -> list[str]:
    """The declarations a row names. One string may hold several; "none" names nothing."""
    parts = value if isinstance(value, list) else re.split(r"[\s,;]+", value if isinstance(value, str) else "")
    names = [part.strip() for part in parts if isinstance(part, str) and part.strip()]
    return [name for name in names if name.lower() not in ("none", "n/a")]


def status_word(status: str) -> str:
    """The word of the convention that `status` starts with ("proved, first part" is `proved`),
    or its first word where it starts with none."""
    low = status.lower()
    for word in STATUS_WORDS:
        if low == word or (low.startswith(word) and not low[len(word)].isalnum()):
            return word
    return (low.split() or [""])[0]


def cell(value: str) -> str:
    """A table cell: one line, with the bar that would end it escaped."""
    return value.replace("|", "\\|")


def table(rows: list[dict]) -> str:
    lines = ["| In the paper | Lean declaration | Status | Note |", "|---|---|---|---|"]
    for row in rows:
        names = lean_names(row.get("lean"))
        lean = "<br>".join(f"`{name}`" for name in names) if names else "none"
        lines.append(
            "| " + " | ".join(cell(part) for part in (text(row.get("source")), lean, text(row.get("status")), text(row.get("note")))) + " |"
        )
    return "\n".join(lines)


def plain(value: str, unknown: set[str]) -> str:
    """`value` in plain characters. A raised or lowered run becomes ^... or _...; what is not known is kept and reported.

    Two things that differ in the source differ here: `subset` and `subseteq` (as TeX names them),
    the reals `RR` and a letter `R`, `ell` and `l`. A raised or lowered run is put in brackets
    unless it is a number or one letter with no letter or digit after it, so that x^(n+1) is not
    read as x^n + 1, nor x^(2)3 as x^23.
    """
    def run_of(table, mark):
        def write(match):
            run = "".join(table.get(c, c) for c in match.group(0))
            after = match.string[match.end():match.end() + 1]
            bare = re.fullmatch(r"[0-9]+|[a-z]", run) and not (after.isascii() and after.isalnum())
            return mark + (run if bare else f"({run})")
        return write
    # A slash between two raised runs is inside the exponent: x⁻¹/² is x^(-1/2).
    raised = "[" + "".join(SUPERSCRIPT) + "]+"
    value = re.sub(raised + "(?:/" + raised + ")*", run_of(SUPERSCRIPT, "^"), value)
    value = re.sub("[" + "".join(SUBSCRIPT) + "]+", run_of(SUBSCRIPT, "_"), value)
    out = []
    word = False  # the last thing written was a spelled-out letter, such as "alpha"
    for char in value:
        if char in PLAIN:
            new = PLAIN[char]
            spelled = len(new) > 1 and new.isalpha() and new.isascii()
            # "αΛ" is two letters: keep them apart once each is a word. So with any word written
            # after a letter or a digit: "2√n" is "2 sqrt n", not "2sqrt n".
            if (spelled or new[:1].isalpha()) and out and out[-1][-1:].isalnum():
                out.append(" ")
            out.append(new)
            word = spelled
        else:
            if ord(char) > 126:
                unknown.add(char)
            if word and char.isalnum():
                out.append(" ")
            out.append(char)
            word = False
    return re.sub(r" {2,}", " ", "".join(out)).replace("sqrt (", "sqrt(").replace("( ", "(").strip()


def clashes(raw: str) -> list[str]:
    """Symbols of `raw` whose plain form is already in `raw` as something else: `ℓ` beside `ell`,
    `·` beside `*`. Written out, the two can no longer be told apart."""
    found = []
    for char, new in PLAIN.items():
        token = new.strip()
        if char not in NAMES or char not in raw or not token:
            continue
        if token.isalnum():
            there = re.search(r"(?<![A-Za-z0-9])" + re.escape(token) + r"(?![A-Za-z0-9])", raw)
        else:
            there = token in raw
        if there:
            found.append(f"{char} (written {token})")
    return found


def notes(rows: list[dict], compared: list[str], divergences: str) -> tuple[str, set[str], list[str], list[str], list[str], list[str]]:
    """The parts of the notes the table decides, the symbols left in them, the compared theorems
    with no row, those named in rows of different statuses, the rows that also name a declaration
    that is not compared, and the symbols whose plain form the text already uses."""
    unknown: set[str] = set()
    raw: list[str] = []
    shared: list[str] = []
    parts = []
    lines = []
    listed: set[str] = set()
    # One line for each row that names a compared theorem, with all the compared theorems it names:
    # a row's note is about all of them, so it is never given to one of them alone, and a theorem
    # named in two rows is in two lines, each with its row's status.
    named = [[name for name in lean_names(row.get("lean")) if name in compared] for row in rows]
    word = [status_word(text(row.get("status"))) for row in rows]
    statuses: dict[str, set[str]] = {}
    for index, names in enumerate(named):
        for name in names:
            statuses.setdefault(name, set()).add(word[index] or "no status")
    mixed = [f"{name} ({', '.join(sorted(statuses[name]))})" for name in compared if len(statuses.get(name, ())) > 1]
    for index, row in enumerate(rows):
        names = named[index]
        if not names:
            continue
        listed.update(names)
        status = text(row.get("status"))
        said = text(row.get("note")) or text(row.get("source"))
        # `proved` is what a reader assumes: any other status is said first, so that no line reads as
        # more. It is left out only where the note opens with it as a label ("Conditional: ...",
        # "Partial (finite sums)."): "Partial sums are bounded" is a sentence and not a label.
        lead = status[:1].upper() + status[1:].rstrip(".") + ". "
        # The whole status, qualification included: "Partial: forward only." does not say
        # "partial: n <= 10 only".
        whole = status.lower().rstrip(".")
        labelled = said.lower().startswith(whole) and re.match(r"\s*[:.(]|$", said[len(whole):])
        if not status or status.lower() == "proved" or labelled:
            lead = ""
        # A note about several declarations is not given to some of them as if it were theirs.
        others = [name for name in lean_names(row.get("lean")) if name not in compared]
        also = ""
        if others:
            also = f" (the row also names {', '.join(others)}, not compared)"
            shared.append(f"{', '.join(names)} (with {', '.join(others)})")
        raw.append(lead + said)
        lines.append(f"- {', '.join(names)}{also}: {plain(lead + said, unknown)}")
    missing = [name for name in compared if name not in listed]
    if lines:
        parts.append(f"Compared theorems ({len(compared)}):\n" + "\n".join(lines))
    left = []
    for row in rows:
        if text(row.get("status")).lower().startswith("not formalized"):
            why = text(row.get("note"))
            raw.append(text(row.get("source")) + " " + why)
            left.append(plain(text(row.get("source")) + (f" ({why.rstrip('.')})" if why else ""), unknown))
    if left:
        parts.append("Not included: " + "; ".join(left) + ".")
    if divergences:
        raw.append(divergences)
        parts.append("Divergences: " + plain(divergences, unknown))
    body = "\n\n".join(parts)
    # Whatever is left that is not a plain character, a declaration's name included: a name is
    # kept exactly, since it has to match the declaration.
    unknown.update(char for char in body if ord(char) > 126)
    return body, unknown, missing, mixed, shared, clashes(" ".join(raw))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--metadata", default="formalization.yaml")
    parser.add_argument("--comparator", default="comparator.json")
    parser.add_argument("--readme", default="README.md")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="put the table in the README, between the marker lines")
    mode.add_argument("--check", action="store_true", help="exit 1 if the README's table differs")
    mode.add_argument("--notes", action="store_true", help="print the table's parts of the Palomar notes")
    args = parser.parse_args()

    try:
        data = load_yaml(pathlib.Path(args.metadata))
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        print(f"error: cannot read {args.metadata}: {error}", file=sys.stderr)
        return 1
    alignment = data.get("alignment") if isinstance(data, dict) else None
    rows = alignment.get("statements") if isinstance(alignment, dict) else None
    rows = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    if not rows:
        print(f"error: {args.metadata} has no rows under alignment.statements", file=sys.stderr)
        return 1
    if any("TEMPLATE" in text(row.get(key)) for row in rows for key in ("source", "lean", "status")):
        print(f"{args.metadata} still holds the template's placeholders: there is no table to write yet.", file=sys.stderr)
        return 2

    if args.notes:
        try:
            compared = json.loads(pathlib.Path(args.comparator).read_text(encoding="utf-8")).get("theorem_names", [])
        except (OSError, json.JSONDecodeError) as error:
            print(f"error: cannot read {args.comparator}: {error}", file=sys.stderr)
            return 1
        fidelity = data.get("fidelity") if isinstance(data.get("fidelity"), dict) else {}
        divergences = fidelity.get("divergences")
        if isinstance(divergences, list):
            divergences = " ".join(text(item) for item in divergences)
        body, unknown, missing, mixed, shared, clashing = notes(rows, compared, text(divergences))
        print(body)
        for names in shared:
            print(f"warning: the row of {names} names a declaration that is not compared. Its note is about all of them: say by hand what holds of the compared ones.", file=sys.stderr)
        if clashing:
            print(
                "warning: written out, these meet something the text already has under the same spelling: " + "; ".join(clashing) + ". Tell them apart by hand.",
                file=sys.stderr,
            )
        for name in mixed:
            print(f"warning: {name} is named in rows of different statuses. Each row has its line: check that no line reads as more than the others allow.", file=sys.stderr)
        for name in missing:
            print(f"warning: {name} is in {args.comparator} and no row names it, so the notes do not list it.", file=sys.stderr)
        if unknown:
            print(
                "warning: not plain characters, kept as they are: " + " ".join(sorted(unknown)) + ". Write them out before pasting, except in a declaration's name, which has to stay as it is.",
                file=sys.stderr,
            )
        return 0

    wanted = table(rows)
    if not (args.write or args.check):
        print(wanted)
        return 0

    readme = pathlib.Path(args.readme)
    try:
        current = readme.read_text(encoding="utf-8")
    except OSError as error:
        print(f"error: cannot read {args.readme}: {error}", file=sys.stderr)
        return 1
    lines = current.split("\n")
    begins = [i for i, line in enumerate(lines) if line.strip() == BEGIN]
    ends = [i for i, line in enumerate(lines) if line.strip() == END]
    if not begins and not ends:
        if args.check:
            print(f"{args.readme} has no results-table markers: its table is not managed by this script.")
            return 0
        print(
            f"error: {args.readme} has no marker lines. Put these two where the table belongs, each on a line of its own, and run again:\n"
            f"{BEGIN}\n{END}",
            file=sys.stderr,
        )
        return 1
    if len(begins) != 1 or len(ends) != 1 or ends[0] < begins[0]:
        print(f"error: {args.readme} needs one `{BEGIN}` line and, after it, one `{END}` line.", file=sys.stderr)
        return 1
    found = "\n".join(lines[begins[0] + 1 : ends[0]]).strip("\n")
    if found == wanted:
        print(f"{args.readme}: the results table is the one in {args.metadata}.")
        return 0
    if args.check:
        print(
            f"FAIL: the results table in {args.readme} is not the one in {args.metadata}. "
            "Change the row in formalization.yaml, then run: python3 scripts/render-results.py --write",
            file=sys.stderr,
        )
        return 1
    lines[begins[0] + 1 : ends[0]] = wanted.split("\n")
    readme.write_text("\n".join(lines), encoding="utf-8")
    print(f"{args.readme}: wrote the results table ({len(rows)} rows) from {args.metadata}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
