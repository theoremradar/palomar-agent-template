#!/usr/bin/env bash
set -euo pipefail

# Local statement parity check between Challenge and Solution (macOS and Linux).
#
# Comparator requires every compared theorem, and every project constant its
# statement depends on, to be identical in the Challenge and in the Solution.
# That includes the bodies of definitions restated in the Challenge and the
# helper constants Lean generates for them (for example `Foo._proof_1`), which
# never appear in `comparator.json`.
#
# So this script:
#   1. takes the theorems and definitions named in comparator.json;
#   2. computes, in the Challenge, every constant declared in the Challenge
#      module that they depend on (through types, and through the values of
#      definitions; never through the proofs of theorems);
#   3. fails if what Comparator compares of one of those constants refers to a
#      name private to the Challenge module (`_private.<Module>.0.…`): the
#      Solution's copy of that name is in another module, so it is never equal;
#   4. prints each of those constants from the Challenge and from the Solution
#      with `pp.all`, and diffs the two.
# A definition named in `definition_names` is a deliberate hole in the
# Challenge, so only its type is compared. The same goes for a theorem named in
# `theorem_names`. Every other theorem reached is compared with its proof term,
# as Comparator does: these are the `_proof_N` helpers of restated definitions.
# Like Comparator, step 2 does not follow a proof term to further constants;
# step 3 reads it only for private names.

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

# Lean source that prints the closure (mode "closure") or the constants listed
# in a file (mode "print").
gen() {
  python3 - "$@" <<'PY'
import json, sys

mode, mod, challenge_mod = sys.argv[1], sys.argv[2], sys.argv[3]
cfg = json.load(open("comparator.json"))
holes = cfg.get("definition_names", [])
targets = cfg.get("theorem_names", [])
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
  let mut seen : Array Name := #[]
  let mut todo : List Name := {names(roots)}
  while !todo.isEmpty do
    let n := todo.head!
    todo := todo.tail!
    if seen.contains n then continue
    let some ci := env.find? n | throwError "unknown constant {{n}} in {challenge_mod}"
    unless env.getModuleIdxFor? n == some idx do continue
    seen := seen.push n
    let mut used := ci.type.getUsedConstants
    match ci with
    | .defnInfo v => unless holes.contains n do used := used ++ v.value.getUsedConstants
    | .opaqueInfo v => used := used ++ v.value.getUsedConstants
    | .inductInfo v => used := used ++ v.ctors.toArray
    | _ => pure ()
    todo := used.toList ++ todo
  -- What Comparator compares of each constant: its type, and its value unless
  -- the constant is a hole or a named theorem. A name in there that is private
  -- to the Challenge module cannot be the same in the Solution.
  let targets : List Name := {names(targets)}
  for n in seen.qsort Name.lt do
    if isPrivateName n then continue
    IO.println n
    let some ci := env.find? n | continue
    let mut used := ci.type.getUsedConstants
    match ci with
    | .defnInfo v => unless holes.contains n do used := used ++ v.value.getUsedConstants
    | .opaqueInfo v => used := used ++ v.value.getUsedConstants
    | .thmInfo v => unless targets.contains n do used := used ++ v.value.getUsedConstants
    | _ => pure ()
    let mut told : Array Name := #[]
    for u in used do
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

gen closure "$challenge_mod" "$challenge_mod" | run_lean "$tmpdir/closure.txt"
grep -v "^PRIVATE$tab" "$tmpdir/closure.txt" > "$tmpdir/names.txt" || true
grep "^PRIVATE$tab" "$tmpdir/closure.txt" > "$tmpdir/private.txt" || true

if [ -s "$tmpdir/private.txt" ]; then
  matcher=0
  other=0
  echo "FAIL: a compared constant refers to a name that is private to $challenge_mod:" >&2
  while IFS="$tab" read -r _ const private; do
    echo "  $const  refers to  $private" >&2
    case "$private" in
      *.match_[0-9]*) matcher=1 ;;
      *) other=1 ;;
    esac
  done < "$tmpdir/private.txt"
  echo "Lean names such a helper after the module it is in, so $challenge_mod and $solution_mod never agree on it," >&2
  echo "and Comparator answers \"Const does not match between challenge and target\"." >&2
  if [ "$matcher" -eq 1 ]; then
    echo "A \`match_N\` comes from pattern-matching syntax in a proof inside a restated definition:" >&2
    echo "\`let ⟨a, ha⟩ := h\`, \`have ⟨a, ha⟩ := h\`, \`fun ⟨a, ha⟩ => …\`, \`intro ⟨a, ha⟩\` or \`match\`, inside \`by\`." >&2
    echo "Rewrite it, in both files, with \`obtain ⟨a, ha⟩ := h\`, \`rcases\`, \`cases\` or \`Exists.elim\`: these generate no matcher." >&2
  fi
  if [ "$other" -eq 1 ]; then
    echo "A private name that is not a \`match_N\`: mark the restated definition it belongs to \`@[expose]\`," >&2
    echo "and declare nothing it uses \`private\`." >&2
  fi
  exit 1
fi

count=$(grep -c . "$tmpdir/names.txt" || true)
echo "==> Comparing $count constants declared in $challenge_mod"

gen print "$challenge_mod" "$challenge_mod" "$tmpdir/names.txt" | run_lean "$tmpdir/challenge.txt"
gen print "$solution_mod" "$challenge_mod" "$tmpdir/names.txt" | run_lean "$tmpdir/solution.txt"

if diff -u --label "$challenge_mod" --label "$solution_mod" "$tmpdir/challenge.txt" "$tmpdir/solution.txt"; then
  echo "PASS: the $count compared constants are identical in $challenge_mod and $solution_mod."
else
  echo "FAIL: $challenge_mod and $solution_mod differ (see the diff above). The constants that differ:" >&2
  python3 - "$tmpdir/challenge.txt" "$tmpdir/solution.txt" >&2 <<'PY'
import re, sys

HEAD = re.compile(
    r"^(?:(def|theorem|inductive|constructor|recursor|opaque|axiom|quot) (.*) \[[^\]]*\] :|MISSING (.*))$"
)


def records(path):
    found, name = {}, None
    for line in open(path, encoding="utf-8"):
        m = HEAD.match(line.rstrip("\n"))
        if m:
            name = m.group(2) or m.group(3)
            found[name] = [m.group(1) or "missing"]
        elif name is not None:
            found[name].append(line)
    return found


a, b = records(sys.argv[1]), records(sys.argv[2])
for name, record in a.items():
    other = b.get(name, ["missing"])
    if record != other:
        kind = record[0] if record[0] != "missing" else other[0]
        print(f"  {kind} {name}")
PY
  echo "A theorem in that list is a proof inside a restated definition (a \`_proof_N\` helper): Comparator" >&2
  echo "compares its proof term too, so both files must elaborate that proof to the same term." >&2
  echo "Restated definitions must live in one module, in the Challenge's order, with identical bodies." >&2
  echo "If the source text is identical, the two files are being read differently: Lean can pick a" >&2
  echo "different instance or notation for the same text when the imports differ. Compare the imports" >&2
  echo "of the two files, and in Solution spell out the term the Challenge elaborates to." >&2
  exit 1
fi
