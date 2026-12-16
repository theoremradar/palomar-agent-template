#!/usr/bin/env bash
set -uo pipefail

# Tests for scripts/check-statements.sh, on a throwaway Lake project that needs no Mathlib.
# Unlike the other script tests this one runs Lean itself: it needs `lake`, and the
# toolchain named in lean-toolchain, with its `leanexport` and `Lake.Check.Compare`. Each case
# builds two or three small modules. The script's verdict is `Lake.Check.compareAt` on the two exports,
# so each case here says what Comparator's statement comparison answers for that pair of files.
# Usage: test/check_statements_test.sh

root="$(cd "$(dirname "$0")/.." && pwd)"
if ! command -v lake >/dev/null 2>&1; then
  echo "error: this test runs Lean; lake was not found" >&2
  exit 1
fi
work=$(mktemp -d "${TMPDIR:-/tmp}/check-statements-test.XXXXXX")
trap 'rm -rf "$work"' EXIT

failures=0
ok() { echo "ok    $1"; }
bad() { echo "FAIL  $1"; failures=$((failures + 1)); }
expect() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (got '$2', wanted '$3')"; fi; }
shows() { case "$out" in *"$2"*) ok "$1" ;; *) bad "$1 (output lacks '$2')" ;; esac; }
lacks() { case "$out" in *"$2"*) bad "$1 (output has '$2')" ;; *) ok "$1" ;; esac; }

p="$work/p"
mkdir -p "$p/scripts" "$p/P"
cp "$root/scripts/check-statements.sh" "$p/scripts/check-statements.sh"
cp "$root/lean-toolchain" "$p/lean-toolchain"
cat > "$p/lakefile.toml" <<'EOF'
name = "p"
defaultTargets = ["Challenge", "Solution"]

[[lean_lib]]
name = "P"

[[lean_lib]]
name = "Challenge"

[[lean_lib]]
name = "Solution"
EOF
cat > "$p/comparator.json" <<'EOF'
{
  "challenge_module": "Challenge",
  "solution_module": "Solution",
  "theorem_names": ["main_result"],
  "definition_names": [],
  "permitted_axioms": ["propext", "Quot.sound", "Classical.choice"]
}
EOF
statement='theorem main_result (e : Ev) : ∃ a, (dbl e).f 0 = 2 * a := by
  sorry'
cat > "$p/Solution.lean" <<EOF
module

public import P.Defs

public section

$statement
EOF

# One restated definition with a proof inside it. $1 = attribute, $2 = the proof's lines,
# $3 = declarations to put before it, if any.
defs() {
  cat <<EOF
module

public section

${3:-}

structure Ev where
  f : Nat → Nat
  h : ∀ i, ∃ a, f i = 2 * a

$1 def dbl (e : Ev) : Ev where
  f := fun i => 2 * e.f i
  h := by
    intro i
$2
EOF
}
# $1, $2: attribute and proof in Challenge.lean; $3, $4: the same in P/Defs.lean;
# $5, $6: declarations before the definition in each, if any.
project() {
  { defs "$1" "$2" "${5:-}"; printf '\n%s\n' "$statement"; } > "$p/Challenge.lean"
  defs "$3" "$4" "${6:-}" > "$p/P/Defs.lean"
}
run() { out=$("$p/scripts/check-statements.sh" 2>&1); code=$?; }

obtain='    obtain ⟨a, ha⟩ := e.h i
    exact ⟨2 * a, congrArg (2 * ·) ha⟩'
pattern='    have ⟨a, ha⟩ := e.h i
    exact ⟨2 * a, congrArg (2 * ·) ha⟩'
term_pattern='    exact let ⟨a, ha⟩ := e.h i; ⟨2 * a, congrArg (2 * ·) ha⟩'
other_proof='    obtain ⟨a, ha⟩ := e.h i
    exact ⟨2 * a, ha ▸ rfl⟩'

project "@[expose]" "$obtain" "@[expose]" "$obtain"
run
expect "the same definition, taken apart with obtain, exits 0" "$code" 0
shows "it says the constants are identical" "PASS: the"

project "@[expose]" "$pattern" "@[expose]" "$pattern"
run
expect "a pattern in have, inside by, exits 1" "$code" 1
shows "the helper is named" "  dbl._proof_"
shows "so is the private matcher" "  refers to  _private.Challenge.0.dbl.match_1"
shows "the advice names obtain" "obtain ⟨a, ha⟩ := h"
lacks "the advice for a missing attribute is not given" "@[expose]"

project "@[expose]" "$term_pattern" "@[expose]" "$term_pattern"
run
expect "a pattern in a term-mode let, inside by, exits 1" "$code" 1
shows "the private matcher is named again" "  refers to  _private.Challenge.0.dbl.match_1"

project "@[expose]" "$obtain" "@[expose]" "$other_proof"
run
expect "the same statement with another proof term exits 1" "$code" 1
shows "the helper whose proof differs is listed" "  theorem dbl._proof_"
lacks "the definition itself is not listed" "  def dbl"

project "" "$obtain" "" "$obtain"
run
expect "a definition that is not exposed exits 1" "$code" 1
shows "the definition is named with its private helper" "  dbl  refers to  _private.Challenge.0.dbl._proof_"
shows "the advice names the attribute" "@[expose]"

# A constant reached only through the proof inside a restated definition. Comparator follows
# the proof term of a helper to what it uses; the check has to as well.
via_aux='    exact ⟨aux (e.f i), aux_spec (e.f i)⟩'
aux_decls() {
  cat <<EOF
@[expose] def aux (n : Nat) : Nat := $1

theorem aux_spec (n : Nat) : 2 * n = 2 * aux n := by
  simp [aux]
EOF
}
project "@[expose]" "$via_aux" "@[expose]" "$via_aux" "$(aux_decls 'n')" "$(aux_decls 'n')"
run
expect "a definition used only inside a helper's proof, the same in both, exits 0" "$code" 0

project "@[expose]" "$via_aux" "@[expose]" "$via_aux" "$(aux_decls 'n')" "$(aux_decls 'n + 0')"
run
expect "the same with another body in the Solution exits 1" "$code" 1
shows "the definition behind the proof is listed" "  def aux: value"
lacks "the helper that uses it is not listed" "dbl._proof_"

# The original fault one step further in: a public theorem, used only inside the helper's
# proof, that takes its hypothesis apart with a pattern. The source is the same in both files.
via_thm='    exact halves (e.h i)'
halves='theorem halves {x : Nat} (h : ∃ a, x = 2 * a) : ∃ a, 2 * x = 2 * a := by
  have ⟨a, ha⟩ := h
  exact ⟨2 * a, congrArg (2 * ·) ha⟩'
project "@[expose]" "$via_thm" "@[expose]" "$via_thm" "$halves" "$halves"
run
expect "a pattern in a theorem used only inside a helper's proof exits 1" "$code" 1
shows "that theorem is listed, with its proof term" "  theorem halves: proof term"
shows "and its private matcher is named" "  halves  refers to  _private.Challenge.0.halves.match_1"

# Two proofs that differ only in the name of a bound variable are the same term.
renamed='    intro j
    obtain ⟨a, ha⟩ := e.h j
    exact ⟨2 * a, congrArg (2 * ·) ha⟩'
defs_no_intro() { defs "$1" "$2" | grep -v '^    intro i$'; }
{ defs "@[expose]" "$obtain"; printf '\n%s\n' "$statement"; } > "$p/Challenge.lean"
defs_no_intro "@[expose]" "$renamed" > "$p/P/Defs.lean"
run
expect "a proof with a bound variable renamed exits 0" "$code" 0
shows "it says the constants are identical" "PASS: the"

# Two proofs that differ only far inside a large term. Printed with Lean's default limit both
# stop at the same place and read alike; the exported terms differ.
large() {
  cat <<EOF
    refine ⟨e.f i, ?_⟩
    refine Eq.trans (b := 2 * e.f i) ?_ ($1)
    iterate 10 (all_goals refine Eq.trans (b := 2 * e.f i) ?_ ?_)
    all_goals rfl
EOF
}
project "@[expose]" "$(large 'Eq.refl _')" "@[expose]" "$(large 'Eq.trans (Eq.refl _) (Eq.refl _)')"
run
expect "a proof that differs past where printing stops exits 1" "$code" 1
shows "the helper is listed, with its proof term" "  theorem dbl._proof_1: proof term"
shows "the printed forms are said to be the same" "the printed forms are the same"

# A declared hole must be sorried in Challenge. Use the same index in the
# function and its proof so neither relies on reducing the hole's body.
hole_used() {
  sed -i.bak 's/e\.f i/e.f (i + hole - hole)/g; s/e\.h i/e.h (i + hole - hole)/g' "$1" && rm -f "$1.bak"
}
project "@[expose]" "$obtain" "@[expose]" "$obtain" '@[expose] def hole : Nat := 0' '@[expose] def hole : Nat := 7'
hole_used "$p/Challenge.lean"
hole_used "$p/P/Defs.lean"
run
expect "different bodies for an ordinary definition exit 1" "$code" 1
shows "it is listed, with its value" "  def hole: value"

sed -i.bak 's/"definition_names": \[\]/"definition_names": ["hole"]/' "$p/comparator.json" && rm -f "$p/comparator.json.bak"
run
expect "a concrete Challenge definition listed as a hole exits 1" "$code" 1
shows "Comparator names the unsorried hole" "Challenge definition is not sorried: 'hole'"

sed -i.bak 's/def hole : Nat := 0/def hole : Nat := sorry/' "$p/Challenge.lean" && rm -f "$p/Challenge.lean.bak"
run
expect "a sorried Challenge definition filled in the Solution exits 0" "$code" 0
shows "the filled hole passes comparison" "PASS: the"
sed -i.bak 's/"definition_names": \["hole"\]/"definition_names": []/' "$p/comparator.json" && rm -f "$p/comparator.json.bak"

# A theorem that comparator.json names and the Solution does not declare.
project "@[expose]" "$obtain" "@[expose]" "$obtain"
printf 'module\n\npublic import P.Defs\n\npublic section\n\ntheorem other_result : True := trivial\n' > "$p/Solution.lean"
run
expect "a named theorem that the Solution lacks exits 1" "$code" 1
shows "it says which name and which module" "comparator.json names main_result, and Solution has no such constant."
lacks "it does not list the constants that went with it" "not in the Solution's export"

# From here on the two modules stand alone, with a proved Solution.
# $1 = lines before the theorem, $2 = its name, $3 = the statement in the Challenge,
# $4 = the statement in the Solution, $5 = the Solution's proof.
standalone() {
  printf 'module\n\npublic section\n\n%s\n\ntheorem %s : %s := by\n  sorry\n' "$1" "$2" "$3" > "$p/Challenge.lean"
  printf 'module\n\npublic section\n\n%s\n\ntheorem %s : %s := by\n  %s\n' "$1" "$2" "$4" "$5" > "$p/Solution.lean"
}

# A notation of the project's that is also a word this script's own Lean uses. The comparison
# reads the exports and imports nothing of the project's, so it cannot be affected.
standalone 'notation "seen" => True' main_result seen seen trivial
run
expect "a project notation named like a local of the script exits 0" "$code" 0
shows "it passes" "PASS: the"

# The same with a real difference. The list of what differs is made from the exports. The
# printed forms need the project's modules imported, where the notation stops Lean: the
# verdict stands and the script says what it could not make.
holes_decls() {
  cat <<EOF
notation "holes" => True

@[expose] def k : Nat := $1
EOF
}
standalone "$(holes_decls 1)" main_result 'holes ∧ k = k' 'holes ∧ k = k' 'exact ⟨trivial, rfl⟩'
sed -i.bak 's/def k : Nat := 1/def k : Nat := 2/' "$p/Solution.lean" && rm -f "$p/Solution.lean.bak"
run
expect "a real difference beside such a notation exits 1" "$code" 1
shows "the definition that differs is listed" "  def k: value"
shows "it says the printed forms could not be made" "Their printed forms could not be made"
shows "the verdict is given" "FAIL: Challenge and Solution differ."

# A quoted name with a line break in it is a legal Lean name. JSON writes the break as \n.
broken_name='«line
break»'
cat > "$p/comparator.json" <<'EOF'
{
  "challenge_module": "Challenge",
  "solution_module": "Solution",
  "theorem_names": ["«line\nbreak»"],
  "definition_names": [],
  "permitted_axioms": ["propext", "Quot.sound", "Classical.choice"]
}
EOF
standalone '' "$broken_name" True True trivial
run
expect "a theorem whose name holds a line break exits 0" "$code" 0
shows "it passes" "PASS: the"

standalone '' "$broken_name" True 'True ∧ True' 'exact ⟨trivial, trivial⟩'
run
expect "the same theorem with another statement in the Solution exits 1" "$code" 1
shows "it is listed under its whole name" "  theorem $broken_name: type"
shows "the verdict is given" "FAIL: Challenge and Solution differ."

echo
if [ "$failures" -eq 0 ]; then echo "all passed"; else echo "$failures failed"; exit 1; fi
