"""Offline decision tests. CI separately exercises the real sandboxed callback."""
import importlib.util
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


kernel = script("kernel_replay")
claims = script("lint-claims")


class Decisions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bin = Path(tmp.name)
        for name in kernel.TOOLS:
            path = self.bin / name
            path.touch()
            path.chmod(0o700)
        self.export = self.bin / "export file"
        self.export.write_bytes(b"fixture")
        self.calls = []

    def simulate(self, outcomes, expected, fail=False):
        def run(argv, **kwargs):
            name = Path(argv[0]).name
            self.calls.append(name)
            if name == "nanoda_bin":
                cfg = json.loads(Path(argv[1]).read_text())
                self.assertEqual(cfg["export_file_path"], str(self.export))
                self.assertTrue(cfg["unpermitted_axiom_hard_error"])
            else:
                self.assertEqual(argv[1:], ["--jobs=2", "--verified", str(self.export)])
            result = outcomes.get(name, (0, f"{name}: accepted 66 declarations (--verified)"))
            if result == "timeout":
                raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
            return subprocess.CompletedProcess(argv, result[0], "", result[1])

        log = io.StringIO()
        with patch.object(subprocess, "run", run), redirect_stdout(log), redirect_stderr(log):
            args = self.bin, self.export, [], (5, 5, 5)
            if fail:
                with self.assertRaises(kernel.VerificationError):
                    kernel.replay(*args)
            else:
                kernel.replay(*args)
        self.assertEqual(self.calls, expected)
        self.assertEqual("PASS:" in log.getvalue(), not fail)
        return log.getvalue()

    def test_accept_skips_fallback(self):
        self.simulate({}, ["con-ron", "nanoda_bin"])

    def test_rejection_final(self):
        self.simulate({"con-ron": (1, "con-ron: declined: text")}, ["con-ron"], True)

    def test_timeout_hands_over(self):
        self.simulate({"con-ron": "timeout"}, list(kernel.TOOLS))

    def test_fallback_rejects(self):
        self.simulate({"con-ron": (2, "con-ron: declined: large"),
                       "con-leche": (1, "con-leche: invalid: bad")},
                      ["con-ron", "con-leche"], True)

    def test_inconclusive(self):
        self.simulate({"con-ron": (3, "con-ron: error: fuel exhausted: x"),
                       "con-leche": "timeout"}, ["con-ron", "con-leche"], True)

    def test_nanoda_capacity(self):
        log = self.simulate({"nanoda_bin": (101, "index 123 exceeds 31-bit capacity")},
                            ["con-ron", "nanoda_bin"])
        self.assertIn("WARN: NanoDa", log)

    def test_nanoda_rejection(self):
        self.simulate({"nanoda_bin": (101, "type mismatch")}, ["con-ron", "nanoda_bin"], True)

    def test_ambiguous_and_unexpected(self):
        accepted = "con-ron: accepted 6 declarations (--verified)"
        for code, text in [(0, ""), (0, accepted + "\ncon-ron: invalid: x"),
                           (0, accepted.replace("verified", "trusted")),
                           (137, ""), (124, ""), (2, "bad"), (3, "internal error")]:
            with self.subTest(code=code, text=text), self.assertRaises(kernel.VerificationError):
                kernel.classify("con-ron", code, "", text)
        self.assertIsNone(kernel.classify("con-leche", 0, "con-leche: stats: check pool",
                                         "con-leche: accepted 10 declarations (--verified) t=0.1s"))

    def test_nanoda_timeout(self):
        log = self.simulate({"nanoda_bin": "timeout"}, ["con-ron", "nanoda_bin"])
        self.assertIn("WARN: NanoDa", log)

    def test_unexpected_kill_is_not_a_timeout(self):
        for name in kernel.TOOLS:
            for code in (-9, 137, 124):
                with self.subTest(name=name, code=code), self.assertRaises(kernel.VerificationError):
                    kernel.classify(name, code, "", "")

    def test_missing_checker(self):
        (self.bin / "con-leche").unlink()
        self.simulate({}, [], True)

    def test_missing_sandbox(self):
        (self.bin / "dirname").symlink_to("/usr/bin/dirname")
        result = subprocess.run(["/bin/bash", str(ROOT / "scripts/run-comparator.sh")],
                                env={"PATH": str(self.bin)}, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing bwrap", result.stderr)

    def test_comparator_failure_propagates(self):
        def fail(argv, **kwargs):
            self.assertEqual(argv[:3], ["lake", "comparator", "--config"])
            cfg = json.loads(Path(argv[3]).read_text())
            self.assertNotIn("enable_nanoda", cfg)
            cmd = cfg["external_kernels"]["independent"]
            self.assertEqual(cmd[1], "checker")
            self.assertTrue(Path(cmd[0]).stat().st_mode & 0o111)
            raise subprocess.CalledProcessError(137, argv)

        with patch.object(sys, "argv", ["test", "comparator", "--skip-cache"]), \
                patch.object(kernel, "require_tools"), \
                patch.object(subprocess, "check_output", return_value="/prefix"), \
                patch.object(subprocess, "run", fail), self.assertRaises(subprocess.CalledProcessError):
            kernel.main()

    def test_claims(self):
        for claim in ("con-leche accepted", "Checked by con-leche", "All four kernels passed"):
            self.assertTrue(claims.sentence_has_claim(claim))
        self.assertFalse(claims.sentence_has_claim("Use con-leche when con-ron cannot decide."))


if __name__ == "__main__":
    unittest.main()
