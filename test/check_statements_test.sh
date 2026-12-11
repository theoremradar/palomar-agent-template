#!/usr/bin/env bash
set -uo pipefail

# Tests for scripts/check-statements.sh, on a throwaway Lake project that needs no Mathlib.
# Unlike the other script tests this one runs Lean itself: it needs `lake`, and the
# toolchain named in lean-toolchain. Each case builds three small modules.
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

# One restated definition with a proof inside it. $1 = attribute, $2 = the proof's lines.
defs() {
  cat <<EOF
module

public section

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
# $1, $2: attribute and proof in Challenge.lean; $3, $4: the same in P/Defs.lean.
project() {
  { defs "$1" "$2"; printf '\n%s\n' "$statement"; } > "$p/Challenge.lean"
  defs "$3" "$4" > "$p/P/Defs.lean"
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

echo
if [ "$failures" -eq 0 ]; then echo "all passed"; else echo "$failures failed"; exit 1; fi
