#!/usr/bin/env python3
"""Read-only Palomar submission monitor, readiness checker, and entry verifier.

Uses strictly read-only GET requests against documented Palomar routes:
  GET https://submit.palomar-registry.org/api/submission
  GET https://submit.palomar-registry.org/api/review
  GET https://data.palomar-registry.org/versions/<ID>.json
  GET https://data.palomar-registry.org/entries/<ID>-v<N>.json

Never mutates submission state. Registration is always done by a person on the
Palomar status page.

`--save-link` is how the owner hands over the status link: it asks for the link without
showing it, asks Palomar once whether the link is good (the same GET /api/submission), and
keeps it in .palomar/token, which Git ignores. The link is never printed.

`--registered <ID>` exits 0 when the public entry is found, 3 while registration is under way
(the entry is not public yet), and 1 when Palomar cannot be asked. With `--expect-repo` or
`--expect-commit` it also exits 4 when the entry names another repository or commit.
"""
from __future__ import annotations

import argparse
import datetime
import getpass
import hashlib
import http.client
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

SUBMIT_BASE = "https://submit.palomar-registry.org"
DATA_BASE = "https://data.palomar-registry.org"
USER_AGENT = "palomar-agent-template/1.0"

SETTLED_STATUSES = {
    "registered",
    "withdrawn",
    "verification-failed",
    "verification-error",
    "review-failed",
    "dispatch-lost",
}
SLOW_POLL_STATUSES = {"awaiting-review", "review-ready"}
PALOMAR_ID_RE = re.compile(r"^PALOMAR-\d{4}-\d{2}-\d{2}-\d{6}$")
STATUS_LINK_RE = re.compile(r"https://submit\.palomar-registry\.org/s#[^\s\"'}\]]+")
# What --save-link keeps: one line, the status page's address or the part of it after "#", and
# that part in plain ASCII with no "#" of its own. So nothing that is kept can break a request
# header or hide from the redaction. This only keeps other text out of the file; whether the link
# is good is Palomar's answer, asked straight after.
LINK_FORM_RE = re.compile(r"(?:https://submit\.palomar-registry\.org/s#)?[A-Za-z0-9._~+/=-]{16,}", re.ASCII)
SAVE_PROMPT = "Paste the Palomar status link (nothing shows as you paste), then press Enter: "

REGISTRATION_UNDER_WAY_MSG = (
    "Registration is under way. The record appears once Palomar merges the change; "
    "this has taken from 20 minutes to several hours."
)


def redact(text: str, secrets: list[str]) -> str:
    out = STATUS_LINK_RE.sub("<REDACTED>", str(text))
    for secret in secrets:
        if secret:
            out = out.replace(secret, "<REDACTED>")
    return out


def resolve_token(root: pathlib.Path, cli_token: str) -> tuple[str, list[str]]:
    secrets: list[str] = []
    raw = cli_token.strip()
    if raw:
        print(
            "warning: passing --token on the command line lands in shell history; "
            "prefer $PALOMAR_TOKEN or .palomar/token.",
            file=sys.stderr,
        )
    else:
        raw = os.environ.get("PALOMAR_TOKEN", "").strip()

    if not raw:
        token_file = root / ".palomar" / "token"
        if token_file.is_file():
            content = token_file.read_text(encoding="utf-8").strip()
            if content.startswith("{"):
                saved = json.loads(content)
                raw = str(saved.get("access_token", "")).strip()
            else:
                raw = content

    if not raw and sys.stdin.isatty():
        raw = getpass.getpass("Palomar token or status link: ").strip()

    if raw:
        secrets.append(raw)
    token = raw.rsplit("#", 1)[-1].strip()
    if token and token not in secrets:
        secrets.append(token)
    return token, secrets


def shown(value, secrets: list[str], limit: int = 120) -> str:
    """A value from Palomar's answer, fit to print: no link, no control characters, not long."""
    cleaned = "".join(ch if ch.isprintable() else "?" for ch in redact(str(value), secrets))
    return cleaned[:limit]


def git_ignores(root: pathlib.Path, relative: str) -> bool | None:
    """Whether Git ignores `relative` in the repository at `root`; None where Git gave no answer."""
    try:
        result = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", relative], capture_output=True)
    except OSError:
        return None
    return {0: True, 1: False}.get(result.returncode)


def write_link(token_file: pathlib.Path, text: str) -> None:
    """Keep `text` in `token_file`, readable by the owner alone from the first byte.

    It is written to a new file of its own and then moved into place, so an earlier file with wider
    permissions never holds it, and an earlier link is whole until the new one is. Nothing is
    written through a symbolic link, whether the file's or its folder's.
    """
    folder = token_file.parent
    if folder.is_symlink() or token_file.is_symlink():
        raise OSError("a symbolic link is in the way of .palomar/token; remove it and run this again")
    folder.mkdir(mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)
    # The name is new each time, so a file left behind by a run that was killed is never in the way.
    fresh = folder / f".token.{os.getpid()}.{os.urandom(4).hex()}.new"
    descriptor = os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(text)
        os.replace(fresh, token_file)
    except BaseException:
        try:
            os.unlink(fresh)
        except OSError:
            pass
        raise


def read_link() -> str:
    """The pasted line. Hidden at a terminal; from a pipe it is read as it comes."""
    if sys.stdin.isatty():
        return getpass.getpass(SAVE_PROMPT)
    return sys.stdin.readline()


def existing_palomar_id(submission: dict) -> str:
    """The registered entry this submission would add a version to, if Palomar's answer names one."""
    stack = [(submission, 0)]
    while stack:
        node, depth = stack.pop()
        if not isinstance(node, dict) or depth > 3:
            continue
        for key, value in node.items():
            low = str(key).lower()
            if isinstance(value, str) and ("palomar" in low or "existing" in low) and PALOMAR_ID_RE.match(value.strip()):
                return value.strip()
            stack.append((value, depth + 1))
    return ""


def cmd_save_link(root: pathlib.Path, read=read_link, fetch=None) -> int:
    """Ask for the status link, ask Palomar whether it is good, and keep it in .palomar/token.

    The first line printed says whether it was saved. Nothing printed contains the link. A link
    that Palomar refuses is not kept, and a link saved earlier is then left as it was.
    """
    fetch = fetch or fetch_json
    token_file = root / ".palomar" / "token"
    nothing_kept = "Nothing was kept or changed."
    if token_file.parent.is_symlink() or token_file.is_symlink():
        print(
            "NOT saved: a symbolic link is in the way of .palomar/token in this repository, and the link is "
            f"not written through one. Remove it, then run this again. {nothing_kept}"
        )
        return 1
    # Asked only where this is a Git repository, and there the answer has to be yes: where Git
    # cannot say (it is missing, or refuses the folder), the link is not written either.
    if (root / ".git").exists():
        ignored = git_ignores(root, ".palomar/token")
        if ignored is False:
            print(
                "NOT saved: Git does not ignore .palomar/token in this repository, so the link could be "
                f"committed. Add the line /.palomar/ to .gitignore, then run this again. {nothing_kept}"
            )
            return 1
        if ignored is None:
            print(
                "NOT saved: Git could not say whether it ignores .palomar/token in this repository, so the "
                f"link could be committed. Run `git status` here to see what Git reports. {nothing_kept}"
            )
            return 1
    try:
        raw = read().strip()
    except (EOFError, KeyboardInterrupt):
        print()
        raw = ""
    if not raw:
        print(f"NOT saved: nothing was pasted. {nothing_kept}")
        return 1
    if not LINK_FORM_RE.fullmatch(raw):
        print(
            "NOT saved: what was pasted is not a Palomar status link. It is the address of the status "
            f"page, which begins {SUBMIT_BASE}/s# . {nothing_kept} Copy it from the page and run this again."
        )
        return 1
    token = raw.split("#", 1)[-1]
    # Also as an address would carry it, in case an error message quotes it that way.
    secrets = [raw, token, urllib.parse.quote(token, safe="")]

    submission: dict | None = None
    unchecked = ""
    try:
        answer = fetch(f"{SUBMIT_BASE}/api/submission", token)
        submission = answer if isinstance(answer, dict) else {}
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code in (400, 401, 403, 404):
            print(
                f"NOT saved: Palomar does not accept this link (HTTP {exc.code}). {nothing_kept} "
                "Copy the link from the status page of this submission and run this again."
            )
            return 1
        unchecked = f"HTTP {exc.code}"
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, ValueError) as exc:
        # ValueError covers an answer that is not JSON and a request that could not be formed.
        unchecked = shown(exc, secrets)

    try:
        replaced = token_file.is_file() and token_file.stat().st_size > 0
        write_link(token_file, raw + "\n")
    except OSError as exc:
        print(f"NOT saved: .palomar/token could not be written ({shown(exc, secrets)}).")
        return 1

    earlier = " It replaces the link saved here earlier." if replaced else ""
    if submission is None:
        print(
            f"Saved, but not checked: Palomar could not be asked ({unchecked}). The link has the right "
            f"form and is in .palomar/token.{earlier} The monitor will say if Palomar refuses it."
        )
        return 0
    print(f"Saved correctly: Palomar accepts the link, and it is in .palomar/token.{earlier}")
    source = submission.get("source") if isinstance(submission.get("source"), dict) else {}
    repository = submission.get("repository") or source.get("repository") or "not given"
    print(f"  Repository: {shown(repository, secrets)}")
    print(f"  Commit:     {shown(extract_submission_commit(submission) or 'not given', secrets)}")
    print(f"  Status:     {shown(submission.get('status') or 'not given', secrets)}")
    existing = existing_palomar_id(submission)
    if existing:
        print(f"  Palomar ID: {shown(existing, secrets)}")
    print("If that is not the submission you meant, run this again with the right link.")
    return 0


def missing_link_lines(root: pathlib.Path) -> list[str]:
    """Why no link was found, from names and sizes only: no file is opened."""
    lines: list[str] = []
    here = root / ".palomar" / "token"
    above = root.parent / ".palomar" / "token"
    try:
        if here.is_file() and here.stat().st_size == 0:
            lines.append("  .palomar/token is here and is empty: the paste did not reach it.")
        elif here.is_file():
            lines.append(f"  .palomar/token is here ({here.stat().st_size} bytes) and no link could be read from it.")
        if above.is_file():
            lines.append(
                f"  A .palomar/token is in the folder above this repository ({above.parent}, "
                f"{above.stat().st_size} bytes): the link was saved from that folder. It was not read, and can be deleted."
            )
    except OSError:
        pass
    script = shlex.quote(str(pathlib.Path(__file__).resolve()))
    lines.append(f"  To save the link, from any folder: python3 {script} --save-link")
    return lines


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A request that carries the token follows no redirect: urllib would send the same
    Authorization header on to wherever the answer points, another host included. The 30x answer
    is then reported as the HTTP error it is."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_json(url: str, token: str = "") -> dict:
    headers = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    opener = urllib.request.build_opener(NoRedirect) if token else urllib.request.build_opener()
    with opener.open(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def format_http_error(exc: urllib.error.HTTPError, secrets: list[str]) -> str:
    try:
        body = exc.read().decode("utf-8", errors="replace")
    except Exception:
        body = str(exc.reason)
    return redact(f"HTTP {exc.code}: {body}", secrets)


def is_registration_requested(submission: dict) -> bool:
    return submission.get("registration_consent") is True


def format_event(ev) -> str:
    if isinstance(ev, dict):
        parts = [str(ev[k]) for k in ("at", "status", "note") if ev.get(k)]
        if parts:
            return " — ".join(parts)
        return json.dumps(ev, sort_keys=True)
    return str(ev)


def extract_submission_commit(submission: dict) -> str:
    for key in ("commit", "source_commit"):
        val = str(submission.get(key, "")).strip()
        if val:
            return val
    src = submission.get("source")
    if isinstance(src, dict):
        return str(src.get("commit", "")).strip()
    return ""


def detect_github_repo(root: pathlib.Path, explicit_repo: str) -> str:
    if explicit_repo.strip():
        return explicit_repo.strip()
    try:
        url = subprocess.check_output(
            ["git", "-C", str(root), "remote", "get-url", "origin"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except subprocess.CalledProcessError:
        return ""
    m = re.search(r"github\.com[:/]([^/]+/[^/.]+?)(?:\.git)?$", url)
    return m.group(1) if m else ""


def cmd_wait(args: argparse.Namespace, token: str, secrets: list[str]) -> int:
    if args.interval is not None and args.interval < 60:
        print("error: poll interval must be at least 60 seconds (Palomar pace policy).", file=sys.stderr)
        return 2
    if args.timeout <= 0:
        print("error: --timeout must be a positive number of seconds.", file=sys.stderr)
        return 2

    start = time.monotonic()
    seen_events: set[str] = set()
    last_status = ""
    announced_reg = False

    while True:
        try:
            sub = fetch_json(f"{SUBMIT_BASE}/api/submission", token)
        except urllib.error.HTTPError as exc:
            print(format_http_error(exc, secrets), file=sys.stderr)
            return 1
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, json.JSONDecodeError) as exc:
            print(redact(f"error: {exc}", secrets), file=sys.stderr)
            return 1

        now_str = datetime.datetime.now().strftime("%H:%M:%S")
        status = str(sub.get("status", "")).strip()
        if status != last_status:
            print(f"[{now_str}] status: {status}")
            last_status = status

        for ev in sub.get("events") or []:
            key = json.dumps(ev, sort_keys=True) if isinstance(ev, dict) else str(ev)
            if key not in seen_events:
                seen_events.add(key)
                print(f"[{now_str}] event: {redact(format_event(ev), secrets)}")

        if status in SETTLED_STATUSES:
            return 0

        reg_requested = is_registration_requested(sub)
        if status == "review-ready" and not reg_requested:
            return 0

        if status == "review-ready" and reg_requested and not announced_reg:
            print(f"[{now_str}] {REGISTRATION_UNDER_WAY_MSG}")
            announced_reg = True

        elapsed = time.monotonic() - start
        if elapsed >= args.timeout:
            print(f"[{now_str}] Timed out after {int(elapsed)}s waiting for Palomar (last status: {status}).", file=sys.stderr)
            return 3

        base_interval = 300 if status in SLOW_POLL_STATUSES else 60
        sleep_secs = max(base_interval, args.interval) if args.interval is not None else base_interval
        time.sleep(sleep_secs)


def cmd_ready(root: pathlib.Path, args: argparse.Namespace, token: str, secrets: list[str]) -> int:
    target_commit = args.commit.strip()
    if not target_commit:
        try:
            target_commit = subprocess.check_output(
                ["git", "-C", str(root), "rev-parse", "HEAD"],
                text=True,
                stderr=subprocess.PIPE,
            ).strip()
        except subprocess.CalledProcessError as exc:
            print(f"FAIL: could not determine HEAD commit: {exc.stderr.strip()}", file=sys.stderr)
            return 1

    try:
        sub = fetch_json(f"{SUBMIT_BASE}/api/submission", token)
    except urllib.error.HTTPError as exc:
        print(format_http_error(exc, secrets), file=sys.stderr)
        return 1
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, json.JSONDecodeError) as exc:
        print(redact(f"error: {exc}", secrets), file=sys.stderr)
        return 1

    hard_fail = False
    status = str(sub.get("status", "")).strip()
    if status == "review-ready":
        print("PASS: submission status is review-ready.")
    else:
        print(f"FAIL: submission status is {status!r} (expected 'review-ready').", file=sys.stderr)
        hard_fail = True

    sub_commit = extract_submission_commit(sub)
    if sub_commit == target_commit:
        print(f"PASS: submission commit matches {target_commit}.")
    else:
        print(
            f"FAIL: submission commit {sub_commit!r} does not match target commit {target_commit!r}.",
            file=sys.stderr,
        )
        hard_fail = True

    review: dict = {}
    has_warnings = False
    try:
        review = fetch_json(f"{SUBMIT_BASE}/api/review", token)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            print("FAIL: review (or its review_sha256 digest) is not available yet (HTTP 404).", file=sys.stderr)
        else:
            print(format_http_error(exc, secrets), file=sys.stderr)
        hard_fail = True
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, json.JSONDecodeError) as exc:
        print(redact(f"error: {exc}", secrets), file=sys.stderr)
        return 1

    if review:
        blocking = review.get("blocking_problems_identified")
        req_changes = review.get("requested_changes")
        nonblocking = review.get("has_nonblocking_warnings")
        if blocking is False and isinstance(req_changes, list) and len(req_changes) == 0:
            print("PASS: review has no blocking problems and no requested changes.")
        else:
            print(
                f"FAIL: review reports blocking_problems_identified={blocking!r}, "
                f"requested_changes={req_changes!r}.",
                file=sys.stderr,
            )
            hard_fail = True
        if nonblocking is False:
            print("PASS: review has no non-blocking warnings.")
        elif nonblocking is True:
            has_warnings = True
            print("WARN: review reports has_nonblocking_warnings=true.")
        else:
            print(f"FAIL: unexpected has_nonblocking_warnings value: {nonblocking!r}.", file=sys.stderr)
            hard_fail = True

    pin_path = root / ".audit-pin"
    if not pin_path.is_file():
        print("FAIL: .audit-pin is missing.", file=sys.stderr)
        hard_fail = True
    else:
        try:
            pin_obj = json.loads(pin_path.read_text(encoding="utf-8"))
            pinned_challenge = pin_obj["challenge_sha256"]
            pinned_comparator = pin_obj["comparator_sha256"]
            commit_challenge = subprocess.check_output(
                ["git", "-C", str(root), "show", f"{target_commit}:Challenge.lean"],
                stderr=subprocess.PIPE,
            )
            commit_comparator = subprocess.check_output(
                ["git", "-C", str(root), "show", f"{target_commit}:comparator.json"],
                stderr=subprocess.PIPE,
            )
            actual_challenge = hashlib.sha256(commit_challenge).hexdigest()
            actual_comparator = hashlib.sha256(commit_comparator).hexdigest()
            if actual_challenge == pinned_challenge and actual_comparator == pinned_comparator:
                print("PASS: .audit-pin matches Challenge.lean and comparator.json in target commit.")
            else:
                if actual_challenge != pinned_challenge:
                    print(
                        f"FAIL: Challenge.lean in commit {target_commit[:12]} differs from .audit-pin "
                        f"(commit={actual_challenge[:12]}..., pin={pinned_challenge[:12]}...).",
                        file=sys.stderr,
                    )
                if actual_comparator != pinned_comparator:
                    print(
                        f"FAIL: comparator.json in commit {target_commit[:12]} differs from .audit-pin "
                        f"(commit={actual_comparator[:12]}..., pin={pinned_comparator[:12]}...).",
                        file=sys.stderr,
                    )
                hard_fail = True
        except (OSError, KeyError, json.JSONDecodeError, subprocess.CalledProcessError) as exc:
            print(f"FAIL: could not verify .audit-pin against commit {target_commit}: {exc}", file=sys.stderr)
            hard_fail = True

    if shutil.which("gh") is None:
        print("NOTE: gh CLI not found; skipping GitHub CI workflow check.")
    else:
        repo = detect_github_repo(root, args.repo)
        if not repo:
            print("NOTE: could not determine GitHub owner/repo; skipping CI workflow check (pass --repo).")
        else:
            try:
                runs_out = subprocess.check_output(
                    [
                        "gh",
                        "run",
                        "list",
                        "--repo",
                        repo,
                        "--workflow",
                        "CI",
                        "--commit",
                        target_commit,
                        "--json",
                        "status,conclusion,databaseId",
                    ],
                    text=True,
                    stderr=subprocess.PIPE,
                )
                runs = json.loads(runs_out)
                if not runs:
                    print(f"FAIL: no CI workflow runs found for {repo}@{target_commit}.", file=sys.stderr)
                    hard_fail = True
                else:
                    latest_run_id = runs[0].get("databaseId")
                    jobs_out = subprocess.check_output(
                        [
                            "gh",
                            "run",
                            "view",
                            str(latest_run_id),
                            "--repo",
                            repo,
                            "--json",
                            "jobs",
                        ],
                        text=True,
                        stderr=subprocess.PIPE,
                    )
                    jobs = json.loads(jobs_out).get("jobs") or []
                    if jobs and all(j.get("conclusion") == "success" for j in jobs):
                        print(f"PASS: every job in CI workflow run {latest_run_id} succeeded.")
                    else:
                        summary = [(j.get("name"), j.get("conclusion") or j.get("status")) for j in jobs]
                        print(f"FAIL: CI workflow run {latest_run_id} is not all success: {summary}", file=sys.stderr)
                        hard_fail = True
            except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
                print(f"FAIL: could not inspect CI runs via gh: {exc}", file=sys.stderr)
                hard_fail = True

    if hard_fail:
        return 1

    review_sha = str(review.get("review_sha256", "")).strip()
    if has_warnings:
        print()
        print(f"review_sha256: {review_sha}")
        print("Review warnings/comments (human decision required):")
        shown = False
        for key in ("warnings", "nonblocking_warnings", "comments", "notes", "summary"):
            val = review.get(key)
            if val:
                shown = True
                print(f"  {key}: {redact(json.dumps(val, ensure_ascii=False) if not isinstance(val, str) else val, secrets)}")
        if not shown:
            print(redact(json.dumps(review, indent=2), secrets))
        return 2

    print()
    print(f"review_sha256: {review_sha}")
    print("Ready for a person to register on the status page. This script does not register.")
    return 0


def infer_release_tag(root: pathlib.Path, commit: str) -> str:
    if not re.match(r"^[0-9a-f]{40}$", commit):
        return "<vX.Y.Z>"
    try:
        raw = subprocess.check_output(
            ["git", "-C", str(root), "show", f"{commit}:.zenodo.json"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        ver = str(json.loads(raw).get("version", "")).strip()
        if ver and not ver.startswith("TEMPLATE"):
            cleaned = ver.lstrip("v")
            if re.match(r"^\d+\.\d+\.\d+$", cleaned):
                return f"v{cleaned}"
    except (subprocess.CalledProcessError, json.JSONDecodeError, OSError):
        pass
    return "<vX.Y.Z>"


def cmd_registered(root: pathlib.Path, args: argparse.Namespace) -> int:
    pid = args.registered.strip()
    if not PALOMAR_ID_RE.match(pid):
        print(f"error: invalid Palomar ID {pid!r} (expected PALOMAR-YYYY-MM-DD-NNNNNN)", file=sys.stderr)
        return 2
    ver = args.version
    if ver < 1:
        print("error: --version must be >= 1", file=sys.stderr)
        return 2

    try:
        versions_doc = fetch_json(f"{DATA_BASE}/versions/{pid}.json")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            print(REGISTRATION_UNDER_WAY_MSG)
            return 3
        print(format_http_error(exc, []), file=sys.stderr)
        return 1
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    version_entries = versions_doc.get("entries") or []
    listed = any(isinstance(e, dict) and e.get("version") == ver for e in version_entries)
    if not listed:
        public = sorted({e["version"] for e in version_entries if isinstance(e, dict) and isinstance(e.get("version"), int)})
        if public:
            # A version number one too high, or a wrong ID, reads the same as one not yet public:
            # say what is public, so that the owner can tell them apart.
            print(f"Public versions of {pid} so far: " + ", ".join(f"v{v}" for v in public) + f". v{ver} is not public.")
        print(REGISTRATION_UNDER_WAY_MSG)
        return 3

    try:
        entry = fetch_json(f"{DATA_BASE}/entries/{pid}-v{ver}.json")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            print(REGISTRATION_UNDER_WAY_MSG)
            return 3
        print(format_http_error(exc, []), file=sys.stderr)
        return 1
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    source = entry.get("source") if isinstance(entry.get("source"), dict) else {}
    raw_repo = source.get("repository")
    raw_repo = raw_repo.strip() if isinstance(raw_repo, str) else ""
    raw_commit = source.get("commit")
    raw_commit = raw_commit.strip() if isinstance(raw_commit, str) else ""
    repo = raw_repo or "<owner>/<repo>"
    commit = raw_commit or "<40-char-commit>"
    tag = infer_release_tag(root, commit)
    entry_url = f"https://palomar-registry.org/entry.html?id={pid}"

    print(f"Confirmed public Palomar record: {pid} v{ver}")
    print(f"  Title:      {entry.get('title', '')}")
    print(f"  Repository: {repo}")
    print(f"  Commit:     {commit}")
    print(f"  URL:        {entry_url}")

    # With --expect-repo or --expect-commit this is the check release.sh makes before it tags:
    # the answer is whether the public entry names them, and nothing more is printed.
    expect_repo = (args.expect_repo or "").strip()
    expect_commit = (args.expect_commit or "").strip().lower()
    if expect_repo or expect_commit:
        differs = []
        if expect_repo and raw_repo.casefold() != expect_repo.casefold():
            differs.append(f"the repository {raw_repo or '(none)'}, not {expect_repo}")
        if expect_commit and raw_commit.lower() != expect_commit:
            differs.append(f"the commit {raw_commit or '(none)'}, not {expect_commit}")
        if differs:
            print(f"MISMATCH: {pid} v{ver} names " + " and ".join(differs) + ".", file=sys.stderr)
            return 4
        print(f"MATCH: {pid} v{ver} names " + " at ".join(x for x in (expect_repo, expect_commit) if x) + ".")
        return 0

    release = f"./scripts/release.sh {shlex.quote(repo)} {tag} {commit} --palomar-id {pid}"
    if ver > 1:
        release += f" --entry-version {ver}"
    print()
    print("Follow-up checklist:")
    print(f"  1. Enable the repo in Zenodo (https://zenodo.org/account/settings/github/) and release:")
    print(f"     {release}")
    print("  2. After the release, look up which of the next three are left. After a first release all")
    print("     three usually are; after a later one usually none is:")
    print(f"     python3 scripts/after-release.py --palomar-id {pid}")
    print("     - Zenodo record (owner): edit the metadata (no new version) and add the Palomar entry as a")
    print("       related identifier (Is documented by, URL):")
    print(f"       {entry_url}")
    print("     - One untagged follow-up commit on main: the all-versions DOI in CITATION.cff and the Palomar")
    print("       entry in .zenodo.json (`after-release.py --write` adds both), and these links in README.md,")
    print("       which name no version and so stay right for later releases:")
    print(f"       - Palomar Registry: [{pid}]({entry_url})")
    print("       - Zenodo archive:   https://doi.org/<ALL-VERSIONS-DOI>")
    print("     - ORCID (owner): add the Zenodo all-versions DOI as a Software work (field values: Stage 6).")
    print("  3. Optional note to the paper's authors (a draft; the owner confirms the address and sends):")
    print(
        f"     python3 scripts/draft-author-email.py --preview --palomar-id {pid} "
        "--doi <ALL-VERSIONS-DOI>"
    )
    print("  4. Close the run and offer a debrief (docs/PROTOCOL.md, When the Run Ends).")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Palomar submission monitor and verifier.")
    parser.add_argument("--token", default="", help="token or status link (prefer $PALOMAR_TOKEN or .palomar/token)")
    parser.add_argument("--review", action="store_true", help="Also fetch private review details (default dump mode)")
    parser.add_argument("--wait", action="store_true", help="Poll submission status at Palomar's stated pace")
    parser.add_argument("--timeout", type=int, default=14400, help="Max wait seconds for --wait (default: 14400 = 4h)")
    parser.add_argument("--interval", type=int, default=None, help="Optional poll interval seconds (minimum 60)")
    parser.add_argument("--ready", action="store_true", help="Run readiness summary before human registration")
    parser.add_argument("--commit", default="", help="Target 40-char commit SHA for --ready (default: HEAD)")
    parser.add_argument("--repo", default="", help="GitHub owner/repo for --ready CI check (default: origin remote)")
    parser.add_argument("--registered", default="", help="Verify public Palomar ID (no token required)")
    parser.add_argument("--version", type=int, default=1, help="Version number for --registered (default: 1)")
    parser.add_argument(
        "--expect-repo",
        default="",
        help="With --registered: exit 0 only if the entry names this owner/repo, 4 if it names another",
    )
    parser.add_argument(
        "--expect-commit",
        default="",
        help="With --registered: exit 0 only if the entry names this commit, 4 if it names another",
    )
    parser.add_argument(
        "--save-link",
        action="store_true",
        help="For the owner, in their own terminal (an agent never runs this): ask for the status link "
        "without showing it, check it with Palomar, and keep it in .palomar/token",
    )
    args = parser.parse_args()

    root = pathlib.Path(__file__).resolve().parents[1]
    if args.save_link:
        if args.token:
            print(
                "error: --save-link takes no --token. It asks for the link itself, so that the link stays "
                "out of the shell's history. Nothing was kept or changed.",
                file=sys.stderr,
            )
            return 2
        return cmd_save_link(root)
    if args.registered:
        return cmd_registered(root, args)

    token, secrets = resolve_token(root, args.token)
    if not token:
        print(
            "error: set $PALOMAR_TOKEN, save access_token in .palomar/token, or run interactively.",
            file=sys.stderr,
        )
        for line in missing_link_lines(root):
            print(line, file=sys.stderr)
        return 2

    if args.wait:
        return cmd_wait(args, token, secrets)
    if args.ready:
        return cmd_ready(root, args, token, secrets)

    try:
        status = fetch_json(f"{SUBMIT_BASE}/api/submission", token)
        print("=== Palomar Submission Status ===")
        print(redact(json.dumps(status, indent=2), secrets))
    except urllib.error.HTTPError as exc:
        print(format_http_error(exc, secrets), file=sys.stderr)
        return 1
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, json.JSONDecodeError) as exc:
        print(redact(f"error: {exc}", secrets), file=sys.stderr)
        return 1

    if args.review:
        try:
            review = fetch_json(f"{SUBMIT_BASE}/api/review", token)
            print("\n=== Palomar Review (Private) ===")
            print(redact(json.dumps(review, indent=2), secrets))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                print("\n=== Palomar Review (Private) ===")
                print("no review yet")
            else:
                print(format_http_error(exc, secrets), file=sys.stderr)
                return 1
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, json.JSONDecodeError) as exc:
            print(redact(f"error: {exc}", secrets), file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
