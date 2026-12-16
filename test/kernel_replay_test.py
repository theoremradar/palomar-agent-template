"""Offline decision tests. CI separately exercises the real sandboxed callback."""
import importlib.util
import io
import json
import os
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
        # Run in an isolated project regardless of the caller's cwd.
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(tmp.name)
        self.bin = Path.cwd() / "bin"
        self.bin.mkdir()
        for name in kernel.TOOLS:
            path = self.bin / name
            path.touch()
            path.chmod(0o700)
        self.export = self.bin / "export file"
        self.export.write_bytes(b"fixture")
        self.calls = []

    def configure(self, **overrides):
        cfg = json.loads((ROOT / "comparator.json").read_text())
        cfg.update(overrides)
        Path("comparator.json").write_text(json.dumps(cfg))

    def simulate(self, outcomes, expected, fail=False):
        def run(argv, **kwargs):
            name = Path(argv[0]).name
            self.calls.append(name)
            if name == "nanoda_bin":
                self.assertEqual(kwargs["env"]["RUST_BACKTRACE"], "0")
                cfg = json.loads(Path(argv[1]).read_text())
                self.assertEqual(cfg["export_file_path"], str(self.export))
                self.assertTrue(cfg["unpermitted_axiom_hard_error"])
            else:
                self.assertIsNone(kwargs.get("env"))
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
        with patch.dict(os.environ, RUST_BACKTRACE="full"):
            log = self.simulate({"nanoda_bin": (101, "index 123 exceeds 31-bit capacity")},
                                ["con-ron", "nanoda_bin"])
            self.assertEqual(os.environ["RUST_BACKTRACE"], "full")
        self.assertIn("WARN: NanoDa", log)

    def test_nanoda_worker_reports_must_all_be_capacity_panics(self):
        first = ("thread 'thread_0' (123) panicked at src/util.rs:45:6:\n"
                 "index 2147483648 exceeds 31-bit capacity\n")
        second = first.replace("thread_0", "thread_1").replace("src/", "nanoda_lib/src/")
        for separator in ("", "\n"):
            self.assertEqual(kernel.classify("nanoda_bin", 101, "", first + separator + second),
                             "size limit")
        for other in ("type mismatch", second.replace("util.rs", "tc.rs"),
                      "stack backtrace:\n   0: rust_begin_unwind", "memory allocation of 12 bytes failed"):
            with self.subTest(other=other), self.assertRaises(kernel.VerificationError):
                kernel.classify("nanoda_bin", 101, "", first + other)

    def test_nanoda_resource_diagnostics_require_matching_exit(self):
        allocation = "memory allocation of 4096 bytes failed\n"
        self.assertIn("allocation", kernel.classify("nanoda_bin", -6, "", allocation * 2))
        for code, text in ((101, allocation), (-6, "index 123 exceeds 31-bit capacity"),
                           (-6, "type mismatch\nfatal runtime error: stack overflow"), (-6, "")):
            with self.subTest(code=code, text=text), self.assertRaises(kernel.VerificationError):
                kernel.classify("nanoda_bin", code, "", text)

    def test_nanoda_panic_and_quoted_capacity(self):
        message = "index 2147483648 exceeds 31-bit capacity"
        panic = ("\nthread 'thread_0' (123) panicked at src/util.rs:45:6:\n" + message +
                 "\nnote: run with `RUST_BACKTRACE=1` environment variable to display a backtrace\n")
        self.assertEqual(kernel.classify("nanoda_bin", 101, "", panic), "size limit")
        self.assertEqual(kernel.classify("nanoda_bin", 101, "", panic * 2), "size limit")
        for code in (101, -6):
            for text in (f"type mismatch in «{message}»", f"rejected\n{message}\n",
                         message + " in theorem", "type mismatch\nmemory allocation of 12 bytes failed"):
                with self.subTest(code=code, text=text), self.assertRaises(kernel.VerificationError):
                    kernel.classify("nanoda_bin", code, "", text)

    def test_nanoda_decline_requires_matching_diagnostic(self):
        log = self.simulate({"nanoda_bin": (2, "Declined: unsupported input")}, ["con-ron", "nanoda_bin"])
        self.assertIn("WARN: NanoDa", log)
        with self.assertRaises(kernel.VerificationError):
            kernel.classify("nanoda_bin", 2, "", "type mismatch")

    def test_stack_and_allocation_limits(self):
        stack = "thread 'main' has overflowed its stack\nfatal runtime error: stack overflow"
        allocation = "memory allocation of 4096 bytes failed"
        for name in kernel.TOOLS:
            with self.subTest(name=name):
                self.assertIn("stack", kernel.classify(name, -6, "", stack))
                with self.assertRaises(kernel.VerificationError):
                    kernel.classify(name, -6, "", "unexpected abort")
                if name == "nanoda_bin":
                    self.assertIn("allocation", kernel.classify(name, -6, "", allocation))
                else:
                    with self.assertRaises(kernel.VerificationError):
                        kernel.classify(name, -6, "", allocation)

    def test_not_implemented_hands_over(self):
        self.simulate({"con-ron": (2, "con-ron: not implemented yet: feature")}, list(kernel.TOOLS))

    def test_diagnostic_is_quoted_on_one_line(self):
        text = "invalid\n::warning::bad\r\n##[error]bad\x1b"
        log = self.simulate({"con-ron": (1, text)}, ["con-ron"], True)
        self.assertEqual(len(log.splitlines()), 2)
        self.assertIn(r"invalid\n", log)
        self.assertIn(r"\x1b", log)
        self.assertNotIn("::warning::", log)
        self.assertNotIn("##[error]", log)

    def test_no_empty_verdict(self):
        for name in ("con-ron", "con-leche"):
            for count in ("0", "00"):
                with self.subTest(name=name, count=count), self.assertRaises(kernel.VerificationError):
                    kernel.classify(name, 0, "", f"{name}: accepted {count} declarations (--verified)")

    def test_con_ron_nat_hoisting(self):
        verdict = "con-ron: accepted 3466 declarations (--verified)\n"
        note = ("con-ron: 2 declarations hoisted ahead of the pinned Nat operations "
                "they ground: Nat.mul._f, Nat.mul\n")
        self.assertIsNone(kernel.classify("con-ron", 0, verdict, note))
        single = note.replace("2 declarations", "1 declarations").replace("Nat.mul._f, ", "")
        self.assertIsNone(kernel.classify("con-ron", 0, verdict, single))
        for code, stdout, stderr in [
            (0, "", note),
            (0, verdict + "unexpected\n", note),
            (0, verdict, note + "unexpected\n"),
            (0, verdict, note.replace("Nat.mul._f", "Nat.mul._f: invalid")),
            (0, verdict + note, ""),
            (0, verdict, note * 2),
            (0, verdict, note + verdict),
            (0, verdict, note + "con-ron: invalid: x\n"),
            (0, verdict, note.replace("Nat.mul._f", "unexpected")),
            (0, verdict, note.replace("2 declarations", "3 declarations")),
            (0, verdict.replace("3466", "0"), note),
            (1, verdict, note),
            (2, "", note + "con-ron: declined: unsupported\n"),
            (137, verdict, note),
        ]:
            with self.subTest(code=code, stdout=stdout, stderr=stderr), self.assertRaises(kernel.VerificationError):
                kernel.classify("con-ron", code, stdout, stderr)
        with self.assertRaises(kernel.VerificationError):
            kernel.classify("con-leche", 0, verdict.replace("con-ron", "con-leche"),
                            note.replace("con-ron", "con-leche"))

    def test_nanoda_rejection(self):
        self.simulate({"nanoda_bin": (101, "type mismatch")}, ["con-ron", "nanoda_bin"], True)

    def test_ambiguous_and_unexpected(self):
        accepted = "con-ron: accepted 6 declarations (--verified)"
        for code, text in [(0, ""), (0, accepted + "\ncon-ron: invalid: x"),
                           (0, accepted + " t=..s"),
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

    def test_missing_local_exporter_stops_before_build(self):
        self.configure()
        with patch.object(sys, "argv", ["test", "local"]), \
                patch.object(subprocess, "check_output", return_value=str(self.bin.parent)), \
                patch.object(subprocess, "run") as run:
            with self.assertRaisesRegex(kernel.VerificationError, "missing executable .*leanexport"):
                kernel.main()
            run.assert_not_called()

    def test_invalid_configuration_stops_before_tool_lookup(self):
        for field, value in (("external_kernels", {}), ("permitted_axioms", ["sorryAx"]),
                             ("permitted_axioms", [[]]), ("permitted_axioms", "propext")):
            self.configure(**{field: value})
            with self.subTest(field=field, value=value), patch.object(sys, "argv", ["test", "comparator"]), \
                    patch.object(subprocess, "check_output") as lookup:
                with self.assertRaisesRegex(kernel.VerificationError, field):
                    kernel.main()
                lookup.assert_not_called()

    def test_nonpositive_timeouts(self):
        for name in ("con-ron", "con-leche", "nanoda"):
            for value in ("0", "-1"):
                argv = ["test", "local", f"--{name}-timeout", value]
                with self.subTest(argv=argv), patch.object(sys, "argv", argv), redirect_stderr(io.StringIO()) as err:
                    with self.assertRaises(SystemExit) as exit_error:
                        kernel.main()
                    self.assertEqual(exit_error.exception.code, 2)
                    self.assertIn("expected a positive number of seconds", err.getvalue())

    def test_missing_sandbox(self):
        (self.bin / "dirname").symlink_to("/usr/bin/dirname")
        result = subprocess.run(["/bin/bash", str(ROOT / "scripts/run-comparator.sh")],
                                env={"PATH": str(self.bin)}, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing bwrap", result.stderr)

    def test_comparator_failure_propagates(self):
        self.configure()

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
