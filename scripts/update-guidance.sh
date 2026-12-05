#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C

# Refresh this repository's guidance files from the latest tagged version of the
# template it was created from. It copies Markdown guidance only: the files matched
# by ALLOW_RE below, and nothing else. It never runs anything it downloads. Scripts are
# never copied: it says which of the template's are missing here or differ, and leaves them.
#
# Usage:
#   scripts/update-guidance.sh [--check] [--owner-approved --tag vX.Y.Z]
#                              [--template OWNER/NAME] [--tag vX.Y.Z] [--source-dir DIR]
#
#   --check           report what would happen; write nothing
#   --owner-approved  apply an update the owner has seen and agreed to (see exit code 3);
#                     needs --tag, so that only the version they saw is applied
#   --template        the template repository, if GitHub does not record one
#   --tag             a specific version tag instead of the latest
#   --source-dir      read the template's files from a local directory (tests, offline use)
#
# Exit codes:
#   0  already up to date, or updated and committed
#   3  the owner must see the difference first; nothing was written (also with --check)
#   1  error, including: no network, not signed in to gh, or the commit was refused
#      (a refused commit is undone, so nothing is left half-applied)
#
# A guidance file that exists only here (added locally, not part of the template) is
# never deleted or overwritten.
#
# The stops for the owner guard against a rule changing without their knowledge. They are
# not a defence against a hostile template: guidance is instructions, and any of it can
# steer an agent. That defence is the template repository protecting its version tags.

ALLOW_RE='^(AGENTS\.md|CLAUDE\.md|GEMINI\.md|CHANGELOG\.md|\.template-version|docs/PROTOCOL\.md|docs/COMPUTATIONAL-PROOFS\.md|\.claude/agents/[^/]+\.md|\.claude/rules/[^/]+\.md|\.agents/rules/[^/]+\.md|\.agents/skills/[^/]+/SKILL\.md)$'
COMMIT_PREFIX='Update template guidance to '

usage() { sed -n '5,31p' "$0" >&2; exit 1; }
need_value() { [ $# -ge 2 ] && [ -n "$2" ] || { echo "error: $1 needs a value" >&2; exit 1; }; }

check=0
approved=0
template=""
tag=""
source_dir=""
while [ $# -gt 0 ]; do
  case "$1" in
    --check) check=1; shift ;;
    --owner-approved) approved=1; shift ;;
    --template) need_value "$@"; template="$2"; shift 2 ;;
    --tag) need_value "$@"; tag="$2"; shift 2 ;;
    --source-dir) need_value "$@"; source_dir="$2"; shift 2 ;;
    *) usage ;;
  esac
done

if [ "$approved" -eq 1 ] && [ -z "$tag" ]; then
  echo "error: --owner-approved needs --tag, the version the owner reviewed" >&2
  exit 1
fi

root=$(git rev-parse --show-toplevel)
cd "$root"

tmp=$(mktemp -d "${TMPDIR:-/tmp}/update-guidance.XXXXXX")
trap 'rm -rf "$tmp"' EXIT

local_version=$(tr -d '[:space:]' < .template-version 2>/dev/null || true)
[ -n "$local_version" ] || local_version="0.0.0"

if [ -n "$source_dir" ]; then
  src=$(cd "$source_dir" && pwd)
else
  if [ -z "$template" ]; then
    # A failure here is an error to report, not "this repository has no template".
    if ! template=$(gh repo view --json templateRepository \
          -q '.templateRepository | if . == null then "" else "\(.owner.login)/\(.name)" end' 2>"$tmp/gh.err"); then
      echo "error: could not ask GitHub which template this repository came from" >&2
      echo "       (no network, a sandbox, or gh not signed in): $(tr '\n' ' ' < "$tmp/gh.err")" >&2
      exit 1
    fi
  fi
  if [ -z "$template" ]; then
    echo "No template is recorded for this repository (it is the template itself, or a fork). Nothing to do."
    exit 0
  fi
  # OWNER/NAME only: no extra slashes, no "." or ".." segments, nothing a URL could misread.
  if ! [[ "$template" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9._-]+$ ]] \
     || [[ "$template" == */. || "$template" == */.. || "$template" == *..* ]]; then
    echo "error: the template must look like OWNER/NAME (got: $template)" >&2
    exit 1
  fi
  url="https://github.com/$template"
  if [ -z "$tag" ]; then
    if ! refs=$(git ls-remote --tags --refs "$url" 'v*' 2>"$tmp/git.err"); then
      echo "error: could not list the tags of $url: $(tr '\n' ' ' < "$tmp/git.err")" >&2
      exit 1
    fi
    tag=$(printf '%s\n' "$refs" | sed 's|.*refs/tags/||' \
      | { grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' || true; } | sort -V | tail -1)
  fi
  if [ -z "$tag" ]; then
    echo "$template has no vX.Y.Z tag. Nothing to do."
    exit 0
  fi
  if ! git clone -q --depth 1 --branch "$tag" "$url" "$tmp/src" 2>"$tmp/clone.err"; then
    echo "error: could not fetch $tag from $url: $(tr '\n' ' ' < "$tmp/clone.err")" >&2
    exit 1
  fi
  src="$tmp/src"
fi

new_version=$(tr -d '[:space:]' < "$src/.template-version" 2>/dev/null || true)
if [ -z "$new_version" ]; then
  echo "error: the template has no .template-version" >&2
  exit 1
fi
label="v${new_version#v}"
if [ -n "$tag" ] && [ "$tag" != "$label" ]; then
  echo "error: tag $tag holds template version $new_version; they should match" >&2
  exit 1
fi

newest=$(printf '%s\n%s\n' "${local_version#v}" "${new_version#v}" | sort -V | tail -1)
if [ "$newest" = "${local_version#v}" ]; then
  echo "Up to date: this repository's guidance is $local_version; the template's latest is $new_version."
  exit 0
fi

# Guidance files in the template.
if git -C "$src" rev-parse --git-dir >/dev/null 2>&1; then
  git -C "$src" ls-files
else
  (cd "$src" && find . \( -type f -o -type l \) | sed 's|^\./||')
fi | { grep -E "$ALLOW_RE" || true; } | sort > "$tmp/new.txt"

while IFS= read -r f; do
  if [ -L "$src/$f" ]; then
    echo "error: the template's $f is a symbolic link; refusing to copy it" >&2
    exit 1
  fi
done < "$tmp/new.txt"

# Tracked guidance files here. Untracked ones are the owner's and are left alone,
# unless the template now has a file of the same name (caught as a local edit below).
git ls-files | { grep -E "$ALLOW_RE" || true; } | sort > "$tmp/local.txt"

: > "$tmp/changed.txt"
while IFS= read -r f; do
  if [ ! -f "$f" ] || ! cmp -s "$src/$f" "$f"; then echo "$f" >> "$tmp/changed.txt"; fi
done < "$tmp/new.txt"
comm -23 "$tmp/local.txt" "$tmp/new.txt" > "$tmp/gone.txt"

# Does this file carry a change made here since the last template update (or since the
# repository was created)? Prints the reason and returns 0 if so.
roots=$(git rev-list --max-parents=0 HEAD 2>/dev/null || true)
local_edit() { # file
  local file="$1" line sha subject what="EDIT"
  if [ ! -e "$file" ]; then
    # Never present here and never in history: simply a new file from the template.
    [ -n "$(git log -1 --format=%H -- "$file" 2>/dev/null || true)" ] || return 1
    what="DELETION"
  fi
  if [ -n "$(git status --porcelain -- "$file" 2>/dev/null)" ]; then
    echo "LOCAL $what, NOT COMMITTED: $file"
    return 0
  fi
  line=$(git log -1 --format='%H %s' -- "$file" 2>/dev/null || true)
  [ -n "$line" ] || return 1
  sha=${line%% *}; subject=${line#* }
  case " $roots " in *"$sha"*) return 1 ;; esac
  case "$subject" in "$COMMIT_PREFIX"*) return 1 ;; esac
  echo "LOCAL $what in commit $(printf '%s' "$sha" | cut -c1-7) ($subject): $file"
  return 0
}

# Files the template dropped are removed only if they came from the template unchanged.
: > "$tmp/removed.txt"
: > "$tmp/kept.txt"
while IFS= read -r f; do
  if local_edit "$f" >/dev/null; then echo "$f" >> "$tmp/kept.txt"; else echo "$f" >> "$tmp/removed.txt"; fi
done < "$tmp/gone.txt"

if [ ! -s "$tmp/changed.txt" ] && [ ! -s "$tmp/removed.txt" ]; then
  echo "Up to date: no guidance file differs from $label."
  exit 0
fi

# A section from its heading to the next "## " heading; "to_end" keeps going to the end of the file.
section() { # file heading [to_end]
  [ -f "$1" ] || return 0
  awk -v h="$2" -v to_end="${3:-}" \
    'index($0, h) == 1 { p = 1; print; next } p && /^## / && to_end == "" { exit } p { print }' "$1"
}

: > "$tmp/reasons.txt"
protected() { # label file heading [to_end]; an empty heading protects the whole file
  if [ -n "$3" ]; then
    section "$2" "$3" "${4:-}" > "$tmp/a.txt"
    section "$src/$2" "$3" "${4:-}" > "$tmp/b.txt"
  else
    cat "$2" > "$tmp/a.txt" 2>/dev/null || : > "$tmp/a.txt"
    cat "$src/$2" > "$tmp/b.txt" 2>/dev/null || : > "$tmp/b.txt"
  fi
  if ! cmp -s "$tmp/a.txt" "$tmp/b.txt"; then
    {
      echo "PROTECTED CHANGE: $1 ($2)"
      diff -u "$tmp/a.txt" "$tmp/b.txt" | sed '1,2d' || true
      echo
    } >> "$tmp/reasons.txt"
  fi
}
protected "how updates are run" AGENTS.md "## Template Updates"
protected "Hard Repository Invariants" AGENTS.md "## Hard Repository Invariants"
protected "Submission & Release Guardrails, and anything after them" AGENTS.md "## Submission & Release Guardrails" to_end
protected "the template update rule" docs/PROTOCOL.md "## Before Every Stage — Template Update"
protected "Stages 5 and 6" docs/PROTOCOL.md "## Stage 5" to_end
protected "the statement auditor's instructions" .claude/agents/statement-auditor.md ""

while IFS= read -r f; do
  local_edit "$f" >> "$tmp/reasons.txt" || true
done < "$tmp/changed.txt"

# Scripts are not guidance and are never copied. The new guidance may still name a script, or
# an option of one, that this repository does not have: say which of the template's scripts are
# missing here or differ, so that an agent learns it now and not in the middle of a stage.
scripts_report() {
  local f
  if git -C "$src" rev-parse --git-dir >/dev/null 2>&1; then
    git -C "$src" ls-files -- scripts
  else
    (cd "$src" && [ -d scripts ] && find scripts -type f | sed 's|^\./||')
  fi | sort > "$tmp/scripts.txt"
  : > "$tmp/scripts-missing.txt"
  : > "$tmp/scripts-differ.txt"
  while IFS= read -r f; do
    [ -f "$src/$f" ] && [ ! -L "$src/$f" ] || continue
    if [ ! -e "$f" ]; then echo "$f" >> "$tmp/scripts-missing.txt"
    elif ! cmp -s "$src/$f" "$f"; then echo "$f" >> "$tmp/scripts-differ.txt"; fi
  done < "$tmp/scripts.txt"
  [ -s "$tmp/scripts-missing.txt" ] || [ -s "$tmp/scripts-differ.txt" ] || return 0
  echo
  echo "Scripts are not part of an update: these stay as they are here. Compared with $label:"
  sed 's/^/  missing here  /' "$tmp/scripts-missing.txt"
  sed 's/^/  differs       /' "$tmp/scripts-differ.txt"
  echo "The guidance of $label may name a script, or an option of one, that is not here. Before a"
  echo "stage relies on one of these, read what that stage says for a repository with an earlier script."
}

echo "Template guidance $label is available (this repository has $local_version)."
echo "Files that would change:"
sed 's/^/  update  /' "$tmp/changed.txt"
sed 's/^/  remove  /' "$tmp/removed.txt"
sed 's/^/  keep    /; s/$/  (local file, not part of the template)/' "$tmp/kept.txt"
scripts_report

if [ -s "$tmp/reasons.txt" ] && [ "$approved" -eq 0 ]; then
  echo
  echo "The owner must see this before it is applied. Nothing was written."
  echo
  cat "$tmp/reasons.txt"
  echo "After the owner agrees, run: scripts/update-guidance.sh --owner-approved --tag $label"
  exit 3
fi

if [ "$check" -eq 1 ]; then
  echo
  echo "Check only: nothing was written."
  exit 0
fi

# Keep a copy of every path as it is now, so a refused commit can be undone exactly.
cat "$tmp/changed.txt" "$tmp/removed.txt" > "$tmp/paths.txt"
while IFS= read -r f; do
  if [ -e "$f" ]; then mkdir -p "$tmp/backup/$(dirname "$f")"; cp "$f" "$tmp/backup/$f"; fi
done < "$tmp/paths.txt"

while IFS= read -r f; do
  mkdir -p "$(dirname "$f")"
  cp "$src/$f" "$f"
done < "$tmp/changed.txt"
while IFS= read -r f; do
  git rm -q -f -- "$f"
done < "$tmp/removed.txt"

# Commit these paths only; anything else in the working tree stays as it is.
if [ -s "$tmp/changed.txt" ]; then tr '\n' '\0' < "$tmp/changed.txt" | xargs -0 git add --; fi
if ! tr '\n' '\0' < "$tmp/paths.txt" | xargs -0 git commit -q -m "${COMMIT_PREFIX}${label}" -- 2>"$tmp/commit.err"; then
  # Put every touched path back as it was, so a later run starts from a clean state.
  while IFS= read -r f; do
    git reset -q HEAD -- "$f" 2>/dev/null || true
    if [ -e "$tmp/backup/$f" ]; then mkdir -p "$(dirname "$f")"; cp "$tmp/backup/$f" "$f"; else rm -f "$f"; fi
  done < "$tmp/paths.txt"
  echo "error: the commit was refused, so the update was undone and nothing has changed:" >&2
  sed 's/^/       /' "$tmp/commit.err" >&2
  echo "       This is often a Git hook reporting a problem elsewhere in the working tree." >&2
  echo "       Fix that, then run this script again." >&2
  exit 1
fi

echo
echo "Updated and committed: ${COMMIT_PREFIX}${label}"
if [ -f CHANGELOG.md ]; then
  echo "What changed since $local_version:"
  awk -v v="${local_version#v}" '/^## / && $2 == v { exit } NR > 1 { print }' CHANGELOG.md
fi
