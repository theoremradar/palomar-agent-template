#!/usr/bin/env bash
set -euo pipefail

# Post-Palomar release script:
# 1. Checks that Palomar's public entry names this repository and the target commit
#    (scripts/palomar-monitor.py --registered), before anything else.
# 2. Validates .zenodo.json + CITATION.cff FROM THE TARGET COMMIT (not the working tree).
# 3. Verifies CI check runs on the target commit are non-empty and all "success".
# 4. Verifies an active Zenodo webhook exists on GitHub BEFORE creating the tag.
# 5. Tags the EXACT Palomar-registered commit A (`--target <commit>`), so the
#    Zenodo tarball matches Palomar's registered tree byte-for-byte.
# 6. Polls Zenodo's public API by exact title from commit A's .zenodo.json.
# 7. Says what is left, by looking (scripts/after-release.py): the Palomar entry in the record,
#    the links in this repository's files, the work in the owner's ORCID record.
#
# Usage:
#   scripts/release.sh <OWNER/REPO> <vX.Y.Z> <40-hex-registered-commit> --palomar-id <PALOMAR-ID>
#                      [--entry-version N] [--entry-not-public] [--confirm <vX.Y.Z>]
#
# The release is permanent, so the script asks for the tag to be typed before it creates anything,
# and refuses to run without a terminal. `--confirm`, with the tag repeated, stands for that answer:
# it is for an agent whose shell is not a terminal, after the owner has said yes to this release.
#
# `--palomar-id` names the entry that registered the commit; `--entry-version` its version, for a
# later version of an entry (default 1). The script stops if the public entry names another
# repository or commit. Palomar publishes an entry from 20 minutes to several hours after it is
# registered. Until then the script cannot check it, and stops with exit 3. `--entry-not-public`
# goes on without the check, and stands for the owner's word that this is the commit they
# registered. It is never a way past an entry that names another commit.
#
# Exit codes: 0 released (the last lines say whether Zenodo's record appeared in time); 3 nothing
# created, the entry is not public yet; 1 nothing created, a check failed; 2 the command line is wrong.

usage() {
  echo "Usage: $0 <OWNER/REPO> <vX.Y.Z> <40-hex-registered-commit> --palomar-id <PALOMAR-ID> [--entry-version N] [--entry-not-public] [--confirm <vX.Y.Z>]" >&2
  exit 2
}
need_value() { [ $# -ge 2 ] && [ -n "$2" ] || { echo "error: $1 needs a value" >&2; usage; }; }

[ $# -ge 3 ] || usage
repo="$1"
tag="$2"
target_sha="$3"
shift 3
confirmed=""
palomar_id=""
entry_version=1
entry_not_public=0
while [ $# -gt 0 ]; do
  case "$1" in
    --confirm)
      need_value "$@"
      if [ "$2" != "$tag" ]; then
        echo "error: --confirm must repeat the tag exactly: got '$2', the tag is '$tag'" >&2
        exit 2
      fi
      confirmed="$2"; shift 2 ;;
    --palomar-id) need_value "$@"; palomar_id="$2"; shift 2 ;;
    --entry-version) need_value "$@"; entry_version="$2"; shift 2 ;;
    --entry-not-public) entry_not_public=1; shift ;;
    *) usage ;;
  esac
done
if [ -z "$palomar_id" ]; then
  echo "error: --palomar-id is required: the ID of the Palomar entry that registered this commit," >&2
  echo "  such as PALOMAR-2026-01-31-000001. The script checks the public entry before it creates anything." >&2
  exit 2
fi
if ! [[ "$palomar_id" =~ ^PALOMAR-[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{6}$ ]]; then
  echo "error: --palomar-id must look like PALOMAR-YYYY-MM-DD-NNNNNN, got $palomar_id" >&2
  exit 2
fi
if ! [[ "$entry_version" =~ ^[1-9][0-9]*$ ]]; then
  echo "error: --entry-version must be a whole number from 1, got $entry_version" >&2
  exit 2
fi
# OWNER/NAME only, as GitHub and Palomar's entry write it: no extra slashes, no "." or ".." segments,
# and nothing that starts with "-", which a command it is passed to would read as an option.
if ! [[ "$repo" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9._-]+$ ]] \
   || [[ "$repo" == */. || "$repo" == */.. || "$repo" == *..* ]]; then
  echo "error: the repository must look like OWNER/NAME, got '$repo'" >&2
  exit 2
fi

if ! [[ "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "error: tag must look like v1.0.0, got $tag" >&2
  exit 2
fi
if ! [[ "$target_sha" =~ ^[0-9a-f]{40}$ ]]; then
  echo "error: target commit must be a full 40-character lowercase SHA" >&2
  exit 2
fi

root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"

if ! git cat-file -e "${target_sha}^{commit}" 2>/dev/null; then
  echo "error: commit $target_sha not found in local git history (fetch/pull first)" >&2
  exit 1
fi

echo "==> Checking that Palomar entry $palomar_id v$entry_version names $repo at $target_sha"
entry_status=0
python3 "$root/scripts/palomar-monitor.py" --registered "$palomar_id" --version "$entry_version" \
  --expect-repo "$repo" --expect-commit "$target_sha" || entry_status=$?
case "$entry_status" in
  0) echo "PASS: the public entry names this repository and commit." ;;
  3)
    if [ "$entry_not_public" -eq 1 ]; then
      echo "NOT CHECKED: $palomar_id v$entry_version is not public yet. Going on with --entry-not-public,"
      echo "  on the owner's word that $target_sha is the commit they registered."
    else
      echo "Nothing was created: $palomar_id v$entry_version is not public yet, so this script cannot check" >&2
      echo "that it names $target_sha. Show the owner this commit and ask whether it is the one they registered:" >&2
      echo "  $(git log -1 --format='%H %s' "$target_sha")" >&2
      echo "Only on their yes, run the same command again with --entry-not-public." >&2
      echo "Otherwise wait for the entry to be public and run it again as it is." >&2
      exit 3
    fi ;;
  4)
    echo "FAIL: the public entry does not name $repo at $target_sha (above). Nothing was created." >&2
    echo "Release the commit the entry names. For a later version of the entry, give its --entry-version." >&2
    exit 1 ;;
  2)
    echo "FAIL: scripts/palomar-monitor.py did not take the check, and nothing was created. A copy from" >&2
    echo "before template 0.21.0 has no --expect-commit: copy scripts/palomar-monitor.py from the template." >&2
    exit 1 ;;
  *)
    echo "FAIL: Palomar could not be asked about $palomar_id (above). Nothing was created; try again later." >&2
    exit 1 ;;
esac

tmpdir=$(mktemp -d "${TMPDIR:-/tmp}/palomar-release.XXXXXX")
trap 'rm -rf "$tmpdir"' EXIT

echo "==> Extracting metadata files from exact commit $target_sha"
git archive "$target_sha" .zenodo.json CITATION.cff formalization.yaml scripts/validate-zenodo.py | tar -x -C "$tmpdir"

echo "==> Validating .zenodo.json and CITATION.cff from commit $target_sha against $tag"
python3 "$tmpdir/scripts/validate-zenodo.py" --tag "$tag"

title=$(python3 - "$tmpdir/.zenodo.json" <<'PY'
import json, sys
print(json.load(open(sys.argv[1], encoding="utf-8"))["title"])
PY
)

echo "==> Verifying CI check runs on $repo@$target_sha"
ci_ok=$(gh api "repos/${repo}/commits/${target_sha}/check-runs" \
  --jq '[.check_runs[].conclusion] | (length > 0) and all(. == "success")')
if [ "$ci_ok" != "true" ]; then
  echo "FAIL: CI check runs on $repo@$target_sha are not all successful (got: $ci_ok)" >&2
  exit 1
fi
echo "PASS: all CI check runs on $target_sha succeeded."

echo "==> Checking that Zenodo webhook is active on $repo"
hooks=$(gh api "repos/${repo}/hooks" 2>&1) || {
  echo "error: could not inspect webhooks on $repo (requires admin:repo_hook / repo scope): $hooks" >&2
  exit 1
}
if ! printf '%s' "$hooks" | python3 -c 'import json,sys; hs=json.load(sys.stdin); sys.exit(0 if any("zenodo.org" in str(h.get("config",{}).get("url","")) and h.get("active") for h in hs) else 1)'; then
  echo "FAIL: No active Zenodo webhook found on $repo!" >&2
  echo "Enable this repository in https://zenodo.org/account/settings/github/ BEFORE tagging." >&2
  exit 1
fi
echo "PASS: active Zenodo webhook confirmed."

if [ -f "$root/.palomar/outreach.json" ] && [ -f "$tmpdir/formalization.yaml" ]; then
  python3 "$root/scripts/author-contact.py" status --check-yaml "$tmpdir/formalization.yaml" || true
fi

echo
echo "Ready to publish a permanent public release (and trigger Zenodo DOI minting):"
echo "  Repository: $repo"
echo "  Tag:        $tag"
echo "  Commit:     $target_sha"
echo "  Title:      $title"
echo
# The four lines above come before this refusal on purpose: where there is no terminal, a run
# without --confirm is the check, and those lines are what the owner is shown and asked about.
if [ -z "$confirmed" ] && [ ! -t 0 ]; then
  echo "Nothing was created: the script asks for the tag to be typed, and there is no terminal to type it in." >&2
  echo "Stop here. Show the owner the four lines above and ask whether to publish this release." >&2
  echo "Pass --confirm $tag only after they answer yes to that question, in this conversation." >&2
  exit 1
fi
if [ -n "$confirmed" ]; then
  echo "Confirmed with --confirm $confirmed."
else
  read -r -p "Type '$tag' to confirm creating this release: " confirm
  if [ "$confirm" != "$tag" ]; then
    echo "Aborted."
    exit 1
  fi
fi

echo "==> Creating GitHub release $tag targeting exact commit $target_sha"
gh release create "$tag" \
  --repo "$repo" \
  --target "$target_sha" \
  --title "$tag" \
  --notes "Machine-checked Lean 4 formalization archived at commit \`${target_sha}\`."

echo "==> Polling Zenodo for newly minted DOI by title (up to 3 minutes)..."
escaped_title=$(python3 - "$title" <<'PY'
import sys
print(sys.argv[1].replace("\\", "\\\\").replace('"', '\\"'))
PY
)
resp_file="$tmpdir/zenodo-response.json"
for attempt in $(seq 1 18); do
  sleep 10
  doi=""
  if curl -fsSL -G "https://zenodo.org/api/records" \
    --data-urlencode "q=metadata.title:\"${escaped_title}\"" \
    --data-urlencode "all_versions=true" \
    --data-urlencode "sort=mostrecent" \
    --data-urlencode "size=5" \
    -o "$resp_file" 2>/dev/null; then
    doi=$(python3 - "$resp_file" "$tag" "$title" <<'PY' || true
import json, sys
resp_path, tag, expected_title = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    with open(resp_path, encoding="utf-8") as fh:
        hits = json.load(fh).get("hits", {}).get("hits", [])
except Exception:
    raise SystemExit(0)
for h in hits:
    meta = h.get("metadata", {})
    ver = str(meta.get("version", ""))
    if meta.get("title") == expected_title and ver in (tag, tag.lstrip("v")):
        print(h.get("doi", ""), h.get("conceptdoi", ""))
        raise SystemExit(0)
PY
)
  fi
  if [ -n "${doi// /}" ]; then
    echo "Zenodo record minted."
    echo "  DOI of this version: ${doi%% *}"
    echo "  All-versions DOI:    ${doi##* }"
    echo
    # What is left is looked up, not listed: after a later release the files already carry the
    # links, and usually nothing is. The check reads public pages only and changes nothing. If it
    # cannot run, the full list is printed, as before 0.19.0.
    left=0
    python3 "$root/scripts/after-release.py" --tag "$tag" --palomar-id "$palomar_id" --record-file "$resp_file" || left=$?
    if [ "$left" -ne 0 ] && [ "$left" -ne 3 ]; then
      echo "What is left could not be looked up. In full (docs/PROTOCOL.md, Stage 6, from step 3):"
      echo "  1. Zenodo record (owner): edit the metadata, no new version, and add the Palomar entry"
      echo "     as a related identifier (Is documented by, URL), unless the record already has it."
      echo "  2. Commit B, untagged, on main, unless the files already have them: the Palomar entry and"
      echo "     the all-versions DOI as links in README.md, the Palomar entry in .zenodo.json, and"
      echo "     this top-level line in CITATION.cff:"
      # The all-versions DOI is the second of the two just printed.
      echo "       doi: ${doi##* }"
      echo "  3. ORCID (owner): add the all-versions DOI as a Software work, unless the record has it."
      echo "     Stage 6 lists the field values."
    fi
    echo "Then: offer the optional note to the paper's authors, and close the run (Stage 6, steps 4 and 5)."
    exit 0
  fi
  echo "  waiting... (${attempt}/18)"
done

echo "Release $tag created, but Zenodo DOI did not appear within 3 minutes. Check https://zenodo.org/account/settings/github/."
