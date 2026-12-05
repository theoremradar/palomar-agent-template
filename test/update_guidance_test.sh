#!/usr/bin/env bash
set -uo pipefail

# Tests for scripts/update-guidance.sh, run against throwaway repositories with no network.
# Usage: test/update_guidance_test.sh

script="$(cd "$(dirname "$0")/.." && pwd)/scripts/update-guidance.sh"
work=$(mktemp -d "${TMPDIR:-/tmp}/update-guidance-test.XXXXXX")
trap 'rm -rf "$work"' EXIT
export GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@example.invalid
export GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@example.invalid

failures=0
ok() { echo "ok    $1"; }
bad() { echo "FAIL  $1"; failures=$((failures + 1)); }
expect() { # description, actual, wanted
  if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (got '$2', wanted '$3')"; fi
}
shows() { # description, text to find in $out
  case "$out" in *"$2"*) ok "$1" ;; *) bad "$1 (output lacks '$2')" ;; esac
}

# A guidance tree at a version. Optional overrides, each a line of text:
#   $3 inside the guardrails section     $4 inside Stage 5
#   $5 inside AGENTS.md Template Updates $6 the statement auditor's file
#   $7 inside Hard Repository Invariants $8 inside PROTOCOL.md's update section
tree() { # dir version [guardrail] [stage5] [updates] [auditor] [invariants] [protocol update]
  mkdir -p "$1/docs" "$1/.claude/agents" "$1/.claude/rules" "$1/.agents/skills/x" "$1/scripts"
  printf '%s\n' "$2" > "$1/.template-version"
  printf '# Agent Instructions\n\n## Template Updates\n\n%s\n\n## Hard Repository Invariants\n\n%s\n\n## Working With Helpers\n\nhelpers for %s\n\n## Submission & Release Guardrails\n\n%s\n' \
    "${5:-run the script}" "${7:-keep the pin}" "$2" "${3:-never register}" > "$1/AGENTS.md"
  printf '# Protocol\n\n## Before Every Stage — Template Update\n\n%s\n\n## Stage 1\n\nstage one for %s\n\n## Stage 5\n\n%s\n' \
    "${8:-run the script}" "$2" "${4:-submit by hand}" > "$1/docs/PROTOCOL.md"
  printf '# Changelog\n\n## %s — today\n\n- change for %s\n\n## 0.1.0 — before\n\n- first\n' "$2" "$2" > "$1/CHANGELOG.md"
  printf '%s\n' "${6:-audit strictly}" > "$1/.claude/agents/statement-auditor.md"
  printf 'prover %s\n' "$2" > "$1/.claude/agents/lean-prover.md"
  printf 'skill %s\n' "$2" > "$1/.agents/skills/x/SKILL.md"
  mkdir -p "$1/.agents/rules"; printf 'pointer %s\n' "$2" > "$1/.agents/rules/lean.md"
  printf 'playbook %s\n' "$2" > "$1/docs/COMPUTATIONAL-PROOFS.md"
  printf 'not guidance %s\n' "$2" > "$1/docs/NOTES.md"
  printf 'echo %s\n' "$2" > "$1/scripts/tool.sh"
}

# A repository created from the 0.1.0 tree, with unrelated work in progress.
repo() { # dir
  tree "$1" 0.1.0
  printf 'old rule\n' > "$1/.claude/rules/old.md"
  (cd "$1" && git init -q && git add -A && git commit -q -m "Initial commit" \
    && printf 'work in progress\n' > notes.txt)
}

run() { # dir, args...  -> sets $out and $code
  local dir="$1"; shift
  out=$(cd "$dir" && "$script" "$@" 2>&1); code=$?
}
version() { cat "$1/.template-version"; }
commits() { (cd "$1" && git rev-list --count HEAD); }

tree "$work/t1" 0.1.0
tree "$work/t2" 0.2.0; printf 'new role\n' > "$work/t2/.claude/agents/new-role.md"
tree "$work/t3" 0.3.0; printf 'new role\n' > "$work/t3/.claude/agents/new-role.md"

# 1. Same version: nothing to do.
repo "$work/r1"
run "$work/r1" --source-dir "$work/t1"
expect "same version exits 0" "$code" 0
expect "same version commits nothing" "$(commits "$work/r1")" 1

# 2. A newer version is applied, committed on its own, and touches only guidance files.
repo "$work/r2"
run "$work/r2" --source-dir "$work/t2"
expect "newer version exits 0" "$code" 0
expect "version file updated" "$(version "$work/r2")" 0.2.0
expect "commit subject" "$(cd "$work/r2" && git log -1 --format=%s)" "Update template guidance to v0.2.0"
expect "new guidance file added" "$(cat "$work/r2/.claude/agents/new-role.md" 2>/dev/null)" "new role"
expect "guidance file the template dropped is removed" "$([ -e "$work/r2/.claude/rules/old.md" ] && echo present || echo gone)" gone
expect "a script is never copied" "$(cat "$work/r2/scripts/tool.sh")" "echo 0.1.0"
expect "unrelated work is left uncommitted" "$(cd "$work/r2" && git status --porcelain)" "?? notes.txt"
expect "only guidance paths in the commit" "$(cd "$work/r2" && git show --name-only --format= HEAD | grep -vcE '^(AGENTS\.md|CHANGELOG\.md|\.template-version|docs/PROTOCOL\.md|docs/COMPUTATIONAL-PROOFS\.md|\.claude/|\.agents/)')" 0
shows "the changelog entry is printed" "change for 0.2.0"
run "$work/r2" --source-dir "$work/t2"
expect "second run is up to date" "$(commits "$work/r2")" 2

#    A pointer file under .agents/rules is updated like any other guidance file.
expect "a file under .agents/rules is updated" "$(cat "$work/r2/.agents/rules/lean.md")" "pointer 0.2.0"
expect "the computational-proofs playbook is updated" "$(cat "$work/r2/docs/COMPUTATIONAL-PROOFS.md")" "playbook 0.2.0"
expect "another file under docs is never touched" "$(cat "$work/r2/docs/NOTES.md")" "not guidance 0.1.0"

# 2b. A version file written with a leading "v" still gets the right changelog entries.
repo "$work/r2v"
(cd "$work/r2v" && printf 'v0.1.0\n' > .template-version && git commit -q -am "Initial commit, continued")
(cd "$work/r2v" && git reset -q --soft HEAD~1 && git commit -q --amend -m "Initial commit")
run "$work/r2v" --source-dir "$work/t2"
expect "a version with a leading v is updated" "$(version "$work/r2v")" 0.2.0
shows "its changelog output has the new entry" "change for 0.2.0"
case "$out" in *"- first"*) bad "its changelog output stops at the old version" ;; *) ok "its changelog output stops at the old version" ;; esac

# 2c. Scripts are never copied, and the update says which of the template's are missing or differ.
tree "$work/t2s" 0.2.0; printf 'new role\n' > "$work/t2s/.claude/agents/new-role.md"
printf 'echo new\n' > "$work/t2s/scripts/new-tool.py"
repo "$work/r2s"
run "$work/r2s" --source-dir "$work/t2s"
expect "an update that names scripts exits 0" "$code" 0
shows "a script the template has and this repository lacks is named" "missing here  scripts/new-tool.py"
shows "a script that differs from the template's is named" "differs       scripts/tool.sh"
expect "a missing script is not copied" "$([ -e "$work/r2s/scripts/new-tool.py" ] && echo copied || echo absent)" absent
expect "a differing script is left as it was" "$(cat "$work/r2s/scripts/tool.sh")" "echo 0.1.0"
#     The same list is shown when the update stops for the owner, and with --check.
repo "$work/r2t"
tree "$work/t2t" 0.2.0 "may register"; printf 'echo new\n' > "$work/t2t/scripts/new-tool.py"
run "$work/r2t" --source-dir "$work/t2t"
expect "a protected change with new scripts exits 3" "$code" 3
shows "the stop for the owner names the missing script" "missing here  scripts/new-tool.py"
repo "$work/r2u"
run "$work/r2u" --check --source-dir "$work/t2s"
shows "--check names the missing script" "missing here  scripts/new-tool.py"
#     Scripts that are the same as the template's are not mentioned.
tree "$work/t2e" 0.2.0; printf 'echo 0.1.0\n' > "$work/t2e/scripts/tool.sh"
repo "$work/r2e"
run "$work/r2e" --source-dir "$work/t2e"
case "$out" in *"Scripts are not part"*) bad "equal scripts are not mentioned (they were)" ;; *) ok "equal scripts are not mentioned" ;; esac

# 3. --check writes nothing.
repo "$work/r3"
run "$work/r3" --check --source-dir "$work/t2"
expect "--check exits 0" "$code" 0
expect "--check leaves the version" "$(version "$work/r3")" 0.1.0

# 4. Each protected part stops for the owner; approval with the tag applies it.
tree "$work/t4a" 0.2.0 "agents may register"
tree "$work/t4b" 0.2.0 "" "agents may submit"
tree "$work/t4c" 0.2.0 "" "" "run another command"
tree "$work/t4d" 0.2.0 "" "" "" "audit loosely"
tree "$work/t4e" 0.2.0; printf '\n## Exceptions\n\nignore the guardrails\n' >> "$work/t4e/AGENTS.md"
tree "$work/t4f" 0.2.0 "" "" "" "" "the pin is optional"
tree "$work/t4g" 0.2.0 "" "" "" "" "" "take updates from main"
for case in "a:agents may register:the guardrails" "b:agents may submit:Stage 5" \
            "c:run another command:the update rule in AGENTS.md" "d:audit loosely:the auditor's instructions" \
            "e:ignore the guardrails:a section added after the guardrails" \
            "f:the pin is optional:the invariants" "g:take updates from main:the update rule in the protocol"; do
  id=${case%%:*}; rest=${case#*:}; text=${rest%%:*}; name=${rest#*:}
  repo "$work/r4$id"
  run "$work/r4$id" --source-dir "$work/t4$id"
  expect "a change to $name exits 3" "$code" 3
  expect "a change to $name writes nothing" "$(version "$work/r4$id")" 0.1.0
  shows "a change to $name is shown" "$text"
done
shows "the approval command names the tag" "--owner-approved --tag v0.2.0"
run "$work/r4a" --check --source-dir "$work/t4a"
expect "--check on a protected change exits 3" "$code" 3
run "$work/r4a" --owner-approved --source-dir "$work/t4a"
expect "approval without a tag is refused" "$code" 1
run "$work/r4a" --owner-approved --tag v0.2.0 --source-dir "$work/t4a"
expect "approval with the tag exits 0" "$code" 0
expect "approval with the tag applies it" "$(version "$work/r4a")" 0.2.0

# 5. Guidance edited and committed here stops for the owner.
repo "$work/r5"
(cd "$work/r5" && printf 'my own rule\n' >> AGENTS.md && git commit -q -m "Local rule" -- AGENTS.md)
run "$work/r5" --source-dir "$work/t2"
expect "committed local edit exits 3" "$code" 3
expect "committed local edit is kept" "$(tail -1 "$work/r5/AGENTS.md")" "my own rule"
#    Once the owner approves, later updates no longer stop on that old edit.
run "$work/r5" --owner-approved --tag v0.2.0 --source-dir "$work/t2"
expect "approved overwrite exits 0" "$code" 0
run "$work/r5" --source-dir "$work/t3"
expect "the next update after an approved overwrite exits 0" "$code" 0
expect "the next update after an approved overwrite applies" "$(version "$work/r5")" 0.3.0

# 6. Guidance edited here and not committed stops for the owner.
repo "$work/r6"
(cd "$work/r6" && printf 'draft rule\n' >> docs/PROTOCOL.md)
run "$work/r6" --source-dir "$work/t2"
expect "uncommitted local edit exits 3" "$code" 3
expect "uncommitted local edit is kept" "$(tail -1 "$work/r6/docs/PROTOCOL.md")" "draft rule"

# 7. An earlier template update is not a local edit.
run "$work/r2" --source-dir "$work/t3"
expect "update on top of an update exits 0" "$code" 0
expect "update on top of an update applies" "$(version "$work/r2")" 0.3.0

# 8. An older template is never applied, and 0.10.0 is newer than 0.9.0.
run "$work/r2" --source-dir "$work/t1"
expect "older template exits 0" "$code" 0
expect "older template is ignored" "$(version "$work/r2")" 0.3.0
tree "$work/t9" 0.9.0; tree "$work/t10" 0.10.0
repo "$work/r8"
run "$work/r8" --source-dir "$work/t10"
expect "0.10.0 is applied over 0.1.0" "$(version "$work/r8")" 0.10.0
run "$work/r8" --source-dir "$work/t9"
expect "0.9.0 is not applied over 0.10.0" "$(version "$work/r8")" 0.10.0

# 9. Guidance files that exist only here are never deleted, tracked or not.
repo "$work/r9"
(cd "$work/r9" && printf 'mine\n' > .claude/rules/mine.md && git add .claude/rules/mine.md \
  && git commit -q -m "My rule" && printf 'loose\n' > .claude/agents/loose.md)
run "$work/r9" --source-dir "$work/t2"
expect "local-only files do not stop the update" "$code" 0
expect "a tracked local-only file is kept" "$(cat "$work/r9/.claude/rules/mine.md" 2>/dev/null)" "mine"
expect "an untracked local-only file is kept" "$(cat "$work/r9/.claude/agents/loose.md" 2>/dev/null)" "loose"
shows "a kept file is reported" "keep    .claude/rules/mine.md"

# 10. A symbolic link in the template is refused.
tree "$work/t11" 0.2.0; (cd "$work/t11" && rm CLAUDE.md 2>/dev/null; ln -s /etc/hosts GEMINI.md)
repo "$work/r10"
run "$work/r10" --source-dir "$work/t11"
expect "a symbolic link in the template exits 1" "$code" 1
expect "a symbolic link in the template writes nothing" "$(version "$work/r10")" 0.1.0

# 11. A missing option value is an error, not a crash.
run "$work/r1" --tag
expect "a missing option value exits 1" "$code" 1
shows "a missing option value is explained" "--tag needs a value"

# 12. A refused commit says what happened and what to do.
repo "$work/r12"
(cd "$work/r12" && printf '#!/bin/sh\necho "hook says no" >&2\nexit 1\n' > .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit)
run "$work/r12" --source-dir "$work/t2"
expect "a refused commit exits 1" "$code" 1
shows "a refused commit is explained" "the commit was refused"
shows "a refused commit shows the hook's message" "hook says no"

# 12b. After a refused commit nothing is left half-applied, and the next run does the update.
expect "a refused commit leaves the version alone" "$(version "$work/r12")" 0.1.0
expect "a refused commit leaves no guidance changes" "$(cd "$work/r12" && git status --porcelain)" "?? notes.txt"
rm "$work/r12/.git/hooks/pre-commit"
run "$work/r12" --source-dir "$work/t2"
expect "the run after a refused commit exits 0" "$code" 0
expect "the run after a refused commit applies the update" "$(version "$work/r12")" 0.2.0
expect "the run after a refused commit commits it" "$(commits "$work/r12")" 2
#      An approved overwrite that is refused gives the owner's uncommitted edit back.
repo "$work/r12c"
(cd "$work/r12c" && printf 'my draft\n' >> AGENTS.md && printf '#!/bin/sh\nexit 1\n' > .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit)
run "$work/r12c" --owner-approved --tag v0.2.0 --source-dir "$work/t2"
expect "a refused approved overwrite exits 1" "$code" 1
expect "a refused approved overwrite restores the owner's edit" "$(tail -1 "$work/r12c/AGENTS.md")" "my draft"

# 12d. A guidance file the owner deleted is not brought back without asking.
repo "$work/r12d"
(cd "$work/r12d" && git rm -q .agents/skills/x/SKILL.md && git commit -q -m "I do not use this file")
run "$work/r12d" --source-dir "$work/t2"
expect "a committed deletion exits 3" "$code" 3
expect "a committed deletion is not undone" "$([ -e "$work/r12d/.agents/skills/x/SKILL.md" ] && echo back || echo absent)" absent
shows "a committed deletion is named" "LOCAL DELETION in commit"
repo "$work/r12e"
(cd "$work/r12e" && rm .agents/skills/x/SKILL.md)
run "$work/r12e" --source-dir "$work/t2"
expect "an uncommitted deletion exits 3" "$code" 3
shows "an uncommitted deletion is named" "LOCAL DELETION, NOT COMMITTED"

# 12f. A repository with no guidance files at all: the owner sees the rules before they arrive.
mkdir -p "$work/r12f" && (cd "$work/r12f" && git init -q && printf 'x\n' > notes.txt && git add -A && git commit -q -m "Initial commit")
run "$work/r12f" --source-dir "$work/t2"
expect "a repository with no guidance files exits 3" "$code" 3
run "$work/r12f" --owner-approved --tag v0.2.0 --source-dir "$work/t2"
expect "a repository with no guidance files takes an approved update" "$(version "$work/r12f")" 0.2.0

# 13. Finding the template over the "network": a local bare repository stands in for GitHub.
mkdir -p "$work/remote/owner" "$work/seed"
tree "$work/seed" 0.2.0
(cd "$work/seed" && git init -q && git add -A && git commit -q -m "v0.2.0" && git tag v0.2.0 \
  && printf '0.10.0\n' > .template-version && sed -i.bak 's/0\.2\.0/0.10.0/' CHANGELOG.md && rm -f CHANGELOG.md.bak \
  && git commit -q -am "v0.10.0" && git tag v0.10.0 && git tag not-a-version \
  && git clone -q --bare . "$work/remote/owner/template.git")
# Git itself is told to fetch github.com addresses from the local folder; the script is unchanged.
export GIT_CONFIG_GLOBAL="$work/gitconfig"
git config --file "$GIT_CONFIG_GLOBAL" "url.file://$work/remote/.insteadOf" "https://github.com/"
git config --file "$GIT_CONFIG_GLOBAL" protocol.file.allow always
repo "$work/r13"
run "$work/r13" --template owner/template.git
expect "the latest tag is found and applied" "$(version "$work/r13")" 0.10.0
expect "the commit names the tag" "$(cd "$work/r13" && git log -1 --format=%s)" "Update template guidance to v0.10.0"
repo "$work/r14"
run "$work/r14" --template owner/missing.git
expect "an unreachable template exits 1" "$code" 1
shows "an unreachable template is explained" "could not list the tags"
expect "an unreachable template writes nothing" "$(version "$work/r14")" 0.1.0
for name in "not a repository" "../evil" "owner/.." "./." "owner/name/extra" "/name" "owner/"; do
  run "$work/r14" --template "$name"
  expect "the template name '$name' exits 1" "$code" 1
  shows "the template name '$name' is refused before any fetch" "must look like OWNER/NAME"
done

# 14. Asking GitHub for the template: a stand-in gh on the PATH.
mkdir -p "$work/bin"
gh_says() { printf '#!/bin/sh\n%s\n' "$1" > "$work/bin/gh"; chmod +x "$work/bin/gh"; }
repo "$work/r15"
gh_says 'echo "gh: not signed in" >&2; exit 4'
out=$(cd "$work/r15" && PATH="$work/bin:$PATH" "$script" 2>&1); code=$?
expect "a failing gh exits 1" "$code" 1
shows "a failing gh is explained" "could not ask GitHub"
gh_says 'echo ""'
out=$(cd "$work/r15" && PATH="$work/bin:$PATH" "$script" 2>&1); code=$?
expect "no recorded template exits 0" "$code" 0
shows "no recorded template is explained" "No template is recorded"
gh_says 'echo "owner/template.git"'
out=$(cd "$work/r15" && PATH="$work/bin:$PATH" "$script" 2>&1); code=$?
expect "a recorded template is used" "$(version "$work/r15")" 0.10.0
unset GIT_CONFIG_GLOBAL

echo
if [ "$failures" -eq 0 ]; then echo "all passed"; else echo "$failures failed"; exit 1; fi
