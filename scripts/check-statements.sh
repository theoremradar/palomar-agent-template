#!/usr/bin/env bash
set -euo pipefail

# Local statement parity check between Challenge and Solution (macOS and Linux).
#
# Comparator requires every compared theorem, and every constant its statement
# depends on, to be the same in the Challenge and in the Solution. That includes
# the bodies of definitions restated in the Challenge, the helper constants Lean
# generates for them (for example `Foo._proof_1`, with its proof term), and
# whatever those refer to in turn. None of these appear in `comparator.json`.
#
# The verdict here is Comparator's own. This script:
#   1. builds both modules and exports each with the toolchain's `leanexport`,
#      from the theorems, permitted axioms and definitions named in
#      `comparator.json`, as `lake comparator` does;
#   2. reads the two exports back, reads those names from `comparator.json` as
#      `lake comparator` reads them, and calls `Lake.Check.compareAt`, the
#      function `lake comparator` calls. Once both exports and the names are
#      there, that call alone decides PASS or FAIL. Equality is Lean's own, on
#      the exported constants: bound-variable names do not count, and nothing
#      is decided on printed text.
# Where it cannot get that far (no `comparator.json`, a build or an export that
# fails, a comparison that cannot run), it stops without a verdict on the
# statements.
# What it leaves out of `lake comparator`: the sandbox, the check of the
# Solution's axioms, the kernels, and the kernel's built-in constants (`Nat.add`
# and the like), which come from Lean's core and are the same in both exports.
# So a PASS here says the statements match; it does not say the proof is accepted.
#
# Only when the two differ, and after the verdict, as a guide to where:
#   3. it lists the constants Comparator reaches from those names that differ
#      in the two exports, and which part of each differs;
#   4. it names any name private to the Challenge module (`_private.<Module>.0.…`)
#      that one of them refers to, since the Solution's copy of such a name is in
#      another module and is never the same constant;
#   5. it prints those constants from both modules with `pp.all` and diffs them.
#      The printed forms are not the verdict: printing shows bound-variable
#      names, and stops after a number of steps, so two different terms can
#      print alike and two equal ones differently.
# Steps 3 and 4 read the exports only. Step 5 is the one place where Lean reads
# a file of this script's with the project's modules imported, so a notation of
# the project's can stop it; the verdict stands, and the script says that the
# printed forms could not be made.
# A definition named in `definition_names` is a deliberate hole in the
# Challenge, and a theorem named in `theorem_names` is what the Solution proves:
# Comparator compares the type of each and not its value.
#
# The exports hold every library constant the statements reach, so on a project
# that uses Mathlib this takes minutes and some hundreds of megabytes of
# temporary space.
#
# Exit codes: 0 the two match. 1 otherwise: a line starting with `FAIL:` says
# that they differ, and advice may follow it; without such a line the check
# could not run, and a line starting with `error:` usually says why.

root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"

if [ ! -f "comparator.json" ]; then
  echo "error: comparator.json not found" >&2
  exit 1
fi

challenge_mod=$(python3 -c 'import json; print(json.load(open("comparator.json"))["challenge_module"])')
solution_mod=$(python3 -c 'import json; print(json.load(open("comparator.json"))["solution_module"])')

echo "==> Building $challenge_mod and $solution_mod"
lake build "$challenge_mod" "$solution_mod" >/dev/null

tmpdir=$(mktemp -d "${TMPDIR:-/tmp}/check-statements.XXXXXX")
trap 'rm -rf "$tmpdir"' EXIT

# The names the exporter starts from: Comparator's theorem targets (the named
# theorems and the permitted axioms) and its definition holes. Each is written
# whole, with a NUL after it, since a quoted Lean name can hold any other
# character, a line break included.
python3 - "$tmpdir" <<'PY'
import json, pathlib, sys

out = pathlib.Path(sys.argv[1])
cfg = json.load(open("comparator.json"))


def names(key):
    value = cfg.get(key) or []
    if not isinstance(value, list) or not all(isinstance(x, str) and x.strip() for x in value):
        print(f"error: comparator.json: {key} must be a list of names", file=sys.stderr)
        raise SystemExit(1)
    if any("\0" in x for x in value):
        print(f"error: comparator.json: a name in {key} holds a NUL character", file=sys.stderr)
        raise SystemExit(1)
    return value


roots = names("theorem_names") + names("permitted_axioms") + names("definition_names")
if not roots:
    print("error: comparator.json names no theorem and no definition", file=sys.stderr)
    raise SystemExit(1)
(out / "roots.bin").write_bytes("".join(x + "\0" for x in roots).encode("utf-8"))
PY

roots=()
while IFS= read -r -d '' name; do
  roots+=("$name")
done < "$tmpdir/roots.bin"

# Steps 1 and 2: the exports, and Comparator's comparison of them.
export_module() {
  # $1 = module, $2 = output file
  if ! lake env leanexport "$1" -- "${roots[@]}" > "$2" 2> "$2.err"; then
    cat "$2.err" >&2
    echo "error: \`leanexport\` could not export $1 (see above). This check needs the toolchain's" >&2
    echo "\`leanexport\`, which comes with the Lean that has \`lake comparator\`." >&2
    exit 1
  fi
}
echo "==> Exporting $challenge_mod and $solution_mod, as Comparator does"
export_module "$challenge_mod" "$tmpdir/challenge.ndjson"
export_module "$solution_mod" "$tmpdir/solution.ndjson"

# This program imports nothing of the project's: it reads `comparator.json` and
# the two exports as data. Its first line of output is the verdict. What follows
# that line is steps 3 and 4, and cannot change it.
cat > "$tmpdir/compare.lean" <<'LEAN'
import Lake.Check.Compare
import Lake.Check.Util
import LeanExport.Parse
import Lean.Data.Json
import Std.Data.HashSet
open Lean

def readExport (path : String) : IO LeanExport.ExportedEnv := do
  LeanExport.parseStream <| .ofHandle (← IO.FS.Handle.mk path .read)

/-- The names under `key`, read as `lake comparator` reads them: `String.toName`. -/
def namesAt (cfg : Json) (key : String) : IO (Array Name) := do
  match cfg.getObjVal? key with
  | .error _ | .ok .null => return #[]
  | .ok value =>
    let strings ← IO.ofExcept (fromJson? value : Except String (Array String))
    strings.mapM fun s =>
      match s.toName with
      | .anonymous => throw <| IO.userError s!"comparator.json: {key}: not a Lean name: {s}"
      | n => pure n

def kindOf : ConstantInfo → String
  | .defnInfo _ => "def" | .thmInfo _ => "theorem" | .inductInfo _ => "inductive"
  | .ctorInfo _ => "constructor" | .recInfo _ => "recursor" | .opaqueInfo _ => "opaque"
  | .axiomInfo _ => "axiom" | .quotInfo _ => "quot"

/-- Which part of two unequal constants differs, for the report only. -/
def whatDiffers (a b : ConstantInfo) (valueCounts : Bool) : String := Id.run do
  if kindOf a != kindOf b then return s!"a {kindOf a} in the Challenge, a {kindOf b} in the Solution"
  let mut parts : Array String := #[]
  if a.levelParams != b.levelParams then parts := parts.push "universe parameters"
  if a.type != b.type then parts := parts.push "type"
  if valueCounts then
    match a.value? (allowOpaque := true), b.value? (allowOpaque := true) with
    | some x, some y => if x != y then parts := parts.push (if a matches .thmInfo _ then "proof term" else "value")
    | none, none => pure ()
    | _, _ => parts := parts.push "value"
  if parts.isEmpty then
    return "neither type nor value: reducibility, safety, or the list of constructors or of the mutual block"
  return ", ".intercalate parts.toList

/-- What Comparator reads of a constant it compares in full (`Lake.Check.runForUsedConsts`). -/
def usedBy (ci : ConstantInfo) : Array Name :=
  (Lake.Check.runForUsedConsts (m := StateM (Array Name)) ci fun n => modify (·.push n)) |>.run #[] |>.2

/-- Whether a name is one Lean made for a matcher: a component `match_` and a digit. -/
def isMatcherName (n : Name) : Bool :=
  n.components.any fun c =>
    match c with
    | .str _ s => match s.toList with
      | 'm' :: 'a' :: 't' :: 'c' :: 'h' :: '_' :: d :: _ => d.isDigit
      | _ => false
    | _ => false

/--
For the report only: the constants reached from the names as `compareAt` reaches them, that are
not the same in the two exports. Unlike `compareAt` this goes on after the first one.
-/
def differing (challenge solution : LeanExport.ExportedEnv) (targets holes : Array Name)
    (privatePrefix : Name) : Array (Name × String × String) := Id.run do
  let mut todo : Array Name := targets ++ holes
  let mut seen : Std.HashSet Name := {}
  let mut found : Array (Name × String × String) := #[]
  while !todo.isEmpty do
    let n := todo.back!
    todo := todo.pop
    if seen.contains n then continue
    seen := seen.insert n
    let some a := challenge.constMap[n]? | continue
    let typeOnly := targets.contains n || holes.contains n
    todo := todo ++ (if typeOnly then a.type.getUsedConstants else usedBy a)
    let some b := solution.constMap[n]?
      | unless privatePrefix.isPrefixOf n do
          found := found.push (n, kindOf a, "not in the Solution's export")
        continue
    if targets.contains n then
      -- as `compareAt`: both theorems or both axioms, and the same statement
      match a, b with
      | .thmInfo _, .thmInfo _ | .axiomInfo _, .axiomInfo _ =>
        if a.toConstantVal != b.toConstantVal then found := found.push (n, kindOf a, whatDiffers a b false)
      | _, _ =>
        found := found.push (n, kindOf a,
          s!"a {kindOf a} in the Challenge, a {kindOf b} in the Solution: a named theorem has to be a theorem in both, or an axiom in both")
    else if holes.contains n then
      match a, b with
      | .defnInfo x, .defnInfo y =>
        if !Lake.Check.definitionHoleMatches x y then found := found.push (n, kindOf a, whatDiffers a b false)
      | _, _ => found := found.push (n, kindOf a, "a definition hole has to be a definition in both")
    else if a != b then
      found := found.push (n, kindOf a, whatDiffers a b true)
  return found.qsort fun x y => Name.lt x.1 y.1

def report (challenge solution : LeanExport.ExportedEnv) (targets holes : Array Name)
    (challengeMod solutionMod differPath : String) : IO Unit := do
  let privatePrefix := Name.mkNum (`_private ++ challengeMod.toName) 0
  let found := differing challenge solution targets holes privatePrefix
  if found.isEmpty then
    IO.println "No constant reached from the names in comparator.json could be singled out. The line above is"
    IO.println "Comparator's own, and names the constant it stopped at."
  else
    IO.println "The constants that differ in the two exports:"
    for (n, kind, what) in found do
      IO.println s!"  {kind} {n}: {what}"
  let mut told := false
  let mut matcher := false
  let mut other := false
  for (n, _, _) in found do
    let some a := challenge.constMap[n]? | continue
    let used := if targets.contains n || holes.contains n then a.type.getUsedConstants else usedBy a
    let mut said : Array Name := #[]
    for u in used do
      if privatePrefix.isPrefixOf u && !said.contains u then
        said := said.push u
        unless told do
          IO.println s!"Of these, a name private to {challengeMod} is referred to by:"
          told := true
        IO.println s!"  {n}  refers to  {u}"
        if isMatcherName u then matcher := true else other := true
  if told then
    IO.println s!"Lean names such a helper after the module it is in, so {challengeMod} and {solutionMod} never agree on it."
  if matcher then
    IO.println "A `match_N` comes from pattern-matching syntax in a proof inside a restated definition:"
    IO.println "`let ⟨a, ha⟩ := h`, `have ⟨a, ha⟩ := h`, `fun ⟨a, ha⟩ => …`, `intro ⟨a, ha⟩` or `match`, inside `by`."
    IO.println "Rewrite it, in both files, with `obtain ⟨a, ha⟩ := h`, `rcases`, `cases` or `Exists.elim`: these generate no matcher."
  if other then
    IO.println "A private name that is not a `match_N`: mark the restated definition it belongs to `@[expose]`,"
    IO.println "and declare nothing it uses `private`."
  -- for step 5: the names, as Lean writes them
  IO.FS.writeFile differPath <| Json.compress <| .arr <| found.map fun (n, _, _) => .str n.toString

def main (args : List String) : IO UInt32 := do
  let [configPath, challengePath, solutionPath, challengeMod, solutionMod, differPath] := args
    | throw <| IO.userError "usage: compare.lean CONFIG CHALLENGE SOLUTION CHALLENGE_MODULE SOLUTION_MODULE DIFFER"
  let cfg ← IO.ofExcept <| Json.parse (← IO.FS.readFile configPath)
  let theorems ← namesAt cfg "theorem_names"
  let axioms ← namesAt cfg "permitted_axioms"
  let holes ← namesAt cfg "definition_names"
  let targets := theorems ++ axioms
  let challenge ← readExport challengePath
  let solution ← readExport solutionPath
  let out ← IO.getStdout
  -- The call `lake comparator` makes (`Lake/CLI/Check.lean`, `verifyCompare`), without the
  -- kernel's built-in constants.
  match Lake.Check.compareAt challenge solution targets holes #[] with
  | .ok () =>
    IO.println "SAME"
    return 0
  | .error message =>
    -- A name `comparator.json` gives that an export lacks: `compareAt` has refused it above. This
    -- only chooses the words.
    let named := targets ++ holes
    let lacking (env : LeanExport.ExportedEnv) := named.filter fun n => !env.constMap.contains n
    let inChallenge := lacking challenge
    let inSolution := lacking solution
    IO.println (if inChallenge.isEmpty && inSolution.isEmpty then "DIFFERENT" else "MISSING")
    out.flush
    try
      IO.println s!"Comparator's comparison: {message}"
      if inChallenge.isEmpty && inSolution.isEmpty then
        report challenge solution targets holes challengeMod solutionMod differPath
      else
        for n in inChallenge do
          IO.println s!"  comparator.json names {n}, and {challengeMod} has no such constant."
        for n in inSolution do
          IO.println s!"  comparator.json names {n}, and {solutionMod} has no such constant."
    catch e =>
      IO.println s!"(The list of what differs could not be finished: {e}. That changes nothing above.)"
    out.flush
    return 1
LEAN

echo "==> Comparing the exports with Comparator's own comparison"
status=0
lake env lean --run "$tmpdir/compare.lean" comparator.json "$tmpdir/challenge.ndjson" "$tmpdir/solution.ndjson" \
  "$challenge_mod" "$solution_mod" "$tmpdir/differ.json" > "$tmpdir/verdict.txt" 2> "$tmpdir/verdict.err" || status=$?
first=$(head -n 1 "$tmpdir/verdict.txt")

if [ "$status" -eq 0 ] && [ "$first" = "SAME" ]; then
  # An export that panicked is not one to pass on, whatever was compared.
  if grep -q "PANIC" "$tmpdir/challenge.ndjson.err" "$tmpdir/solution.ndjson.err" "$tmpdir/verdict.err"; then
    cat "$tmpdir/challenge.ndjson.err" "$tmpdir/solution.ndjson.err" "$tmpdir/verdict.err" >&2
    echo "error: Lean panicked while exporting or comparing (see above), so the comparison is not to be trusted." >&2
    exit 1
  fi
  echo "PASS: the constants Comparator compares are identical in $challenge_mod and $solution_mod, by Comparator's comparison of the two exports."
  exit 0
fi

case "$first" in
  DIFFERENT | MISSING) ;;
  *)
    cat "$tmpdir/challenge.ndjson.err" "$tmpdir/solution.ndjson.err" "$tmpdir/verdict.txt" "$tmpdir/verdict.err" >&2
    echo "error: the comparison could not run (see above). It needs \`Lake.Check.Compare\` and \`LeanExport.Parse\`," >&2
    echo "which come with the Lean that has \`lake comparator\`." >&2
    exit 1
    ;;
esac

# From here on the verdict is FAIL. Steps 3 to 5 say where, and nothing in them changes it.
tail -n +2 "$tmpdir/verdict.txt" >&2

if [ "$first" = "MISSING" ]; then
  echo "FAIL: $challenge_mod and $solution_mod do not both have what comparator.json names." >&2
  exit 1
fi

# Step 5. Lean source that prints the constants named in a JSON list, from one module.
gen() {
  python3 - "$@" <<'PY'
import json, sys

mod, wanted = sys.argv[1], json.load(open(sys.argv[2], encoding="utf-8"))
cfg = json.load(open("comparator.json"))
holes = cfg.get("definition_names") or []
targets = cfg.get("theorem_names") or []


def names(xs):
    return "[" + ", ".join("`" + x for x in xs) + "]"


print("import Lean")
print(f"import {mod}")
print("open Lean Elab Command Meta")
print("set_option pp.all true")
print("set_option pp.proofs true")
print("set_option maxRecDepth 100000")
print(f"""
#eval show CommandElabM Unit from do
  let env ← getEnv
  let holes : List Name := {names(holes)}
  let targets : List Name := {names(targets)}
  for n in ({names(wanted)} : List Name) do
    match env.find? n with
    | none => IO.println s!"MISSING {{n}}"
    | some ci =>
      let kind := match ci with
        | .defnInfo _ => "def" | .thmInfo _ => "theorem" | .inductInfo _ => "inductive"
        | .ctorInfo _ => "constructor" | .recInfo _ => "recursor" | .opaqueInfo _ => "opaque"
        | .axiomInfo _ => "axiom" | .quotInfo _ => "quot"
      let ty ← liftTermElabM (ppExpr ci.type)
      IO.println s!"{{kind}} {{n}} {{ci.levelParams}} :\\n{{ty}}"
      match ci with
      | .defnInfo v =>
        unless holes.contains n do
          let val ← liftTermElabM (ppExpr v.value)
          IO.println s!":=\\n{{val}}"
      | .thmInfo v =>
        unless targets.contains n do
          let val ← liftTermElabM (ppExpr v.value)
          IO.println s!":=\\n{{val}}"
      | .opaqueInfo v =>
        let val ← liftTermElabM (ppExpr v.value)
        IO.println s!":=\\n{{val}}"
      | .inductInfo v => IO.println s!"constructors: {{v.ctors}}"
      | _ => pure ()
""")
PY
}
print_forms() {
  # $1 = module, $2 = output file
  gen "$1" "$tmpdir/differ.json" | lake env lean --stdin > "$2" 2>&1
}

if [ -s "$tmpdir/differ.json" ] && [ "$(cat "$tmpdir/differ.json")" != "[]" ]; then
  if print_forms "$challenge_mod" "$tmpdir/challenge.txt" && print_forms "$solution_mod" "$tmpdir/solution.txt"; then
    {
      echo "Their printed forms, as a guide (bound-variable names do not count for Comparator, and printing"
      echo "stops after a number of steps, so a real difference can lie beyond what is shown):"
      if diff -u --label "$challenge_mod" --label "$solution_mod" "$tmpdir/challenge.txt" "$tmpdir/solution.txt"; then
        echo "  (the printed forms are the same: the difference is past where printing stops, or in something"
        echo "  printing does not show)"
      fi
    } >&2
  else
    {
      echo "(Their printed forms could not be made: Lean stopped on the file that prints them, which a notation"
      echo "of the project's can cause. That changes nothing above.)"
    } >&2
  fi
fi

{
  echo "FAIL: $challenge_mod and $solution_mod differ."
  echo "Restated definitions must live in one module, in the Challenge's order, with identical bodies, and a"
  echo "proof inside one (a \`_proof_N\` helper) must elaborate to the same term in both files."
  echo "If the source text is identical, the two files are being read differently: Lean can pick a"
  echo "different instance or notation for the same text when the imports differ. Compare the imports"
  echo "of the two files, and in Solution spell out the term the Challenge elaborates to."
} >&2
exit 1
