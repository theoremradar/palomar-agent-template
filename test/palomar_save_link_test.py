#!/usr/bin/env python3
"""Tests for `scripts/palomar-monitor.py --save-link` and for what the monitor says when no link is saved.

Nothing here reaches the network: Palomar's answer is a stand-in passed to the function, and the
two runs of the script itself end before any request. Every link below is made up.
Usage: python3 test/palomar_save_link_test.py
"""
from __future__ import annotations

import argparse
import contextlib
import http.client
import http.server
import importlib.util
import io
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import unittest.mock
import urllib.error
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "palomar-monitor.py"
spec = importlib.util.spec_from_file_location("palomar_monitor", SCRIPT)
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)

TOKEN = "madeup0123456789abcdef0123456789"
LINK = f"https://submit.palomar-registry.org/s#{TOKEN}"
ANSWER = {"status": "awaiting-review", "source": {"repository": "someone/a-paper", "commit": "c" * 40}}


def refused(code):
    def fetch(url, token=""):
        raise urllib.error.HTTPError(url, code, "refused", {}, io.BytesIO(b""))
    return fetch


def unreachable(url, token=""):
    raise urllib.error.URLError("no route to host")


def unreachable_url(url):
    raise urllib.error.URLError("no route to host")


class SaveLink(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix="save-link-test."))
        self.addCleanup(shutil.rmtree, self.root, True)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        (self.root / ".gitignore").write_text("/.palomar/\n", encoding="utf-8")
        self.file = self.root / ".palomar" / "token"
        self.asked = []

    def save(self, pasted, fetch=None):
        def stand_in(url, token=""):
            self.asked.append((url, token))
            return ANSWER
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = monitor.cmd_save_link(self.root, read=lambda: pasted, fetch=fetch or stand_in)
        self.out = out.getvalue()
        self.assertNotIn(TOKEN, self.out, "the link is never printed")
        return code

    def first_line(self):
        return self.out.splitlines()[0]

    def test_a_status_link_is_saved_and_said_to_be(self):
        self.assertEqual(self.save(LINK + "\n"), 0)
        self.assertTrue(self.first_line().startswith("Saved correctly:"))
        self.assertEqual(self.file.read_text(encoding="utf-8"), LINK + "\n")
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
        self.assertEqual(self.asked, [("https://submit.palomar-registry.org/api/submission", TOKEN)])
        for expected in ("Repository: someone/a-paper", "Commit:     " + "c" * 40, "Status:     awaiting-review"):
            self.assertIn(expected, self.out)
        self.assertNotIn("Palomar ID", self.out)

    def test_the_part_after_the_hash_is_accepted_alone(self):
        self.assertEqual(self.save(f"  {TOKEN}  \n"), 0)
        self.assertEqual(self.file.read_text(encoding="utf-8"), TOKEN + "\n")
        self.assertEqual(self.asked[0][1], TOKEN)

    def test_the_monitor_reads_back_what_was_saved(self):
        self.save(LINK)
        token, _ = monitor.resolve_token(self.root, "")
        self.assertEqual(token, TOKEN)

    def test_an_existing_entry_is_named_when_the_answer_carries_it(self):
        answer = {**ANSWER, "registration": {"existing_palomar_id": "PALOMAR-2026-01-02-000003"}}
        self.assertEqual(self.save(LINK, fetch=lambda url, token="": answer), 0)
        self.assertIn("Palomar ID: PALOMAR-2026-01-02-000003", self.out)

    def test_other_text_is_refused_and_nothing_is_kept(self):
        for pasted in ("", "\n", "hello there", "https://example.org/s#" + TOKEN, "short", LINK + " and more",
                       "python3 scripts/palomar-monitor.py --review",
                       # A paste cut short by the terminal, control characters, and a second "#": each would
                       # break the request's header or hide the link from the redaction.
                       LINK + "\u2026", TOKEN + "\u00e9", LINK + "\x00", LINK + "\x1b[201~", "\x1b[200~" + LINK,
                       LINK + "#trailing-text-here", "https://submit.palomar-registry.org/s#" + TOKEN + "\u0661"):
            with self.subTest(pasted=pasted):
                self.assertEqual(self.save(pasted), 1)
                self.assertTrue(self.first_line().startswith("NOT saved:"))
                self.assertFalse(self.file.exists())
                self.assertEqual(self.asked, [], "Palomar is not asked about other text")

    def test_a_link_palomar_refuses_is_not_kept(self):
        for code in (401, 403, 404):
            with self.subTest(code=code):
                self.assertEqual(self.save(LINK, fetch=refused(code)), 1)
                self.assertTrue(self.first_line().startswith(f"NOT saved: Palomar does not accept this link (HTTP {code})"))
                self.assertFalse(self.file.exists())

    def test_a_refused_link_leaves_an_earlier_one_as_it_was(self):
        earlier = "earlier0123456789abcdef0123456789"
        self.save(earlier)
        self.assertEqual(self.save(LINK, fetch=refused(401)), 1)
        self.assertEqual(self.file.read_text(encoding="utf-8"), earlier + "\n")

    def test_a_new_link_replaces_an_earlier_one_and_says_so(self):
        self.save("earlier0123456789abcdef0123456789")
        self.assertNotIn("replaces", self.out)
        self.assertEqual(self.save(LINK), 0)
        self.assertIn("It replaces the link saved here earlier.", self.first_line())
        self.assertEqual(self.file.read_text(encoding="utf-8"), LINK + "\n")

    def test_when_palomar_cannot_be_asked_the_link_is_kept_and_that_is_said(self):
        for fetch in (unreachable, refused(503)):
            with self.subTest(fetch=fetch):
                self.assertEqual(self.save(LINK, fetch=fetch), 0)
                self.assertTrue(self.first_line().startswith("Saved, but not checked:"), self.out)
                self.assertEqual(self.file.read_text(encoding="utf-8"), LINK + "\n")

    def test_spaces_around_the_paste_are_dropped(self):
        self.assertEqual(self.save(f"  {LINK} \n"), 0)
        self.assertEqual(self.file.read_text(encoding="utf-8"), LINK + "\n")

    def test_the_file_is_made_anew_and_is_the_owners_alone(self):
        # An earlier file that others could read, in a folder that others could list.
        self.file.parent.mkdir(mode=0o755)
        os.chmod(self.file.parent, 0o755)
        self.file.write_text("an earlier line\n", encoding="utf-8")
        os.chmod(self.file, 0o644)
        earlier = self.file.stat().st_ino
        self.assertEqual(self.save(LINK), 0)
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.file.parent.stat().st_mode), 0o700)
        self.assertNotEqual(self.file.stat().st_ino, earlier, "the link was never written into the earlier, readable file")
        self.assertEqual([entry.name for entry in self.file.parent.iterdir()], ["token"], "nothing is left beside it")

    def test_a_failed_write_leaves_an_earlier_link_whole(self):
        self.assertEqual(self.save(LINK), 0)
        os.chmod(self.file.parent, 0o500)
        self.addCleanup(os.chmod, self.file.parent, 0o700)
        with unittest.mock.patch.object(monitor.os, "chmod", lambda *a, **k: None):
            code = self.save("https://submit.palomar-registry.org/s#" + "another0" * 4)
        os.chmod(self.file.parent, 0o700)
        self.assertEqual(code, 1)
        self.assertTrue(self.first_line().startswith("NOT saved: .palomar/token could not be written"))
        self.assertEqual(self.file.read_text(encoding="utf-8"), LINK + "\n")
        self.assertEqual([entry.name for entry in self.file.parent.iterdir()], ["token"])

    def test_it_does_not_write_into_a_folder_that_is_a_symbolic_link(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (self.root / ".palomar").symlink_to(elsewhere, target_is_directory=True)
        self.assertEqual(self.save(LINK), 1)
        self.assertTrue(self.first_line().startswith("NOT saved: a symbolic link is in the way of .palomar/token"))
        self.assertEqual(list(elsewhere.iterdir()), [])
        self.assertEqual(self.asked, [])

    def test_it_refuses_where_git_cannot_say(self):
        # A repository that Git will not read: the answer is neither yes nor no.
        shutil.rmtree(self.root / ".git")
        (self.root / ".git").write_text("not a git folder\n", encoding="utf-8")
        self.assertEqual(self.save(LINK), 1)
        self.assertTrue(self.first_line().startswith("NOT saved: Git could not say whether it ignores .palomar/token"))
        self.assertFalse(self.file.exists())
        self.assertEqual(self.asked, [])

    def test_a_request_that_fails_in_any_way_is_said_and_not_a_crash(self):
        def raising(exc):
            def fetch(url, token=""):
                raise exc
            return fetch
        for exc in (http.client.IncompleteRead(b""), http.client.BadStatusLine("x"), ValueError(f"Invalid header value b'Bearer {TOKEN}'"),
                    UnicodeEncodeError("latin-1", "x", 0, 1, "ordinal not in range(256)"), TimeoutError()):
            with self.subTest(exc=type(exc).__name__):
                self.assertEqual(self.save(LINK, fetch=raising(exc)), 0)
                self.assertTrue(self.first_line().startswith("Saved, but not checked:"))

    def test_the_link_is_redacted_as_an_address_would_carry_it(self):
        token = "madeup+/=0123456789abcdef"
        carried = urllib.parse.quote(token, safe="")
        self.assertNotEqual(carried, token)
        answer = {"status": f"see {carried}", "source": {"repository": "someone/a-paper", "commit": "c" * 40}}
        self.assertEqual(self.save(token, fetch=lambda url, token="": answer), 0)
        self.assertNotIn(carried, self.out)
        self.assertNotIn(token, self.out)

    def test_it_refuses_where_git_would_not_ignore_the_file(self):
        (self.root / ".gitignore").write_text("", encoding="utf-8")
        self.assertEqual(self.save(LINK), 1)
        self.assertTrue(self.first_line().startswith("NOT saved: Git does not ignore .palomar/token"))
        self.assertFalse(self.file.exists())
        self.assertEqual(self.asked, [])

    def test_a_folder_that_is_no_repository_is_no_obstacle(self):
        shutil.rmtree(self.root / ".git")
        self.assertEqual(self.save(LINK), 0)

    def test_it_does_not_write_through_a_symbolic_link(self):
        elsewhere = self.root / "elsewhere.txt"
        elsewhere.write_text("kept\n", encoding="utf-8")
        self.file.parent.mkdir()
        self.file.symlink_to(elsewhere)
        self.assertEqual(self.save(LINK), 1)
        self.assertTrue(self.first_line().startswith("NOT saved: a symbolic link is in the way of .palomar/token"))
        self.assertEqual(elsewhere.read_text(encoding="utf-8"), "kept\n")
        self.assertEqual(self.asked, [])

    def test_what_palomar_answers_is_printed_without_the_link_or_control_characters(self):
        answer = {"status": f"odd\x1b[31m {LINK}", "source": {"repository": "r" * 500, "commit": f"see {TOKEN}"}}
        self.assertEqual(self.save(LINK, fetch=lambda url, token="": answer), 0)
        self.assertNotIn("\x1b", self.out)
        self.assertIn("<REDACTED>", self.out)
        self.assertLess(max(len(line) for line in self.out.splitlines()), 200)


class WhatIsLeftBehindAndWhatBreaksOff(unittest.TestCase):
    def test_a_file_left_by_a_run_that_was_killed_is_not_in_the_way(self):
        with tempfile.TemporaryDirectory() as folder:
            token_file = pathlib.Path(folder) / ".palomar" / "token"
            token_file.parent.mkdir()
            left = token_file.parent / f".token.{os.getpid()}.new"
            left.write_text("left behind\n")
            monitor.write_link(token_file, LINK + "\n")
            self.assertEqual(token_file.read_text(), LINK + "\n")
            self.assertEqual(stat.S_IMODE(token_file.stat().st_mode), 0o600)
            self.assertEqual(sorted(path.name for path in token_file.parent.iterdir()), [left.name, "token"])

    def test_an_answer_that_breaks_off_ends_the_wait_with_one_line_and_no_traceback(self):
        def broken(url, token=""):
            raise http.client.IncompleteRead(b"")

        args = unittest.mock.Mock(interval=None, timeout=60)
        said = io.StringIO()
        with unittest.mock.patch.object(monitor, "fetch_json", broken), contextlib.redirect_stderr(said):
            self.assertEqual(monitor.cmd_wait(args, TOKEN, [TOKEN]), 1)
        self.assertTrue(said.getvalue().startswith("error: "), said.getvalue())
        self.assertEqual(said.getvalue().count("\n"), 1)
        self.assertNotIn(TOKEN, said.getvalue())


class NoTokenLeavesThisHost(unittest.TestCase):
    """The monitor's own request, against two servers on this machine: one answers every request
    with a redirect to the other, which notes what reaches it."""

    def setUp(self):
        self.reached = []
        test = self

        class Second(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                test.reached.append(self.headers.get("Authorization"))
                body = b'{"status": "from the second server"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.second = http.server.HTTPServer(("127.0.0.1", 0), Second)
        target = f"http://127.0.0.1:{self.second.server_address[1]}/elsewhere"

        class First(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", target)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        self.first = http.server.HTTPServer(("127.0.0.1", 0), First)
        for server in (self.first, self.second):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{self.first.server_address[1]}/api/submission"

    def test_a_request_with_the_token_follows_no_redirect(self):
        with self.assertRaises(urllib.error.HTTPError) as raised:
            monitor.fetch_json(self.url, TOKEN)
        raised.exception.close()
        self.assertEqual(raised.exception.code, 302)
        self.assertEqual(self.reached, [], "the second server was never asked")

    def test_a_request_without_one_follows_it_as_before(self):
        self.assertEqual(monitor.fetch_json(self.url), {"status": "from the second server"})
        self.assertEqual(self.reached, [None])

    def test_saving_a_link_that_is_answered_with_a_redirect_keeps_it_unchecked(self):
        root = pathlib.Path(tempfile.mkdtemp(prefix="save-link-test."))
        self.addCleanup(shutil.rmtree, root, True)
        out = io.StringIO()
        with unittest.mock.patch.object(monitor, "SUBMIT_BASE", self.url.rsplit("/api/", 1)[0]), contextlib.redirect_stdout(out):
            code = monitor.cmd_save_link(root, read=lambda: LINK)
        self.assertEqual(code, 0)
        self.assertTrue(out.getvalue().startswith("Saved, but not checked: Palomar could not be asked (HTTP 302)"))
        self.assertNotIn(TOKEN, out.getvalue())
        self.assertEqual(self.reached, [])


class FromAnotherFolder(unittest.TestCase):
    """The script itself, started from a folder that is not the repository."""

    def setUp(self):
        self.parent = pathlib.Path(tempfile.mkdtemp(prefix="save-link-test."))
        self.addCleanup(shutil.rmtree, self.parent, True)
        self.root = self.parent / "a-repository"
        (self.root / "scripts").mkdir(parents=True)
        self.script = self.root / "scripts" / "palomar-monitor.py"
        shutil.copy(SCRIPT, self.script)
        self.env = {key: value for key, value in os.environ.items() if key != "PALOMAR_TOKEN"}

    def run_script(self, *arguments, pasted=""):
        return subprocess.run([sys.executable, str(self.script), *arguments], input=pasted, capture_output=True,
                              text=True, cwd="/", env=self.env)

    def test_other_text_piped_in_is_refused_wherever_it_is_run_from(self):
        result = self.run_script("--save-link", pasted="not a link at all\n")
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stdout.startswith("NOT saved:"))
        self.assertFalse((self.root / ".palomar").exists())

    def test_save_link_takes_no_token_on_the_command_line(self):
        result = self.run_script("--save-link", "--token", LINK, pasted=LINK + "\n")
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr.startswith("error: --save-link takes no --token"))
        self.assertNotIn(TOKEN, result.stdout + result.stderr)
        self.assertFalse((self.root / ".palomar").exists())

    def test_a_file_with_no_link_in_it_is_said(self):
        (self.root / ".palomar").mkdir()
        (self.root / ".palomar" / "token").write_text("  \n\n", encoding="utf-8")
        result = self.run_script("--wait")
        self.assertEqual(result.returncode, 2)
        self.assertIn(".palomar/token is here (4 bytes) and no link could be read from it", result.stderr)

    def test_no_link_saved_says_how_to_save_one(self):
        result = self.run_script("--wait")
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr.startswith("error: set $PALOMAR_TOKEN"))
        self.assertIn(f"{self.script.resolve()} --save-link", result.stderr)
        self.assertNotIn("is here and is empty", result.stderr)
        self.assertNotIn("folder above", result.stderr)

    def test_an_empty_file_and_a_file_in_the_folder_above_are_said_and_never_read(self):
        (self.root / ".palomar").mkdir()
        (self.root / ".palomar" / "token").write_text("", encoding="utf-8")
        (self.parent / ".palomar").mkdir()
        (self.parent / ".palomar" / "token").write_text(LINK + "\n", encoding="utf-8")
        result = self.run_script("--wait")
        self.assertEqual(result.returncode, 2)
        self.assertIn(".palomar/token is here and is empty", result.stderr)
        self.assertIn("A .palomar/token is in the folder above this repository", result.stderr)
        self.assertIn(f"{len(LINK) + 1} bytes", result.stderr)
        self.assertNotIn(TOKEN, result.stdout + result.stderr)



class RegisteredEntry(unittest.TestCase):
    """`--registered` with `--expect-repo` and `--expect-commit`: the check `release.sh` makes."""

    PID = "PALOMAR-2026-01-02-000003"
    SHA = "a" * 40

    def stand_in(self, entries, listed, versions_fail=None):
        def fetch(url, token=""):
            self.assertEqual(token, "")
            if url.endswith(f"/versions/{self.PID}.json"):
                if versions_fail:
                    versions_fail(url)
                return {"entries": [{"version": v} for v in listed]}
            for v, entry in entries.items():
                if url.endswith(f"/entries/{self.PID}-v{v}.json"):
                    if isinstance(entry, Exception):
                        raise entry
                    return entry
            raise urllib.error.HTTPError(url, 404, "not found", {}, io.BytesIO(b""))
        return fetch

    def ask(self, expect_repo="", expect_commit="", version=1, entries=None, listed=(1,), versions_fail=None, pid=None):
        """Runs the monitor's main() with these options, as release.sh does, against a stand-in Palomar."""
        entries = entries if entries is not None else {
            1: {"title": "A paper", "source": {"repository": "Someone/A-Paper", "commit": self.SHA}},
        }
        argv = ["palomar-monitor.py", "--registered", pid or self.PID, "--version", str(version)]
        if expect_repo:
            argv += ["--expect-repo", expect_repo]
        if expect_commit:
            argv += ["--expect-commit", expect_commit]
        out, err = io.StringIO(), io.StringIO()
        with unittest.mock.patch.object(monitor, "fetch_json", self.stand_in(entries, listed, versions_fail)), \
                unittest.mock.patch.object(sys, "argv", argv), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = monitor.main()
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_the_entry_that_names_the_repository_and_commit_matches(self):
        code, out, _ = self.ask("someone/a-paper", self.SHA.upper())
        self.assertEqual(code, 0)
        self.assertIn("MATCH:", out)
        self.assertNotIn("Follow-up checklist", out)

    def test_another_commit_or_repository_is_a_mismatch(self):
        for repo, commit, said in (
            ("someone/a-paper", "b" * 40, "the commit"),
            ("someone/another", self.SHA, "the repository"),
        ):
            code, out, err = self.ask(repo, commit)
            self.assertEqual(code, 4, (repo, commit))
            self.assertIn("MISMATCH:", err)
            self.assertIn(said, err)
            self.assertNotIn("MATCH:", out)

    def test_an_entry_with_no_commit_is_never_a_match(self):
        code, _, err = self.ask("someone/a-paper", self.SHA, entries={1: {"source": {}}})
        self.assertEqual(code, 4)
        self.assertIn("MISMATCH:", err)

    def test_the_version_asked_for_is_the_one_compared(self):
        entries = {
            1: {"source": {"repository": "someone/a-paper", "commit": "b" * 40}},
            2: {"source": {"repository": "someone/a-paper", "commit": self.SHA}},
        }
        self.assertEqual(self.ask("someone/a-paper", self.SHA, 1, entries, (1, 2))[0], 4)
        self.assertEqual(self.ask("someone/a-paper", self.SHA, 2, entries, (1, 2))[0], 0)

    def test_an_entry_not_yet_public_is_registration_under_way(self):
        code, out, _ = self.ask("someone/a-paper", self.SHA, version=2)
        self.assertEqual(code, 3)
        self.assertIn(f"Public versions of {self.PID} so far: v1. v2 is not public.", out)
        code, out, _ = self.ask("someone/a-paper", self.SHA, listed=())
        self.assertEqual(code, 3)
        self.assertNotIn("Public versions", out)

    def test_an_entry_palomar_answers_404_for_is_registration_under_way(self):
        def gone(url):
            raise urllib.error.HTTPError(url, 404, "not found", {}, io.BytesIO(b""))
        self.assertEqual(self.ask("someone/a-paper", self.SHA, versions_fail=gone)[0], 3)
        entries = {1: urllib.error.HTTPError("x", 404, "not found", {}, io.BytesIO(b""))}
        self.assertEqual(self.ask("someone/a-paper", self.SHA, entries=entries)[0], 3)

    def test_when_palomar_cannot_be_asked_it_exits_1(self):
        def broken(url):
            raise urllib.error.HTTPError(url, 500, "broken", {}, io.BytesIO(b""))
        for fail in (unreachable_url, broken):
            self.assertEqual(self.ask("someone/a-paper", self.SHA, versions_fail=fail)[0], 1)
        entries = {1: urllib.error.URLError("no route to host")}
        self.assertEqual(self.ask("someone/a-paper", self.SHA, entries=entries)[0], 1)

    def test_a_malformed_id_or_version_is_refused(self):
        self.assertEqual(self.ask("someone/a-paper", self.SHA, pid="PALOMAR-1")[0], 2)
        self.assertEqual(self.ask("someone/a-paper", self.SHA, version=0)[0], 2)

    def test_a_missing_or_null_value_never_matches_and_is_not_shown_as_a_placeholder(self):
        for source in ({}, {"repository": None, "commit": None}):
            code, out, err = self.ask("<owner>/<repo>", entries={1: {"source": source}})
            self.assertEqual(code, 4, source)
            self.assertIn("the repository (none)", err)
            self.assertNotIn("None,", err)

    def test_without_expectations_the_checklist_gives_the_whole_release_command(self):
        code, out, _ = self.ask()
        self.assertEqual(code, 0)
        self.assertIn(f"--palomar-id {self.PID}", out)
        self.assertNotIn("--entry-version", out)
        entries = {2: {"source": {"repository": "someone/a-paper", "commit": self.SHA}}}
        code, out, _ = self.ask(version=2, entries=entries, listed=(1, 2))
        self.assertIn(f"--palomar-id {self.PID} --entry-version 2", out)


if __name__ == "__main__":
    unittest.main(verbosity=1)
