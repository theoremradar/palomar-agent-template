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
#   2. reads the two exports back and calls `Lake.Check.compareAt` on them, the
#      function `lake comparator` calls. That decides PASS or FAIL. Equality is
#      Lean's own, on the exported constants: bound-variable names do not
#      count, and nothing is decided on printed text.
# What it leaves out of `lake comparator`: the sandbox, the check of the
# Solution's axioms, the kernels, and the kernel's built-in constants (`Nat.add`
# and the like), which come from Lean's core and are the same in both exports.
# So a PASS here says the statements match; it does not say the proof is accepted.
#
# Only when the two differ, as a guide to where:
#   3. it lists the constants declared in the Challenge module that differ in
#      the exports, and which part of each differs;
#   4. it names any name private to the Challenge module (`_private.<Module>.0.…`)
#      that one of them refers to, since the Solution's copy of such a name is in
#      another module and is never the same constant;
#   5. it prints those constants from both modules with `pp.all` and diffs them.
#      The printed forms are not the verdict: printing shows bound-variable
#      names, and stops after a number of steps, so two different terms can
#      print alike and two equal ones differently.
# A definition named in `definition_names` is a deliberate hole in the
# Challenge, and a theorem named in `theorem_names` is what the Solution proves:
# Comparator compares the type of each and not its value.
#
# The exports hold every library constant the statements reach, so on a project
# that uses Mathlib this takes minutes and some hundreds of megabytes of
# temporary space.
#
# Exit codes: 0 the two match; 1 they differ, or the check could not run (the
# last line says which: it starts with FAIL or with error).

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
tab=$(printf '\t')

# The names Comparator starts from, one to a line: its theorem targets (the
# named theorems and the permitted axioms), and its definition holes.
python3 - "$tmpdir" <<'PY'
import json, pathlib, sys

out = pathlib.Path(sys.argv[1])
cfg = json.load(open("comparator.json"))


def names(key):
    value = cfg.get(key) or []
    if not isinstance(value, list) or not all(isinstance(x, str) and x.strip() for x in value):
        print(f"error: comparator.json: {key} must be a list of names", file=sys.stderr)
        raise SystemExit(1)
    if any("\n" in x for x in value):
        print(f"error: comparator.json: a name in {key} holds a line break", file=sys.stderr)
        raise SystemExit(1)
    return value


targets = names("theorem_names") + names("permitted_axioms")
holes = names("definition_names")
if not targets and not holes:
    print("error: comparator.json names no theorem and no definition", file=sys.stderr)
    raise SystemExit(1)
(out / "targets.txt").write_text("".join(x + "\n" for x in targets), encoding="utf-8")
(out / "holes.txt").write_text("".join(x + "\n" for x in holes), encoding="utf-8")
PY

roots=()
while IFS= read -r name; do
  [ -n "$name" ] && roots+=("$name")
done < <(cat "$tmpdir/targets.txt" "$tmpdir/holes.txt")

# Lean source that prints the closure (mode "closure") or the constants listed
# in a file (mode "print"). Both are for steps 3 to 5 and decide nothing.
gen() {
  python3 - "$@" <<'PY'
import json, sys

mode, mod, challenge_mod = sys.argv[1], sys.argv[2], sys.argv[3]
cfg = json.load(open("comparator.json"))
holes = cfg.get("definition_names") or []
targets = cfg.get("theorem_names") or []
roots = targets + holes


def names(xs):
    return "[" + ", ".join("`" + x for x in xs) + "]"


print("import Lean")
print(f"import {mod}")
print("open Lean Elab Command Meta")
print("set_option pp.all true")
print("set_option pp.proofs true")
print("set_option maxRecDepth 100000")
if mode == "closure":
    print(f"""
#eval show CommandElabM Unit from do
  let env ← getEnv
  let some idx := env.getModuleIdx? `{challenge_mod} | throwError "module {challenge_mod} not found"
  let holes : List Name := {names(holes)}
  let targets : List Name := {names(targets)}
  -- What Comparator reads of a constant, as `Lake.Check.runForUsedConsts` has
  -- it: the type; for a constant that is neither a hole nor a named theorem,
  -- also the value (a theorem's proof and an opaque's value included), an
  -- inductive's constructors and mutual block, a constructor's type, and a
  -- recursor's rules.
  let usedBy (n : Name) (ci : ConstantInfo) : Array Name := Id.run do
    let mut used := ci.type.getUsedConstants
    if holes.contains n || targets.contains n then return used
    if let some v := ci.value? (allowOpaque := true) then used := used ++ v.getUsedConstants
    match ci with
    | .inductInfo v => used := used ++ v.ctors.toArray ++ v.all.toArray
    | .ctorInfo v => used := used.push v.induct
    | .recInfo v =>
      for r in v.rules do
        used := (used.push r.ctor) ++ r.rhs.getUsedConstants
    | _ => pure ()
    return used
  let mut seen : Array Name := #[]
  let mut todo : List Name := {names(roots)}
  while !todo.isEmpty do
    let n := todo.head!
    todo := todo.tail!
    if seen.contains n then continue
    let some ci := env.find? n | throwError "unknown constant {{n}} in {challenge_mod}"
    unless env.getModuleIdxFor? n == some idx do continue
    seen := seen.push n
    todo := (usedBy n ci).toList ++ todo
  for n in seen.qsort Name.lt do
    if isPrivateName n then continue
    IO.println n
    let some ci := env.find? n | continue
    let mut told : Array Name := #[]
    for u in usedBy n ci do
      if isPrivateName u && env.getModuleIdxFor? u == some idx && !told.contains u then
        told := told.push u
        IO.println s!"PRIVATE\\t{{n}}\\t{{u}}"
""")
else:
    wanted = [l.strip() for l in open(sys.argv[4], encoding="utf-8") if l.strip()]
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

run_lean() {
  # $1 = output file; Lean source on stdin
  if ! lake env lean --stdin > "$1" 2>&1; then
    cat "$1" >&2
    echo "FAIL: Lean reported an error while reading the statements (see above)." >&2
    exit 1
  fi
}

# The constants declared in the Challenge module that Comparator reaches. A
# name `comparator.json` gives that the Challenge does not declare stops here.
gen closure "$challenge_mod" "$challenge_mod" | run_lean "$tmpdir/closure.txt"
grep -v "^PRIVATE$tab" "$tmpdir/closure.txt" > "$tmpdir/names.txt" || true
grep "^PRIVATE$tab" "$tmpdir/closure.txt" > "$tmpdir/private.txt" || true
count=$(grep -c . "$tmpdir/names.txt" || true)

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

cat > "$tmpdir/compare.lean" <<'LEAN'
import Lake.Check.Compare
import LeanExport.Parse
open Lean

def readExport (path : String) : IO LeanExport.ExportedEnv := do
  LeanExport.parseStream <| .ofHandle (← IO.FS.Handle.mk path .read)

def readNames (path : String) : IO (Array Name) := do
  let mut names := #[]
  for line in ← IO.FS.lines path do
    if line.trimAscii.isEmpty then continue
    match Syntax.decodeNameLit ("`" ++ line) with
    | some n => names := names.push n
    | none => throw <| IO.userError s!"not a Lean name: {line}"
  return names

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

def main (args : List String) : IO UInt32 := do
  let [challengePath, solutionPath, targetsPath, holesPath, reachedPath] := args
    | throw <| IO.userError "usage: compare.lean CHALLENGE SOLUTION TARGETS HOLES REACHED"
  let challenge ← readExport challengePath
  let solution ← readExport solutionPath
  let targets ← readNames targetsPath
  let holes ← readNames holesPath
  -- The call `lake comparator` makes (`Lake/CLI/Check.lean`, `verifyCompare`), without the
  -- kernel's built-in constants.
  match Lake.Check.compareAt challenge solution targets holes #[] with
  | .ok () =>
    IO.println "SAME"
    return 0
  | .error message =>
    IO.println s!"DIFFERENT\t{message}"
    for n in ← readNames reachedPath do
      let some a := challenge.constMap[n]? | continue
      let some b := solution.constMap[n]?
        | IO.println s!"CONST\t{n}\t{kindOf a}\tnot in the Solution's export"; continue
      if targets.contains n then
        -- as `compareAt`: both theorems or both axioms, and the same statement
        let sameKind := match a, b with
          | .thmInfo _, .thmInfo _ | .axiomInfo _, .axiomInfo _ => true
          | _, _ => false
        if !sameKind || a.toConstantVal != b.toConstantVal then
          IO.println s!"CONST\t{n}\t{kindOf a}\t{whatDiffers a b false}"
      else if holes.contains n then
        match a, b with
        | .defnInfo x, .defnInfo y =>
          if !Lake.Check.definitionHoleMatches x y then
            IO.println s!"CONST\t{n}\t{kindOf a}\t{whatDiffers a b false}"
        | _, _ => IO.println s!"CONST\t{n}\t{kindOf a}\ta definition hole has to be a definition in both"
      else if a != b then
        IO.println s!"CONST\t{n}\t{kindOf a}\t{whatDiffers a b true}"
    return 1
LEAN

echo "==> Comparing the exports with Comparator's own comparison"
status=0
lake env lean --run "$tmpdir/compare.lean" "$tmpdir/challenge.ndjson" "$tmpdir/solution.ndjson" \
  "$tmpdir/targets.txt" "$tmpdir/holes.txt" "$tmpdir/names.txt" > "$tmpdir/verdict.txt" 2> "$tmpdir/verdict.err" || status=$?
first=$(head -n 1 "$tmpdir/verdict.txt")

if [ "$status" -eq 0 ] && [ "$first" = "SAME" ]; then
  # An export that panicked is not one to pass on, whatever was compared.
  if grep -q "PANIC" "$tmpdir/challenge.ndjson.err" "$tmpdir/solution.ndjson.err" "$tmpdir/verdict.err"; then
    cat "$tmpdir/challenge.ndjson.err" "$tmpdir/solution.ndjson.err" "$tmpdir/verdict.err" >&2
    echo "error: Lean panicked while exporting or comparing (see above), so the comparison is not to be trusted." >&2
    exit 1
  fi
  echo "PASS: the $count compared constants declared in $challenge_mod are identical in $challenge_mod and $solution_mod, by Comparator's comparison of the two exports."
  exit 0
fi

case "$first" in
  "DIFFERENT$tab"*) ;;
  *)
    cat "$tmpdir/challenge.ndjson.err" "$tmpdir/solution.ndjson.err" "$tmpdir/verdict.txt" "$tmpdir/verdict.err" >&2
    echo "error: the comparison could not run (see above). It needs \`Lake.Check.Compare\` and \`LeanExport.Parse\`," >&2
    echo "which come with the Lean that has \`lake comparator\`." >&2
    exit 1
    ;;
esac

# A name `comparator.json` gives that a module does not declare: the exporter says so and goes
# on, and the comparison then misses it. Say that, and not which other constants went with it.
missing_in() {
  sed -n 's/^PANIC .*: Constant \(.*\) not found in environment\.$/\1/p' "$1"
}
missing_challenge=$(missing_in "$tmpdir/challenge.ndjson.err")
missing_solution=$(missing_in "$tmpdir/solution.ndjson.err")
if [ -n "$missing_challenge$missing_solution" ]; then
  {
    echo "Comparator's comparison: ${first#DIFFERENT$tab}"
    missing_in "$tmpdir/challenge.ndjson.err" | while IFS= read -r name; do
      echo "  comparator.json names $name, and $challenge_mod has no such constant."
    done
    missing_in "$tmpdir/solution.ndjson.err" | while IFS= read -r name; do
      echo "  comparator.json names $name, and $solution_mod has no such constant."
    done
    echo "FAIL: $challenge_mod and $solution_mod do not both have what comparator.json names."
  } >&2
  exit 1
fi

# Steps 3 to 5: where they differ. None of this changes the verdict.
{
  echo "Comparator's comparison: ${first#DIFFERENT$tab}"
  grep "^CONST$tab" "$tmpdir/verdict.txt" > "$tmpdir/differ.txt" || true
  : > "$tmpdir/differ-names.txt"
  if [ -s "$tmpdir/differ.txt" ]; then
    echo "The constants declared in $challenge_mod that differ in the two exports:"
    while IFS="$tab" read -r _ const kind what; do
      echo "  $kind $const: $what"
      echo "$const" >> "$tmpdir/differ-names.txt"
    done < "$tmpdir/differ.txt"
  else
    echo "No constant declared in $challenge_mod differs in the two exports: the difference is in a"
    echo "name that $challenge_mod does not declare, or in one that an export lacks. The line above names it."
  fi

  matcher=0
  other=0
  told=0
  while IFS="$tab" read -r _ const private; do
    grep -Fxq -- "$const" "$tmpdir/differ-names.txt" || continue
    if [ "$told" -eq 0 ]; then
      echo "Of these, a name private to $challenge_mod is referred to by:"
      told=1
    fi
    echo "  $const  refers to  $private"
    case "$private" in
      *.match_[0-9]*) matcher=1 ;;
      *) other=1 ;;
    esac
  done < "$tmpdir/private.txt"
  if [ "$told" -eq 1 ]; then
    echo "Lean names such a helper after the module it is in, so $challenge_mod and $solution_mod never agree on it."
  fi
  if [ "$matcher" -eq 1 ]; then
    echo "A \`match_N\` comes from pattern-matching syntax in a proof inside a restated definition:"
    echo "\`let ⟨a, ha⟩ := h\`, \`have ⟨a, ha⟩ := h\`, \`fun ⟨a, ha⟩ => …\`, \`intro ⟨a, ha⟩\` or \`match\`, inside \`by\`."
    echo "Rewrite it, in both files, with \`obtain ⟨a, ha⟩ := h\`, \`rcases\`, \`cases\` or \`Exists.elim\`: these generate no matcher."
  fi
  if [ "$other" -eq 1 ]; then
    echo "A private name that is not a \`match_N\`: mark the restated definition it belongs to \`@[expose]\`,"
    echo "and declare nothing it uses \`private\`."
  fi
} >&2

if [ -s "$tmpdir/differ-names.txt" ]; then
  gen print "$challenge_mod" "$challenge_mod" "$tmpdir/differ-names.txt" | run_lean "$tmpdir/challenge.txt"
  gen print "$solution_mod" "$challenge_mod" "$tmpdir/differ-names.txt" | run_lean "$tmpdir/solution.txt"
  {
    echo "Their printed forms, as a guide (bound-variable names do not count for Comparator, and printing"
    echo "stops after a number of steps, so a real difference can lie beyond what is shown):"
    if diff -u --label "$challenge_mod" --label "$solution_mod" "$tmpdir/challenge.txt" "$tmpdir/solution.txt"; then
      echo "  (the printed forms are the same: the difference is past where printing stops, or in something"
      echo "  printing does not show)"
    fi
  } >&2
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
