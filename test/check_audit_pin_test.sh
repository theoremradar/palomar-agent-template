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

# A change to comments alone: told from a change to the code, and pinned without a new audit.
write() { printf '%s\n' "$@" > "$work/Challenge.lean"; }
base() { write 'module' '' '/-- The first theorem. -/' 'theorem t : True := trivial' '' '-- a note' 'def s : String := "a -- b"' "def c : Char := '\"'  -- a quote"; }
base
printf '{"theorem_names": ["t"]}\n' > "$work/comparator.json"
rm -f "$work/.audit-pin"
run --record --auditor "Model A" --drafter "Model B"
audited=$(field challenge_sha256)
expect "a new pin records the hash of the code outside comments" "$(field challenge_code_sha256 | wc -c | tr -d ' ')" 65
run --comments-only
expect "the pinned file itself is not a change" "$code" 0

write 'module' '' '/-- The first theorem, /- reworded -/ at more length.' 'It now runs over two lines. -/' 'theorem t : True := trivial' '-- another note' '' '' 'def s : String := "a -- b"' "def c : Char := '\"'  -- a mark"
run --comments-only
expect "reworded, added and removed comments are a change to comments alone" "$code" 0
shows "and the script says so" "Only comments changed" "$out"
run
expect "the plain check still fails on the changed file" "$code" 1
shows "and points to the way to pin it" "--record-comments" "$err"
run --record-comments --checker "Model C"
expect "pinning comments without naming the writer exits 2" "$code" 2
expect "and leaves the pin alone" "$(field challenge_sha256)" "$audited"
run --record-comments --writer "Model D" --checker "Model C"
expect "pinning a change to comments alone exits 0" "$code" 0
expect "the pin keeps the auditor of the statements" "$(field auditor)" "Model A"
expect "the pin keeps the hash of the file the audit read" "$(field audited_challenge_sha256)" "$audited"
expect "the pin names who checked the comments" "$(field comments_checker)" "Model C"
expect "the pin names who wrote them" "$(field comments_writer)" "Model D"
expect "the pin says the comments changed after the audit" "$(field comments_changed_after_audit)" "True"
expect "a different writer and checker give no warning" "$err" ""
run --require
expect "the new file then passes the pin" "$code" 0

write 'module' '/-- Reworded once more. -/' 'theorem t : True := trivial' 'def s : String := "a -- b"' "def c : Char := '\"'"
run --record-comments --writer "Fable 5.2" --checker "claude-fable-5-2"
expect "a second change to comments is pinned too" "$code" 0
expect "the audited file stays the first one" "$(field audited_challenge_sha256)" "$audited"
expect "a writer who is the checker is recorded" "$(field same_model_comment_check)" "True"
shows "and warned about" "same model" "$err"
pinned=$(field challenge_sha256)

refused() { # label, wanted exit code, then the file's lines
  local label=$1 want=$2; shift 2
  write "$@"
  run --comments-only
  expect "$label: --comments-only exits $want" "$code" "$want"
  run --record-comments --writer "Model D" --checker "Model C"
  expect "$label: nothing is pinned" "$(field challenge_sha256)" "$pinned"
  expect "$label: --record-comments does not exit 0" "$([ "$code" -ne 0 ] && echo refused)" refused
}
refused "a changed statement" 1 'module' '/-- Reworded. -/' 'theorem t : 1 = 1 := rfl' 'def s : String := "a -- b"' "def c : Char := '\"'"
refused "a changed string that looks like a comment" 1 'module' 'theorem t : True := trivial' 'def s : String := "a -- c"' "def c : Char := '\"'"
refused "code taken out of a comment" 1 'module' 'theorem t : True := trivial' 'def s : String := "a -- b"' "def c : Char := '\"'" 'theorem u : True := trivial'
refused "code that moved to another column" 1 'module' 'theorem t : True  := trivial' 'def s : String := "a -- b"' "def c : Char := '\"'"
refused "a comment within a line that changed length" 1 'module' 'theorem t : /- now longer -/ True := trivial' 'def s : String := "a -- b"' "def c : Char := '\"'"
refused "a comment mark right after another character" 2 'module' 'theorem t : True := trivial--x' 'def s : String := "a -- b"' "def c : Char := '\"'"
refused "an interpolated string" 2 'module' 'theorem t : True := trivial' 'def s : String := "a -- b"' "def c : Char := '\"'" 'def m (n : Nat) : String := s!"{n} -- {"x"}"'
refused "a block comment left open" 2 'module' 'theorem t : True := trivial' 'def s : String := "a -- b"' "def c : Char := '\"'" '/- never closed'
write 'module' '/-- Reworded once more. -/' 'theorem t : True := trivial' 'def s : String := "a -- b"' "def c : Char := '\"'"
printf '{"theorem_names": ["t", "u"]}\n' > "$work/comparator.json"
run --comments-only
expect "a changed comparator.json is never a change to comments" "$code" 1
printf '{"theorem_names": ["t"]}\n' > "$work/comparator.json"

# A pin written before the code hash was recorded: the audited file is looked up in git's history.
base
rm -f "$work/.audit-pin"
run --record --auditor "Model A" --drafter "Model B"
python3 -I -c 'import json,sys; p=sys.argv[1]; d=json.load(open(p)); d.pop("challenge_code_sha256"); open(p,"w").write(json.dumps(d))' "$work/.audit-pin"
write 'module' '/-- Reworded. -/' 'theorem t : True := trivial' 'def s : String := "a -- b"' "def c : Char := '\"'  -- a quote"
run --comments-only
expect "an older pin outside a git repository cannot be compared" "$code" 2
( cd "$work" && git init -q . && git config user.email t@example.invalid && git config user.name t && base && git add Challenge.lean && git commit -q -m audited ) >/dev/null 2>&1
write 'module' '/-- Reworded. -/' 'theorem t : True := trivial' 'def s : String := "a -- b"' "def c : Char := '\"'  -- a quote"
run --comments-only
expect "an older pin finds the audited file in git's history" "$code" 0
shows "and says which commit it compared with" "compared with commit" "$out"
run --record-comments --writer "Model D" --checker "Model C"
expect "and the change is pinned" "$code" 0
expect "with the code hash now in the pin" "$(field challenge_code_sha256 | wc -c | tr -d ' ')" 65

echo
if [ "$failures" -eq 0 ]; then echo "all passed"; else echo "$failures failed"; exit 1; fi
