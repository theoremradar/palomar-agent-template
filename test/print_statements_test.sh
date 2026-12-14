#!/usr/bin/env bash
set -uo pipefail

# Tests for scripts/print-statements.sh, on a throwaway Lake project that needs no Mathlib.
# Unlike most of the script tests this one runs Lean itself: it needs `lake`, and the
# toolchain named in lean-toolchain.
# Usage: test/print_statements_test.sh

root="$(cd "$(dirname "$0")/.." && pwd)"
if ! command -v lake >/dev/null 2>&1; then
  echo "error: this test runs Lean; lake was not found" >&2
  exit 1
fi
work=$(mktemp -d "${TMPDIR:-/tmp}/print-statements-test.XXXXXX")
trap 'rm -rf "$work"' EXIT

failures=0
ok() { echo "ok    $1"; }
bad() { echo "FAIL  $1"; failures=$((failures + 1)); }
expect() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (got '$2', wanted '$3')"; fi; }
shows() { case "$out" in *"$2"*) ok "$1" ;; *) bad "$1 (output lacks '$2')" ;; esac; }
lacks() { case "$out" in *"$2"*) bad "$1 (output has '$2')" ;; *) ok "$1" ;; esac; }

p="$work/p"
mkdir -p "$p/scripts"
cp "$root/scripts/print-statements.sh" "$p/scripts/print-statements.sh"
cp "$root/lean-toolchain" "$p/lean-toolchain"
cat > "$p/lakefile.toml" <<'EOF'
name = "p"
defaultTargets = ["Challenge"]

[[lean_lib]]
name = "Challenge"

[[lean_lib]]
name = "Mathlib"

[[lean_lib]]
name = "Other"
EOF
# A stand-in for Mathlib, with its names and under its name: the printer says what a name means
# only where Lean's libraries or Mathlib declare it.
cat > "$p/Mathlib.lean" <<'EOF'
module

public section

-- Mathlib's own name for `sInf`: a field of its class.
class InfSet (α : Type) where
  sInf : (α → Prop) → α

instance : InfSet Nat := ⟨fun _ => 0⟩

instance : InfSet Bool := ⟨fun _ => false⟩

-- Mathlib's name for the extended nonnegative reals, where 1 / 0 is infinity and not 0.
structure ENNReal where
  v : Nat

instance : HDiv ENNReal ENNReal ENNReal := ⟨fun a _ => a⟩

instance : Inv ENNReal := ⟨fun a => a⟩
EOF
comparator() {
  cat > "$p/comparator.json" <<EOF
{
  "challenge_module": "Challenge",
  "solution_module": "Solution",
  "theorem_names": [$1],
  "definition_names": [],
  "permitted_axioms": ["propext", "Quot.sound", "Classical.choice"]
}
EOF
}
run() { out=$(cd "$p" && ./scripts/print-statements.sh 2>&1); status=$?; }

# 1. Definitions and theorems, in the order of the file, with what the source does not show.
comparator '"Toy.main_result", "Toy.second", "Toy.«a.b»"'
cat > "$p/Challenge.lean" <<'EOF'
module

public import Mathlib

public section

-- A division between two types, whose zero divisor is not the numerator's type's business.
structure Q where
  n : Nat

instance : HDiv Q (Fin 2) Q := ⟨fun a b => ⟨a.n / b.val⟩⟩

-- The printer's helpers live in a namespace of this name unless the Challenge uses it.
def PalomarPrintStatements.remarks : Nat := 2

namespace Toy

structure Ev where
  f : Nat → Nat
  h : ∀ i, ∃ a, f i = 2 * a

@[expose] def half (n : Nat) : Nat := n / 2

@[expose] def finHalf (x : Fin 2) : Fin 2 := x / 2

@[expose] def dbl (e : Ev) : Ev where
  f := fun i => 2 * e.f i
  h := by intro i; exact ⟨e.f i, rfl⟩

def hidden (n : Nat) : Nat := n + 1

-- The printer has helpers of its own called `remarks` and `conventions`: these must not clash.
def remarks : Nat := 0

def conventions : Nat := 1

@[expose] def mixedDiv (x : Q) : Q := x / (2 : Fin 2)

-- The type is `Nat`, written as an application.
@[expose] def betaSub (f : (i : Nat) → (fun _ : Nat => Nat) i) (i : Nat) : Nat := f i - 2

@[expose] def betaDiv (f : (i : Nat) → (fun _ : Nat => Nat) i) (i : Nat) : Nat := f i / 2

-- A numeral that a local instance makes 0.
@[expose] def localTwo (m : Nat) : Nat := letI : OfNat Nat 2 := ⟨0⟩; m / 2

@[expose] def eDiv (x y : ENNReal) : ENNReal := x / y

@[expose] def eInv (x : ENNReal) : ENNReal := x⁻¹

-- An instance that is taken, not written: nothing in the term says it is not the library's.
theorem someTwo : Nonempty (OfNat Nat 2) := ⟨⟨0⟩⟩

@[expose] noncomputable def chosenTwo (k : Nat) : Nat :=
  k / @OfNat.ofNat Nat (nat_lit 2) (Classical.choice someTwo)

-- A division of its own, under the usual sign.
@[expose] def ownDiv (x : Nat) : Nat := letI : HDiv Nat Nat Nat := ⟨fun a _ => a⟩; x / 0

def answer : Nat := 42

theorem «a.b» : True := trivial

theorem dummy : True := trivial

-- A name that reads as one of Lean's generated ones.
theorem eq_1 : True := trivial

theorem main_result (n k : Nat) (i : Int) : (n - 1) / k ≤ n ∧ half n ≤ n ∧ i.toNat = i.toNat := by
  sorry

theorem second (n : Nat) : n + 2 = 2 + n := by
  sorry

@[expose] def least (p : Nat → Prop) : Nat := InfSet.sInf p

@[expose] def leastBool (p : Bool → Prop) : Bool := InfSet.sInf p

end Toy
EOF
run
expect "a Challenge that builds is printed" "$status" "0"
shows "the header says what the file is" "Elaborated statements of Challenge"
shows "a compared theorem is marked as one" "== theorem Toy.main_result  (compared theorem)"
shows "names are printed from the theorems' namespace" "half n ≤ n"
shows "a numeral carries its type" "(1 : Nat)"
shows "natural subtraction is marked, with its term" "! natural subtraction stops at 0: n - (1 : Nat)"
shows "natural division by a variable is marked with both conventions" "! natural division rounds down, and n / 0 = 0: (n - (1 : Nat)) / k"
shows "an operation from the list is marked" "! Int.toNat is 0 for a negative integer: i.toNat"
shows "a definition's body is printed and read" "! natural division rounds down: n / (2 : Nat)"
shows "a numeral that can be 0 in its type is marked as a divisor, with no value claimed" "! division by a numeral that can be 0 in this type: find what the type gives for a zero divisor: x / (2 : Fin (2 : Nat))"
shows "division in the extended nonnegative reals is not said to give 0" "! in the extended nonnegative reals a / 0 is infinity for a ≠ 0, and 0 / 0 and a / infinity are 0: x / y"
shows "nor is the inverse there" "! in the extended nonnegative reals the inverse of 0 is infinity, and the inverse of infinity is 0: x⁻¹"
lacks "no value is claimed for a zero divisor in a type the list does not know" "in this type gives 0"
shows "a division between different types is marked" "! division between different types"
shows "a type written as an application is read as the type it is" "! natural subtraction stops at 0: f i - "
block=$(printf '%s\n' "$out" | awk '/^== def Toy.betaDiv/{f=1;next} f&&/^$/{exit} f')
case "$block" in *"! natural division rounds down: "*) ok "and so is its division" ;; *) bad "and so is its division (block: $block)" ;; esac
block=$(printf '%s\n' "$out" | awk '/^== def Toy.localTwo/{f=1;next} f&&/^$/{exit} f')
case "$block" in *"rounds down, and n / 0 = 0"*) ok "a numeral with a local instance is not taken as its number" ;; *) bad "a numeral with a local instance is not taken as its number (block: $block)" ;; esac
block=$(printf '%s\n' "$out" | awk '/^== def Toy.chosenTwo/{f=1;next} f&&/^$/{exit} f')
case "$block" in *"rounds down, and n / 0 = 0"*) ok "nor is one whose instance is taken by choice" ;; *) bad "nor is one whose instance is taken by choice (block: $block)" ;; esac
block=$(printf '%s\n' "$out" | awk '/^== def Toy.ownDiv/{f=1;next} f&&/^$/{exit} f')
case "$block" in *"! division with an instance that is not the libraries' own"*) ok "a division with an instance of its own is marked as one" ;; *) bad "a division with an instance of its own is marked as one (block: $block)" ;; esac
case "$block" in *"rounds down"*) bad "and is not said to round down" ;; *) ok "and is not said to round down" ;; esac
shows "a theorem whose name reads as a generated one is still listed" "NOT COMPARED Toy.eq_1"
lacks "a generated helper is not listed as left out" "NOT COMPARED Toy.dbl"
shows "a name with a dot inside one part is printed" "== theorem Toy.«a.b»  (compared theorem)"
shows "a theorem the comparator does not name is said" "NOT COMPARED Toy.dummy"
lacks "a compared theorem is not listed as left out" "NOT COMPARED Toy.second"
lacks "division by a numeral other than 0 does not claim n / 0" "rounds down, and n / 0 = 0: n / (2 : Nat)"
shows "a definition without @[expose] is printed with what an importer sees" "Toy.hidden"
shows "an infimum is marked under the name its class gives it" "! sInf in this type is 0 for the empty set"
block=$(printf '%s\n' "$out" | awk '/^== def Toy.leastBool/{f=1;next} f&&/^$/{exit} f')
case "$block" in *"!"*) bad "an infimum in a type with no such convention has no mark" ;; *) ok "an infimum in a type with no such convention has no mark" ;; esac
lacks "a generated helper is not listed" "_proof_"
shows "the count is given" "declarations,"
first=$(printf '%s\n' "$out" | grep -n '^== ' | grep -n 'Toy.half' | cut -d: -f1)
second=$(printf '%s\n' "$out" | grep -n '^== ' | grep -n 'Toy.main_result' | cut -d: -f1)
if [ -n "$first" ] && [ -n "$second" ] && [ "$first" -lt "$second" ]; then ok "declarations keep the order of the file"; else bad "declarations keep the order of the file (half at '$first', main_result at '$second')"; fi
block=$(printf '%s\n' "$out" | awk '/^== theorem Toy.second/{f=1;next} f&&/^$/{exit} f')
case "$block" in *"!"*) bad "a statement with none of the listed operations has no mark" ;; *) ok "a statement with none of the listed operations has no mark" ;; esac

# 2. A name in comparator.json that the Challenge does not declare is reported, not skipped.
comparator '"Toy.main_result", "Toy.absent", "Absent.thm", "Toy.answer"'
run
expect "a missing compared theorem does not stop the printing" "$status" "0"
shows "a missing compared theorem is named" "MISSING Toy.absent"
shows "and so is one whose namespace does not exist" "MISSING Absent.thm"
shows "a definition named as a compared theorem is said" "NOT A THEOREM Toy.answer"
shows "and is not labelled as one" "== def Toy.answer  (in theorem_names, and not a theorem)"
shows "a definition named like one of the printer's helpers is printed" "== def Toy.remarks"

# 3. A Challenge that does not build is an error, with Lean's message.
comparator '"Toy.main_result"'
printf 'module\n\npublic section\n\ntheorem main_result : (1 : Nat) = := by sorry\n' > "$p/Challenge.lean"
run
expect "a Challenge that does not build exits 1" "$status" "1"
shows "the failure says what happened" "does not build"

# 4. A Challenge may name its namespaces as Lean names its own. The printer's code means Lean's.
comparator '"Meta.main", "Elab.remarks"'
cat > "$p/Challenge.lean" <<'EOF'
module

public section

namespace Meta
def transform (n : Nat) : Nat := n - 1
def typeOf (n : Nat) : Nat := n / 2
theorem main (n : Nat) : transform n ≤ n := Nat.sub_le n 1
end Meta

namespace Elab
theorem remarks (n : Nat) : Meta.typeOf n ≤ n := Nat.div_le_self n 2
end Elab
EOF
run
expect "a Challenge with namespaces Meta and Elab of its own is printed" "$status" "0"
shows "and its theorems are read" "== theorem Meta.main  (compared theorem)"
shows "with the operations inside its definitions" "! natural subtraction stops at 0: n - (1 : Nat)"

# 5. A module that is not a library's can declare a library's names with a meaning of its own.
# Nothing is then said about what they compute.
cat > "$p/Other.lean" <<'EOF'
module

public section

class InfSet (α : Type) where
  sInf : (α → Prop) → α

instance : InfSet Nat := ⟨fun _ => 7⟩

structure ENNReal where
  v : Nat

instance : HDiv ENNReal ENNReal ENNReal := ⟨fun a _ => a⟩

instance : Inv ENNReal := ⟨fun a => a⟩

def Real.sqrt (n : Nat) : Nat := n
EOF
comparator '"Toy.main_result"'
cat > "$p/Challenge.lean" <<'EOF'
module

public import Other

public section

namespace Toy
@[expose] def eDiv (x y : ENNReal) : ENNReal := x / y
@[expose] def eInv (x : ENNReal) : ENNReal := x⁻¹
@[expose] def least (p : Nat → Prop) : Nat := InfSet.sInf p
@[expose] def root (n : Nat) : Nat := Real.sqrt n
theorem main_result : (1 : Nat) = 1 := rfl
end Toy
EOF
run
expect "a Challenge that imports such a module is printed" "$status" "0"
lacks "its ENNReal is not given Mathlib's conventions" "extended nonnegative reals"
shows "its division is said to be another module's" "! division with an instance that is not the libraries' own"
shows "and its inverse" "! an inverse with an instance that is not the libraries' own"
lacks "its sInf is not said to be 0 on the empty set" "is 0 for the empty set"
shows "its sInf is named as declared outside the libraries" "! InfSet.sInf is declared outside Lean's libraries and Mathlib here"
lacks "its Real.sqrt is not given Mathlib's convention" "Real.sqrt is 0 for a negative argument"
shows "and is named the same way" "! Real.sqrt is declared outside Lean's libraries and Mathlib here"

echo
if [ "$failures" -eq 0 ]; then
  echo "all passed"
else
  echo "$failures failed"
  exit 1
fi
