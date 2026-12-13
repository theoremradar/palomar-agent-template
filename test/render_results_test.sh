#!/usr/bin/env bash
set -uo pipefail

# Tests for scripts/render-results.py, in a throwaway folder. Ruby reads the YAML; Lean is not needed.
# Usage: test/render_results_test.sh

root="$(cd "$(dirname "$0")/.." && pwd)"
script="$root/scripts/render-results.py"
work=$(mktemp -d "${TMPDIR:-/tmp}/render-results-test.XXXXXX")
trap 'rm -rf "$work"' EXIT

failures=0
ok() { echo "ok    $1"; }
bad() { echo "FAIL  $1"; failures=$((failures + 1)); }
expect() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (got '$2', wanted '$3')"; fi; }
shows() { case "$out" in *"$2"*) ok "$1" ;; *) bad "$1 (output lacks '$2')" ;; esac; }
lacks() { case "$out" in *"$2"*) bad "$1 (output has '$2')" ;; *) ok "$1" ;; esac; }

row() { # source lean module status note
  printf '    - source: "%s"\n      lean: "%s"\n      module: "%s"\n      status: "%s"\n      note: "%s"\n' "$1" "$2" "$3" "$4" "$5"
}
run() { out=$(cd "$work" && python3 -I "$script" "$@" 2>&1); code=$?; }

# The template's own file: placeholders, no table to write.
out=$(cd "$root" && python3 -I "$script" 2>&1); code=$?
expect "the template's placeholders: exit 2" "$code" 2
shows "the template's placeholders are recognised" "still holds the template's placeholders"

{
  printf 'fidelity:\n  divergences: >-\n    The domain is Fin n → ℝ,\n    not a Hilbert space.\n'
  printf 'alignment:\n  namespace: "P"\n  inventory: "all-results"\n  statements:\n'
  row "arXiv:2601.12345v2, Theorem 1 and Theorem 2" "P.main, P.second" "Challenge" "proved" "Both bounds, for n ≥ 2."
  row "arXiv:2601.12345v2, Theorem 1" "P.main" "Challenge" "proved" "χ(ℝ⁴) ≤ 43 | the upper bound."
  row "arXiv:2601.12345v2, Theorem 2" "P.second" "Challenge" "conditional" "The hypothesis hB assumes a cited theorem, γ₈ ≤ 2."
  row "arXiv:2601.12345v2, Corollary 3" "P.third" "Challenge" "partial: the upper bound" "Partial, the upper bound only; uses ∮."
  row "arXiv:2601.12345v2, Remark 4 (sharpness)" "none" "none" "not formalized" "Left out at Gate 1."
  row "arXiv:2601.12345v2, Lemma 5" "P.fifth, P.aux" "Challenge" "proved" "For xⁿ⁺¹ ≤ y² and A ⊂ B ⊆ C, with a₁₂ and b⁻¹."
  row "arXiv:2601.12345v2, Lemma 5, second part" "P.fifth" "Challenge" "conditional" "The hypothesis hC assumes a cited theorem."
} > "$work/formalization.yaml"
printf '{"theorem_names": ["P.main", "P.second", "P.third", "P.fourth", "P.fifth"]}\n' > "$work/comparator.json"

# 1. The table.
run
expect "a table is printed: exit 0" "$code" 0
shows "the header row" "| In the paper | Lean declaration | Status | Note |"
shows "a row, with its declaration as code" '| arXiv:2601.12345v2, Theorem 2 | `P.second` | conditional | The hypothesis hB assumes a cited theorem, γ₈ ≤ 2. |'
shows "several declarations share a cell" '`P.main`<br>`P.second`'
shows "a bar inside a note is escaped" 'χ(ℝ⁴) ≤ 43 \| the upper bound.'
shows "a result with no declaration says none" "| arXiv:2601.12345v2, Remark 4 (sharpness) | none | not formalized | Left out at Gate 1. |"
expect "one line for each row, and two of header" "$(printf '%s\n' "$out" | wc -l | tr -d ' ')" 9

# 2. The README: never a place of the script's choosing.
printf '# A formalization\n\nText above.\n' > "$work/README.md"
cp "$work/README.md" "$work/before.md"
run --check
expect "a README without markers passes the check" "$code" 0
shows "and is called not managed" "not managed"
run --write
expect "a README without markers is not written" "$code" 1
shows "the markers are given" "<!-- results-table:begin -->"
if cmp -s "$work/README.md" "$work/before.md"; then ok "that README is left as it was"; else bad "that README is left as it was"; fi

printf '# A formalization\n\nText above.\n\n<!-- results-table:begin -->\nan old table\n<!-- results-table:end -->\n\nText below.\n' > "$work/README.md"
run --check
expect "a table that differs fails the check" "$code" 1
shows "the failure says how to fix it" "render-results.py --write"
run --write
expect "the table is written between the markers" "$code" 0
out=$(cat "$work/README.md")
shows "the table is in the README" '| arXiv:2601.12345v2, Theorem 2 | `P.second` | conditional |'
shows "the text above is kept" "Text above."
shows "the text below is kept" "Text below."
lacks "the old table is gone" "an old table"
run --check
expect "the check passes after the write" "$code" 0
cp "$work/README.md" "$work/before.md"
run --write
if cmp -s "$work/README.md" "$work/before.md"; then ok "a second write changes nothing"; else bad "a second write changes nothing"; fi

printf '<!-- results-table:begin -->\n<!-- results-table:begin -->\n<!-- results-table:end -->\n' > "$work/README.md"
run --write
expect "two begin markers are an error" "$code" 1

# 3. The notes.
run --notes
expect "the notes are printed: exit 0" "$code" 0
shows "the count is of comparator.json" "Compared theorems (5):"
shows "one line for each row that names a compared theorem" "- P.main: chi(RR^4) <= 43 | the upper bound."
shows "a row that names two keeps both: its note is about both" "- P.main, P.second: Both bounds, for n >= 2."
shows "a status other than proved is said first" "- P.second: Conditional. The hypothesis hB assumes a cited theorem, gamma_8 <= 2."
shows "a note that opens with the status word in a sentence still gets the status" "- P.third: Partial: the upper bound. Partial, the upper bound only"
shows "what is not formalized is listed" "Not included: arXiv:2601.12345v2, Remark 4 (sharpness) (Left out at Gate 1)."
shows "the divergences are one line in plain characters" "Divergences: The domain is Fin n -> RR, not a Hilbert space."
shows "a compared theorem with no row is reported" "warning: P.fourth is in comparator.json and no row names it"
shows "a symbol it does not know is named" "kept as they are: ∮"
shows "a theorem named in rows of different statuses has a line from each: the conditional one" "- P.fifth: Conditional. The hypothesis hC assumes a cited theorem."
shows "and the proved one, which says that its row names more" "- P.fifth (the row also names P.aux, not compared): For x^(n+1) <= y^2"
shows "a row that also names a declaration that is not compared is reported" "warning: the row of P.fifth (with P.aux) names a declaration that is not compared"
shows "and the theorem is reported for a check by hand" "warning: P.fifth (conditional, proved) is named in rows of different statuses"
lacks "a theorem whose rows agree is not reported" "warning: P.main"

# 4. Symbols: what differs stays different, and a raised run keeps its extent.
{
  printf 'alignment:\n  namespace: "P"\n  statements:\n'
  row "arXiv:2601.12345v2, Lemma 5" "P.third" "Challenge" "proved" "For xⁿ⁺¹ ≤ y² and A ⊂ B ⊆ C, with a₁₂, b⁻¹, cⁿ and dᵢ₊₁."
  row "arXiv:2601.12345v2, Lemma 6" "P.main" "Challenge" "partial: finite sums only" "Partial sums are bounded, for ℓ ≠ l and n ∈ ℕ with N fixed."
  row "arXiv:2601.12345v2, Lemma 7" "P.second" "Challenge" "conditional" "Conditional (on hC): 2×x = 6 and x²3 = 12, with s⁻¹/² and x²/y."
  row "arXiv:2601.12345v2, Lemma 8" "P.fourth" "Challenge" "partial: n ≤ 10 only" "Partial: forward direction only, with a⋆b ≠ a·b and ℓ ≠ ell."
  row "arXiv:2601.12345v2, Lemma 10, first part" "P.fifth" "Challenge" "proved, first part" "At most 2√n and x√2, with 3⌊y⌋."
  row "arXiv:2601.12345v2, Lemma 10, second part" "P.fifth" "Challenge" "proved" "The second part."
  row "arXiv:2601.12345v2, Lemma 9" "P.δ" "Challenge" "proved" "A bound."
} > "$work/only.yaml"
printf '{"theorem_names": ["P.main", "P.second", "P.third", "P.fourth", "P.fifth", "P.δ"]}\n' > "$work/greek.json"
run --notes --metadata only.yaml --comparator greek.json
expect "the notes are printed: exit 0" "$code" 0
shows "a raised sum is bracketed, a raised number is not" "x^(n+1) <= y^2"
shows "strict and weak inclusion are written differently" "A subset B subseteq C"
shows "a lowered number, a raised negative, a raised letter, a lowered sum" "a_12, b^(-1), c^n and d_(i+1)."
shows "a status is not dropped because the note's first word is the same" "- P.main: Partial: finite sums only. Partial sums are bounded"
shows "two letters that differ stay two, and so do the naturals and a letter N" "for ell != l and n in NN with N fixed."
shows "a note that opens with the status as a label is not given it twice" "- P.second: Conditional (on hC): 2 times x = 6"
shows "a label with another qualification does not stand for the status" "- P.fourth: Partial: n <= 10 only. Partial: forward direction only"
shows "two products that differ are written differently" "a star b != a*b"
shows "a symbol whose plain form the text already has is reported" "ℓ (written ell)"
shows "a declaration's name is kept exactly" "- P.δ: A bound."
shows "and its character is reported" "kept as they are: δ"
shows "a raised number is closed before a digit that follows it" "x^(2)3 = 12,"
shows "a slash between two raised runs stays in the exponent, and one after a single run does not" "with s^(-1/2) and x^2/y."
shows "a word written out after a digit or a letter stands apart from it" "- P.fifth: Proved, first part. At most 2 sqrt n and x sqrt 2, with 3 floor(y)."
lacks "a status qualified after a comma is still its word, and is not a second status" "warning: P.fifth"

# 5. A row with no status is a fault for check-alignment.py to report, not a crash here.
{
  printf 'alignment:\n  namespace: "P"\n  statements:\n'
  row "arXiv:2601.12345v2, Lemma 5" "P.third" "Challenge" "" "A note."
} > "$work/blank.yaml"
run --notes --metadata blank.yaml
expect "a row with an empty status does not stop the notes" "$code" 0
shows "its line is printed from the note" "- P.third: A note."

lacks "no symbol it knows is left" "≤"

echo
if [ "$failures" -eq 0 ]; then
  echo "all passed"
else
  echo "$failures failed"
  exit 1
fi
