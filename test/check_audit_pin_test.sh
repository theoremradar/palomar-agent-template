#!/usr/bin/env bash
set -uo pipefail

# Tests for scripts/check-audit-pin.py, in a throwaway folder.
# Usage: test/check_audit_pin_test.sh

source_script="$(cd "$(dirname "$0")/.." && pwd)/scripts/check-audit-pin.py"
work=$(mktemp -d "${TMPDIR:-/tmp}/check-audit-pin-test.XXXXXX")
trap 'rm -rf "$work"' EXIT

failures=0
ok() { echo "ok    $1"; }
bad() { echo "FAIL  $1"; failures=$((failures + 1)); }
expect() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (got '$2', wanted '$3')"; fi; }
shows() { case "$3" in *"$2"*) ok "$1" ;; *) bad "$1 (output lacks '$2')" ;; esac; }

mkdir -p "$work/scripts"
cp "$source_script" "$work/scripts/check-audit-pin.py"
printf 'theorem t : True := trivial\n' > "$work/Challenge.lean"
printf '{"theorem_names": ["t"]}\n' > "$work/comparator.json"

run() { # args... -> sets $out (stdout), $err (stderr) and $code
  out=$(cd "$work" && python3 -I scripts/check-audit-pin.py "$@" 2>"$work/err"); code=$?
  err=$(cat "$work/err")
}
field() { python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2]))' "$work/.audit-pin" "$1"; }

run
expect "no pin yet, not required, exits 0" "$code" 0
run --require
expect "no pin yet, required, exits 1" "$code" 1

run --record --drafter "Model B"
expect "recording without an auditor exits 2" "$code" 2
run --record --auditor "Model A"
expect "recording without a drafter exits 2" "$code" 2
shows "a missing drafter is explained" "--drafter is required" "$err"
expect "a refused recording writes no pin" "$([ -e "$work/.audit-pin" ] && echo present || echo absent)" absent

run --record --auditor "Model A" --drafter "Model B"
expect "recording with both names exits 0" "$code" 0
expect "the pin records the auditor" "$(field auditor)" "Model A"
expect "the pin records the drafter" "$(field drafter)" "Model B"
expect "different models are not a same-model audit" "$(field same_model_audit)" "False"
expect "different models give no warning" "$err" ""
run --require
expect "an unchanged statement passes the pin" "$code" 0

for pair in "Opus 5.5|opus 5.5" "Fable 5.2|claude-fable-5-2" "Opus 5.5|Opus 5.5 (fresh context)"; do
  run --record --auditor "${pair%%|*}" --drafter "${pair##*|}"
  expect "'${pair%%|*}' and '${pair##*|}' are recorded as a same-model audit" "$(field same_model_audit)" "True"
  shows "'${pair%%|*}' and '${pair##*|}' give a warning on standard error" "same model" "$err"
  expect "a same-model audit still records the pin" "$code" 0
done

run --record --auditor "Model A" --drafter "Model B"
printf 'theorem t : True := by trivial\n' > "$work/Challenge.lean"
run
expect "an edited statement fails the pin" "$code" 1
printf 'theorem t : True := trivial\n' > "$work/Challenge.lean"
printf '{"theorem_names": ["t", "u"]}\n' > "$work/comparator.json"
run
expect "an edited comparator.json fails the pin" "$code" 1

# A pin written before the drafter was recorded is still valid.
printf '{"theorem_names": ["t"]}\n' > "$work/comparator.json"
run --record --auditor "Model A" --drafter "Model B"
python3 -I -c 'import json,sys; p=sys.argv[1]; d=json.load(open(p)); d.pop("drafter"); d.pop("same_model_audit"); open(p,"w").write(json.dumps(d))' "$work/.audit-pin"
run --require
expect "an older pin without a drafter still passes" "$code" 0

# A pin that is not a JSON object is reported as invalid, with no traceback.
for bad_pin in '[]' '"text"' 'not json'; do
  printf '%s' "$bad_pin" > "$work/.audit-pin"
  run --require
  expect "a pin of $bad_pin fails" "$code" 1
  shows "  as an invalid pin" "invalid .audit-pin" "$err"
  case "$err" in *Traceback*) bad "  with no traceback" ;; *) ok "  with no traceback" ;; esac
done

# So is a pin nested too deeply to decode (a traceback on Python 3.9), one that is
# not UTF-8, and one whose digests are not strings. The pin is left as it was.
python3 -I -c 'import sys; open(sys.argv[1], "wb").write(b"[" * 2000 + b"]" * 2000)' "$work/pin.nested"
printf '\377\376\000' > "$work/pin.notutf8"
printf '{"challenge_sha256": null, "comparator_sha256": null}' > "$work/pin.nulls"
for name in nested notutf8 nulls; do
  cp "$work/pin.$name" "$work/.audit-pin"
  run --require
  expect "a $name pin fails" "$code" 1
  shows "  as an invalid pin" "invalid .audit-pin" "$err"
  case "$err" in *Traceback*) bad "  with no traceback" ;; *) ok "  with no traceback" ;; esac
  if cmp -s "$work/pin.$name" "$work/.audit-pin"; then ok "  and is left unchanged"; else bad "  and is left unchanged"; fi
done

# Each digest is checked on its own: null in one field, the right digest in the other.
for field in challenge_sha256 comparator_sha256; do
  run --record --auditor "Model A" --drafter "Model B"
  python3 -I -c 'import json,sys; p,f=sys.argv[1:]; d=json.load(open(p)); d[f]=None; open(p,"w").write(json.dumps(d))' "$work/.audit-pin" "$field"
  cp "$work/.audit-pin" "$work/pin.before"
  run --require
  expect "a pin with $field null fails" "$code" 1
  shows "  as an invalid pin" "invalid .audit-pin" "$err"
  case "$err" in *Traceback*) bad "  with no traceback" ;; *) ok "  with no traceback" ;; esac
  if cmp -s "$work/pin.before" "$work/.audit-pin"; then ok "  and is left unchanged"; else bad "  and is left unchanged"; fi
done

echo
if [ "$failures" -eq 0 ]; then echo "all passed"; else echo "$failures failed"; exit 1; fi
