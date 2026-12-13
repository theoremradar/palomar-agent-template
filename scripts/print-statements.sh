#!/usr/bin/env bash
set -euo pipefail

# Prints the Challenge as Lean reads it, for the Statement Audit (macOS and Linux).
#
# A statement is audited by reading its source, and the source does not show
# everything: which type a numeral or a `/` lives in, where a coercion sits, what
# a notation unfolds to. `n / 2` rounds down when `n : ℕ`, and nothing in the
# text says so. This script prints, for every definition and theorem the
# Challenge module declares, in the order of the file:
#   1. its type as elaborated, with the type written on every coercion and
#      numeral, and a definition's body;
#   2. under it, each operation from a fixed list whose value on some input is a
#      convention and not the mathematics: natural subtraction and division,
#      division by a term that can be 0, `Real.sqrt` of a negative number, the
#      infimum of an empty set of reals, an index that is infinite, and so on.
#      A definition from a library is not opened: a convention inside one is
#      marked only if that definition is itself on the list.
#
# The list is an aid, not a check: an operation that is not on it can still be a
# trap, and a listed one is harmless wherever a hypothesis rules the bad input
# out. This script never fails a statement. It exits 0 when it could print, and 1
# when Lean could not read the Challenge.
#
# Usage: ./scripts/print-statements.sh > .swarm/statements-elaborated.txt

root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"

if [ ! -f "comparator.json" ]; then
  echo "error: comparator.json not found" >&2
  exit 1
fi

challenge_mod=$(python3 -c 'import json; print(json.load(open("comparator.json"))["challenge_module"])')

tmpdir=$(mktemp -d "${TMPDIR:-/tmp}/print-statements.XXXXXX")
trap 'rm -rf "$tmpdir"' EXIT

echo "==> Building $challenge_mod" >&2
if ! lake build "$challenge_mod" > "$tmpdir/build.txt" 2>&1; then
  cat "$tmpdir/build.txt" >&2
  echo "FAIL: $challenge_mod does not build (see above), so there is nothing to print." >&2
  exit 1
fi

{
  # The module to read, the compared names, and the namespaces to print names from.
  python3 - "$challenge_mod" <<'PY'
import json, sys

mod = sys.argv[1]
cfg = json.load(open("comparator.json"))
theorems = cfg.get("theorem_names", [])
holes = cfg.get("definition_names", [])


def names(xs):
    return "[" + ", ".join("`" + x for x in xs) + "]"


print("import Lean")
print(f"import {mod}")
print("open Lean Elab Command Meta")
# Everything here lives in a namespace of its own, so that a name in the Challenge cannot clash with
# a helper. The compared names' namespaces are opened inside the command, and only those that exist.
print("namespace PalomarPrintStatements")
spaces = sorted({n.rsplit(".", 1)[0] for n in theorems + holes if "." in n})
print(f"def comparedNamespaces : List Name := {names(spaces)}")
print(f"def challengeModule : Name := `{mod}")
print(f"def comparedTheorems : List Name := {names(theorems)}")
print(f"def definitionHoles : List Name := {names(holes)}")
PY
  cat <<'LEAN'
set_option pp.coercions.types true
set_option pp.numericTypes true
set_option pp.funBinderTypes true
set_option maxRecDepth 100000

/-- A numeral other than 0, possibly under a cast. -/
partial def isNonzeroNumeral (e : Expr) : Bool :=
  let e := e.consumeMData
  if e.isAppOfArity ``OfNat.ofNat 3 then
    match (e.getArg! 1).consumeMData with
    | .lit (.natVal n) => n != 0
    | _ => false
  else if e.isAppOfArity `Nat.cast 3 || e.isAppOfArity `Int.cast 3 then isNonzeroNumeral e.appArg!
  else match e with
    | .lit (.natVal n) => n != 0
    | _ => false

/-- A numeral other than 0, or a quotient of two, as in `7 / 3`. -/
def isPositiveLiteral (e : Expr) : Bool :=
  let e := e.consumeMData
  isNonzeroNumeral e ||
    (e.isAppOfArity ``HDiv.hDiv 6 && isNonzeroNumeral (e.getArg! 4) && isNonzeroNumeral (e.getArg! 5))

/-- Operations whose value on some input is a convention. Names are written as plain names, so
that a project without Mathlib reads this file too. -/
def conventions : List (Name × String) := [
  (`Real.sqrt, "Real.sqrt is 0 for a negative argument"),
  (`Real.log, "Real.log 0 = 0, and Real.log x = Real.log |x| for a negative x"),
  (`Real.rpow, "a real power of a negative base is not the real-valued power"),
  (`Inv.inv, "the inverse of 0 is 0"),
  (`Metric.infDist, "Metric.infDist is 0 when the set is empty"),
  (`Metric.diam, "Metric.diam is 0 when the set is unbounded"),
  (`Nat.floor, "the natural floor is 0 for a negative argument"),
  (`Nat.ceil, "the natural ceiling is 0 for a negative argument"),
  (`Int.toNat, "Int.toNat is 0 for a negative integer"),
  (`Int.natAbs, "Int.natAbs drops the sign"),
  (`Nat.pred, "Nat.pred 0 = 0"),
  (`Nat.sub, "natural subtraction stops at 0"),
  (`Nat.div, "natural division rounds down, and n / 0 = 0"),
  (`ENNReal.toReal, "ENNReal.toReal sends infinity to 0"),
  (`ENNReal.toNNReal, "ENNReal.toNNReal sends infinity to 0"),
  (`ENat.toNat, "ENat.toNat sends infinity to 0"),
  (`EReal.toReal, "EReal.toReal sends both infinities to 0"),
  (`Nat.card, "Nat.card is 0 for an infinite type"),
  (`Set.ncard, "Set.ncard is 0 for an infinite set"),
  (`Subgroup.index, "the index is 0 when it is infinite"),
  (`AddSubgroup.index, "the index is 0 when it is infinite"),
  (`Subgroup.relIndex, "the relative index is 0 when it is infinite"),
  (`AddSubgroup.relIndex, "the relative index is 0 when it is infinite"),
  (`Module.finrank, "Module.finrank is 0 when there is no finite basis"),
  (`ZLattice.covolume, "ZLattice.covolume is the real part of an extended real: 0 when the covolume is infinite"),
  (`deriv, "deriv is 0 where the function is not differentiable"),
  (`fderiv, "fderiv is 0 where the function is not differentiable"),
  (`tsum, "tsum is 0 when the series is not summable"),
  (`MeasureTheory.integral, "the integral is 0 when the function is not integrable"),
  (`Classical.choose, "Classical.choose names a witness and says nothing about which one"),
  (`Classical.epsilon, "Classical.epsilon is an arbitrary element when nothing satisfies the predicate")]

/-- `sInf` and `sSup` are fields of their classes, so those are their names; `iInf` and `iSup` are
definitions. Each with the name it is written by. -/
def conditionalLattice : List (Name × String) :=
  [(`InfSet.sInf, "sInf"), (`SupSet.sSup, "sSup"), (`iInf, "iInf"), (`iSup, "iSup")]

/-- What to say about this application, if it is one of the listed operations. -/
def remarkOf (e : Expr) : Option String :=
  let args := e.getAppArgs
  match e.getAppFn.constName? with
  | none => none
  | some n =>
    if n == ``HDiv.hDiv && args.size == 6 then
      let zero := if isNonzeroNumeral args[5]! then "" else ", and n / 0 = 0"
      if args[0]!.isConstOf ``Nat then some s!"natural division rounds down{zero}"
      else if args[0]!.isConstOf ``Int then some s!"integer division rounds{zero}"
      else if isNonzeroNumeral args[5]! then
        -- A numeral other than 0 is not 0 in these types. In another it can be: `(2 : Fin 2)` is 0.
        -- The type can be written as `(fun _ => ℝ) i`, as for a coordinate of a function space.
        if [`Real, `Rat, `Complex, `NNReal, `ENNReal, `EReal, `NNRat].any (args[0]!.headBeta.isConstOf ·) then none
        else some "division by a numeral that can be 0 in this type gives 0"
      else some "division by a term that can be 0 gives 0"
    else if n == ``HSub.hSub && args.size == 6 && args[0]!.isConstOf ``Nat then
      some "natural subtraction stops at 0"
    else if let some (_, written) := conditionalLattice.find? (·.1 == n) then
      if args.size ≥ 1 && (args[0]!.isConstOf `Real || args[0]!.isConstOf ``Nat || args[0]!.isConstOf ``Int) then
        some s!"{written} in this type is 0 for the empty set, and for a set with no bound on that side"
      else none
    else if n == `ZMod && args.size == 1 && !isNonzeroNumeral args[0]! then
      some "ZMod 0 is the integers"
    else if (n == `Real.sqrt || n == `Real.log) && args.size == 1 && isPositiveLiteral args[0]! then
      none
    else (conventions.find? (·.1 == n)).map (·.2)

/-- The listed operations inside `e`, each once, with the subterm that uses it. -/
def remarks (e : Expr) : MetaM (Array String) := do
  let out ← IO.mkRef (#[] : Array String)
  discard <| Meta.transform e (pre := fun sub => do
    if sub.isApp then
      if let some r := remarkOf sub then
        let line := s!"{r}: {(← ppExpr sub).pretty 100000}"
        unless (← out.get).contains line do out.modify (·.push line)
    return .continue)
  out.get

#eval show CommandElabM Unit from do
  let env ← getEnv
  let some idx := env.getModuleIdx? challengeModule
    | throwError "module {challengeModule} not found"
  -- Names are printed as from inside the compared theorems' namespaces.
  for ns in comparedNamespaces do
    if env.isNamespace ns then
      modifyScope fun s => { s with openDecls := OpenDecl.simple ns [] :: s.openDecls }
  -- The module's constants come in no useful order: sort them by where the file declares them.
  let mut found : Array (Nat × Name) := #[]
  for n in env.header.moduleData[idx.toNat]!.constNames do
    if n.isInternalDetail then continue
    let line := match ← findDeclarationRanges? n with
      | some r => r.range.pos.line
      | none => 1000000000
    found := found.push (line, n)
  let ordered := found.qsort fun a b => a.1 < b.1 || (a.1 == b.1 && Name.lt a.2 b.2)
  let mut printed : Array Name := #[]
  let mut marked := 0
  for (_, n) in ordered do
    let some ci := env.find? n | continue
    let (kind, val?) := match ci with
      | .thmInfo _ => ("theorem", none)
      | .defnInfo v => ("def", some v.value)
      | .opaqueInfo v => ("opaque", some v.value)
      | .axiomInfo _ => ("axiom", none)
      | .inductInfo _ => ("inductive", none)
      | .ctorInfo _ => ("constructor", none)
      | _ => ("", none)
    if kind == "" then continue
    printed := printed.push n
    let compared := if comparedTheorems.contains n then "  (compared theorem)"
      else if definitionHoles.contains n then "  (definition hole: only its type is compared)" else ""
    IO.println s!"== {kind} {n}{compared}"
    IO.println ((← liftTermElabM (ppExpr ci.type)).pretty 100)
    let mut rs ← liftTermElabM (remarks ci.type)
    if kind == "axiom" then
      IO.println "   (an importer sees no body: this is an `axiom`, or a definition without `@[expose]`)"
    if let some v := val? then
      IO.println ":="
      IO.println ((← liftTermElabM (ppExpr v)).pretty 100)
      for r in (← liftTermElabM (remarks v)) do
        unless rs.contains r do rs := rs.push r
    for r in rs do IO.println s!"  ! {r}"
    marked := marked + rs.size
    IO.println ""
  for n in comparedTheorems ++ definitionHoles do
    unless printed.contains n do
      IO.println s!"MISSING {n}: comparator.json names it and {challengeModule} does not declare it"
  IO.println s!"-- {printed.size} declarations, {marked} marked operations."

end PalomarPrintStatements
LEAN
} > "$tmpdir/print.lean"

cat <<EOF
Elaborated statements of $challenge_mod, written by scripts/print-statements.sh for the Statement Audit.

This is what Lean reads. Every coercion and every numeral carries its type, and notation is
unfolded as far as Lean prints it. Where this differs from how the source reads, this is right.

A line that starts with "!" names an operation whose value on some input is a convention and not
the mathematics, with the term that uses it. For each one, find the hypothesis that rules the
bad input out, or say what the statement means on that input. The list is an aid, not a check:
it knows a fixed set of operations, and one that is not on it can still be a trap.

EOF

if ! lake env lean --stdin < "$tmpdir/print.lean" > "$tmpdir/out.txt" 2>&1; then
  cat "$tmpdir/out.txt" >&2
  echo "FAIL: Lean reported an error while reading $challenge_mod (see above)." >&2
  exit 1
fi
cat "$tmpdir/out.txt"
