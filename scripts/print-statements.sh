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
# when it could not run: `comparator.json` is missing, or Lean could not read the Challenge.
#
# Usage: ./scripts/print-statements.sh > .swarm/statements-elaborated.txt

root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"

if [ ! -f "comparator.json" ]; then
  echo "error: comparator.json not found" >&2
  exit 1
fi

challenge_mod=$(python3 -c 'import json; print(json.load(open("comparator.json"))["challenge_module"])')

# The printer's own definitions go in a namespace the Challenge does not mention.
helper_ns=PalomarPrintStatements
challenge_src="${challenge_mod//.//}.lean"
while [ -f "$challenge_src" ] && grep -q "$helper_ns" "$challenge_src"; do
  helper_ns="${helper_ns}X"
done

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
  python3 - "$challenge_mod" "$helper_ns" <<'PY'
import json, sys

mod, helper_ns = sys.argv[1], sys.argv[2]
cfg = json.load(open("comparator.json"))
theorems = cfg.get("theorem_names", [])
holes = cfg.get("definition_names", [])


def names(xs):
    return "[" + ", ".join("`" + x for x in xs) + "]"


print("import Lean")
print(f"import {mod}")
# By their full names: a Challenge may have a namespace `Meta` or `Elab` of its own.
print("open Lean Lean.Elab Lean.Elab.Command Lean.Meta")
# Everything here lives in a namespace of its own, so that a name in the Challenge cannot clash with
# a helper. The compared names' namespaces are opened inside the command, and only those that exist.
print(f"namespace {helper_ns}")
print(f"def challengeModule : Name := `{mod}")
print(f"def comparedTheorems : List Name := {names(theorems)}")
print(f"def definitionHoles : List Name := {names(holes)}")
PY
  # Lean splits a name into its parts: `Toy.«a.b»` is in `Toy`, which splitting the text at dots gets wrong.
  cat <<'LEAN'
def comparedNamespaces : List Name :=
  ((comparedTheorems ++ definitionHoles).map (·.getPrefix)).eraseDups.filter (· != .anonymous)
LEAN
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

/-- The libraries whose names this file knows the meaning of. A module of the project, or of
another package, can declare `ENNReal` or `Real.sqrt` with a meaning of its own: where a name
comes from says whether what is written here about it is true. -/
def libraryRoots : List Name := [`Init, `Std, `Lean, `Batteries, `Mathlib]

/-- Whether a constant is declared in a module of those libraries. -/
def declaredInLibraries (env : Environment) (c : Name) : Bool :=
  match env.getModuleIdxFor? c with
  | some idx => libraryRoots.contains (env.header.moduleNames[idx.toNat]!).getRoot
  | none => false

/-- Whether a type is the libraries' type of that name. -/
def isLibraryType (t : Expr) (name : Name) : MetaM Bool :=
  return t.isConstOf name && declaredInLibraries (← getEnv) name

/-- What is said of a listed name that another module declares: nothing about its value. -/
def otherModule (n : Name) : String :=
  s!"{n} is declared outside Lean's libraries and Mathlib here: read what it computes"

/-- Whether a term is built from the libraries alone: no local variable, and nothing the Challenge
declares apart from proofs. A proof carries no value, and Lean files the proof that `2` is at least
two under the Challenge's name. -/
def isLibraryTerm (e : Expr) : MetaM Bool := do
  let e ← Core.betaReduce (← instantiateMVars e)
  if e.hasFVar || e.hasLooseBVars || e.hasMVar then return false
  let env ← getEnv
  return e.getUsedConstants.all fun c =>
    match env.find? c with
    | some (.thmInfo _) => true
    | _ => declaredInLibraries env c

/-- Whether an instance is the one Lean finds for its class, and that one is the libraries' own. A
numeral or an operation means what it reads as only then. `letI : OfNat ℚ 2 := ⟨0⟩` makes `2` zero,
and so can an instance taken by `Classical.choice`: where the instance comes from does not say
what it is, so it is compared with the one Lean finds. Anything unsure is not canonical. -/
def isCanonicalInstance (inst : Expr) : MetaM Bool := do
  let inst ← Core.betaReduce (← instantiateMVars inst)
  unless ← isLibraryTerm inst do return false
  try
    let type ← Core.betaReduce (← instantiateMVars (← inferType inst))
    let found ← instantiateMVars (← synthInstance type)
    unless ← isLibraryTerm found do return false
    withReducibleAndInstances (isDefEq inst found)
  catch _ => return false

/-- A numeral other than 0 that means its number: every instance in it is canonical. -/
partial def isCanonicalNumeral (e : Expr) : MetaM Bool := do
  let e := e.consumeMData
  if e.isAppOfArity ``OfNat.ofNat 3 then
    match (e.getArg! 1).consumeMData with
    | .lit (.natVal n) => if n == 0 then return false else isCanonicalInstance (e.getArg! 2)
    | _ => return false
  else if e.isAppOfArity `Nat.cast 3 || e.isAppOfArity `Int.cast 3 then
    if ← isCanonicalInstance (e.getArg! 1) then isCanonicalNumeral e.appArg! else return false
  else match e with
    | .lit (.natVal n) => return n != 0
    | _ => return false

/-- Such a numeral, or a quotient of two, as in `7 / 3`. -/
def isCanonicalPositive (e : Expr) : MetaM Bool := do
  let e := e.consumeMData
  if ← isCanonicalNumeral e then return true
  if e.isAppOfArity ``HDiv.hDiv 6 then
    return (← isCanonicalInstance (e.getArg! 3)) && (← isCanonicalNumeral (e.getArg! 4))
      && (← isCanonicalNumeral (e.getArg! 5))
  return false

/-- The type an operation is in, however the source wrote it: `(fun _ => ℕ) i` is `ℕ`. -/
def typeOf (e : Expr) : MetaM Expr := do
  return (← whnfR (← instantiateMVars e)).consumeMData

/-- Types where division and the inverse are a field's (the inverse of 0 is 0), and a numeral other
than 0 is not 0. -/
def fieldLike : List Name := [`Real, `Rat, `Complex, `NNReal, `NNRat, `EReal]

/-- Operations whose value on some input is a convention. Names are written as plain names, so
that a project without Mathlib reads this file too. -/
def conventions : List (Name × String) := [
  (`Real.sqrt, "Real.sqrt is 0 for a negative argument"),
  (`Real.log, "Real.log 0 = 0, and Real.log x = Real.log |x| for a negative x"),
  (`Real.rpow, "a real power of a negative base is not the real-valued power"),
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
def conditionalLattice : List (Name × String × Nat) :=
  [(`InfSet.sInf, "sInf", 1), (`SupSet.sSup, "sSup", 1), (`iInf, "iInf", 2), (`iSup, "iSup", 2)]

/-- What is said of an operation whose instance is not the libraries' own: what it computes is not
known here, so nothing is claimed about it. -/
def ownInstance (what : String) : String :=
  s!"{what} with an instance that is not the libraries' own (a local one, a variable's, one declared here or in a module outside them): read what it computes"

/-- What to say about this application, if it is one of the listed operations. -/
def remarkOf (e : Expr) : MetaM (Option String) := do
  let args := e.getAppArgs
  let some n := e.getAppFn.constName? | return none
  if n == ``HDiv.hDiv && args.size == 6 then
    -- The divisor's type decides what a zero divisor gives, and all three types have to be it.
    let t ← typeOf args[1]!
    if (← typeOf args[0]!) != t || (← typeOf args[2]!) != t then
      return some "division between different types: read its instance for what it computes, and for a zero divisor"
    unless ← isCanonicalInstance args[3]! do return some (ownInstance "division")
    -- A numeral other than 0, meaning its number.
    let numeral ← isCanonicalNumeral args[5]!
    let zero := if numeral then "" else ", and n / 0 = 0"
    if t.isConstOf ``Nat then return some s!"natural division rounds down{zero}"
    if t.isConstOf ``Int then return some s!"integer division rounds{zero}"
    if ← isLibraryType t `ENNReal then
      return if numeral then none
        else some "in the extended nonnegative reals a / 0 is infinity for a ≠ 0, and 0 / 0 and a / infinity are 0"
    if ← fieldLike.anyM (isLibraryType t ·) then
      return if numeral then none else some "division by a term that can be 0 gives 0"
    -- Any other type: a numeral can be 0 there (`(2 : Fin 2)`), and what a zero divisor gives is the type's own.
    if isNonzeroNumeral args[5]! then
      return some "division by a numeral that can be 0 in this type: find what the type gives for a zero divisor"
    return some "division by a term that can be 0: find what this type gives for a zero divisor"
  if n == `Inv.inv && args.size == 3 then
    unless ← isCanonicalInstance args[1]! do return some (ownInstance "an inverse")
    let t ← typeOf args[0]!
    if ← isLibraryType t `ENNReal then
      return some "in the extended nonnegative reals the inverse of 0 is infinity, and the inverse of infinity is 0"
    if ← fieldLike.anyM (isLibraryType t ·) then return some "the inverse of 0 is 0"
    return some "an inverse: find what this type gives where there is none"
  if n == ``HSub.hSub && args.size == 6 then
    unless (← typeOf args[0]!).isConstOf ``Nat do return none
    return some (if ← isCanonicalInstance args[3]! then "natural subtraction stops at 0"
      else ownInstance "subtraction on the naturals")
  -- From here on a name stands for what the libraries mean by it.
  let listed := n == `ZMod || conventions.any (·.1 == n) || conditionalLattice.any (·.1 == n)
  if listed && !declaredInLibraries (← getEnv) n then return some (otherModule n)
  if let some (_, written, place) := conditionalLattice.find? (·.1 == n) then
    if args.size > place then
      let t ← typeOf args[0]!
      if (← isLibraryType t `Real) || t.isConstOf ``Nat || t.isConstOf ``Int then
        unless ← isCanonicalInstance args[place]! do return some (ownInstance written)
        return some s!"{written} in this type is 0 for the empty set, and for a set with no bound on that side"
    return none
  if n == `ZMod && args.size == 1 then
    return if ← isCanonicalNumeral args[0]! then none else some "ZMod 0 is the integers"
  if (n == `Real.sqrt || n == `Real.log) && args.size == 1 then
    if ← isCanonicalPositive args[0]! then return none
  return (conventions.find? (·.1 == n)).map (·.2)

/-- The listed operations inside `e`, each once, with the subterm that uses it. -/
def remarks (e : Expr) : MetaM (Array String) := do
  let out ← IO.mkRef (#[] : Array String)
  discard <| Lean.Meta.transform e (pre := fun sub => do
    if sub.isApp then
      if let some r ← remarkOf sub then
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
    -- A generated helper is left out. A name that only looks like one (`eq_1`) and that the file
    -- declares is not: it has a place in the source of its own.
    if n.isInternalDetail && (← findDeclarationRangesCore? n).isNone then continue
    let line := match ← findDeclarationRanges? n with
      | some r => r.range.pos.line
      | none => 1000000000
    found := found.push (line, n)
  let ordered := found.qsort fun a b => a.1 < b.1 || (a.1 == b.1 && Lean.Name.lt a.2 b.2)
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
    let compared := if comparedTheorems.contains n then
        (if kind == "theorem" then "  (compared theorem)" else "  (in theorem_names, and not a theorem)")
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
  for n in comparedTheorems do
    if printed.contains n then
      unless (env.find? n) matches some (.thmInfo _) do
        IO.println s!"NOT A THEOREM {n}: comparator.json names it under theorem_names and {challengeModule} declares it as something else"
  -- Only a compared theorem is checked against the Solution, so one that is left out is said.
  for n in printed do
    if let some (.thmInfo _) := env.find? n then
      unless comparedTheorems.contains n do
        IO.println s!"NOT COMPARED {n}: {challengeModule} states this theorem and comparator.json does not name it"
  IO.println s!"-- {printed.size} declarations, {marked} marked operations."

LEAN
  echo "end $helper_ns"
} > "$tmpdir/print.lean"

cat <<EOF
Elaborated statements of $challenge_mod, written by scripts/print-statements.sh for the Statement Audit.

This is what Lean reads. Every coercion and every numeral carries its type, and notation is
unfolded as far as Lean prints it. Where this differs from how the source reads, this is right.

A line that starts with "!" names an operation whose value on some input is a convention and not
the mathematics, with the term that uses it. For each one, find the hypothesis that rules the
bad input out, or say what the statement means on that input. The list is an aid, not a check:
it knows a fixed set of operations, and one that is not on it can still be a trap.

At the end, "MISSING" names a theorem of comparator.json that the module does not declare,
"NOT A THEOREM" one that it declares as something else, and "NOT COMPARED" a theorem the module
states that comparator.json does not name.

EOF

if [ "$challenge_mod" != "Challenge" ]; then
  echo "OTHER MODULE: comparator.json's challenge_module is $challenge_mod. The audit pin is of Challenge.lean,"
  echo "so what is printed here is not the file that is pinned."
  echo
fi

if ! lake env lean --stdin < "$tmpdir/print.lean" > "$tmpdir/out.txt" 2>&1; then
  cat "$tmpdir/out.txt" >&2
  echo "FAIL: Lean reported an error while reading $challenge_mod (see above)." >&2
  exit 1
fi
cat "$tmpdir/out.txt"
