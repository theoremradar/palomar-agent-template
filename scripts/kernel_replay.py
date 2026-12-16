#!/usr/bin/python3 -I
"""Development checks for Lean 4.37. Palomar's full workflow owns the official verdict.

On Linux Lake binds this executable and its export back into the checker
sandbox, even when the checkout is under a masked home directory. Keep this
file self-contained. Only the local path builds and exports outside Lake's
Comparator sandbox. See PalomarSubmission scripts/kernel_outcomes.py.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time


class VerificationError(Exception):
    pass


TOOLS = ("con-ron", "con-leche", "nanoda_bin")
AXIOMS = {"propext", "Quot.sound", "Classical.choice"}
STACK = re.compile(r"^(?:thread '[^'\n]*' has overflowed its stack|fatal runtime error: stack overflow)$", re.M)
# Several workers can panic. Require every report in stderr to match so
# a quoted capacity message or a concurrent rejection cannot be hidden.
INDEX_REPORT = (
    r"(?:thread '[^'\n]*'(?: \([0-9]+\))? panicked at "
    r"(?:[A-Za-z0-9_.-]+/)*src/util\.rs:[0-9]+:[0-9]+:\n)?"
    r"index [0-9]+ exceeds 31-bit capacity"
    r"(?:\nnote: run with `RUST_BACKTRACE=1` environment variable to display a backtrace)?"
)
INDEX_CAPACITY = re.compile(rf"{INDEX_REPORT}(?:\n+{INDEX_REPORT})*")
ALLOCATION = re.compile(r"memory allocation of [0-9]+ bytes failed")
# Lean 4.37 pins con-ron 45af676e. std_io.rs::hoisted writes a counted
# scheduling note to stderr. Accept only a single note naming Nat declarations.
NAT_DECL = r"Nat(?:\.[A-Za-z_][A-Za-z_0-9']*)+"
HOISTED = re.compile(
    r"con-ron: ([1-9][0-9]*) declarations hoisted ahead of the pinned Nat operations "
    rf"they ground: ({NAT_DECL}(?:, {NAT_DECL})*)\n?"
)


def classify(name, code, stdout, stderr):
    """Return the reason for a non-verdict, or None on acceptance. Fail closed."""
    if name == "nanoda_bin":
        if code == 0:
            return None
        if code == 2 and re.search(r"^Declined: ", stderr, re.M):
            return "unsupported input"
        if code == 101 and INDEX_CAPACITY.fullmatch(stderr.strip()):
            return "size limit"
        if code == -6:
            lines = [line for line in stderr.splitlines() if line.strip()]
            if lines and all(STACK.fullmatch(line) or ALLOCATION.fullmatch(line) for line in lines):
                return "stack or allocation limit"
        raise VerificationError(f"NanoDa rejection or unexpected failure (exit {code})")

    if code == 1:
        raise VerificationError(f"{name} rejected the export")
    if name == "con-ron" and code == 0:
        note = HOISTED.fullmatch(stderr)
        if note and note[1] == str(note[2].count(", ") + 1) and len(stdout.splitlines()) == 1:
            # The normal verified verdict is still required on stdout.
            stderr = ""
    # Declaration names can appear in diagnostics. Never choose between
    # conflicting verdicts or promote a nonzero exit to acceptance.
    lines = [s[len(name) + 2:] for s in (stdout + "\n" + stderr).splitlines()
             if s.startswith(name + ": ") and not s.startswith(name + ": stats: ")]
    if len(lines) == 1:
        line = lines[0]
        if code == 0 and re.fullmatch(
            r"accepted [1-9][0-9]* declarations \(--verified\)(?: t=[0-9]+(?:\.[0-9]+)?s)?", line
        ):
            return None
        if code == 2 and line.startswith(("declined: ", "not implemented yet: ")):
            return "declined"
        if code == 3 and line.startswith("error: fuel exhausted: "):
            return "fuel exhausted"
    if not lines and code == -6 and STACK.search(stderr):
        return "stack overflow"
    raise VerificationError(f"{name} unexpected or ambiguous result (exit {code})")


def attempt(binary, args, timeout):
    start = time.monotonic()
    print(f"==> {binary.name} (limit {timeout}s)", flush=True)
    # Keep Rust backtrace frames out of NanoDa diagnostics. Never discard
    # arbitrary trailing text when deciding whether a panic is advisory.
    env = dict(os.environ, RUST_BACKTRACE="0") if binary.name == "nanoda_bin" else None
    try:
        proc = subprocess.run([str(binary), *args], capture_output=True, timeout=timeout,
                              text=True, errors="replace", env=env)
    except subprocess.TimeoutExpired:
        reason = "time limit"
    else:
        try:
            reason = classify(binary.name, proc.returncode, proc.stdout, proc.stderr)
        except VerificationError as error:
            # Quote untrusted diagnostics, including any workflow command text.
            diagnostic = ascii((proc.stdout + "\n" + proc.stderr)[-2000:])
            print("diagnostic:", diagnostic.replace("::", r"\x3a\x3a").replace("#", r"\x23"), file=sys.stderr)
            raise VerificationError(f"{error} after {time.monotonic() - start:.2f}s") from error
    print(f"{binary.name}: {reason or 'accepted'} ({time.monotonic() - start:.2f}s)", flush=True)
    return reason


def require_tools(bindir, tools=TOOLS):
    for name in tools:
        binary = bindir / name
        if not binary.is_file() or not os.access(binary, os.X_OK):
            raise VerificationError(f"missing executable {binary} (check the pinned Lean toolchain)")


def replay(bindir, export, axioms, limits):
    require_tools(bindir)
    if not export.is_file() or not export.stat().st_size:
        raise VerificationError("missing or empty export")
    ron, leche, nano = limits
    args = ["--jobs=2", "--verified", str(export)]
    if attempt(bindir / "con-ron", args, ron):
        print("WARN: con-ron inconclusive, trying con-leche on the same export", flush=True)
        if attempt(bindir / "con-leche", args, leche):
            raise VerificationError("neither independent checker could decide")
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "nanoda.json"
        cfg.write_text(json.dumps(dict(
            export_file_path=str(export), permitted_axioms=axioms,
            unpermitted_axiom_hard_error=True, nat_extension=True,
            string_extension=True, num_threads=4,
        )), encoding="utf-8")
        if attempt(bindir / "nanoda_bin", [str(cfg)], nano):
            print("WARN: NanoDa gave no verdict (advisory)", flush=True)
    print("PASS: independent replay complete", flush=True)


def positive(value):
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("expected a positive number of seconds")
    return n


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    local = modes.add_parser("local")
    local.add_argument("--con-ron-timeout", type=positive, default=120)
    local.add_argument("--con-leche-timeout", type=positive, default=300)
    local.add_argument("--nanoda-timeout", type=positive, default=300)
    comparator = modes.add_parser("comparator")
    comparator.add_argument("--skip-cache", action="store_true")
    checker = modes.add_parser("checker")
    checker.add_argument("bindir", type=Path)
    checker.add_argument("axioms", type=json.loads)
    checker.add_argument("export", type=Path)
    options = parser.parse_args()
    if options.mode == "checker":
        replay(options.bindir, options.export, options.axioms, (600, 1200, 300))
        return

    config = json.loads(Path("comparator.json").read_text(encoding="utf-8"))
    if not isinstance(config, dict) or "external_kernels" in config:
        raise VerificationError("expected an object without external_kernels")
    axioms = config["permitted_axioms"]
    if not isinstance(axioms, list) or not all(isinstance(a, str) and a in AXIOMS for a in axioms):
        raise VerificationError("invalid permitted_axioms")
    bindir = Path(subprocess.check_output(["lean", "--print-prefix"], text=True).strip()) / "bin"
    require_tools(bindir, (*TOOLS, "leanexport") if options.mode == "local" else TOOLS)
    with tempfile.TemporaryDirectory() as tmp:
        if options.mode == "comparator":
            # Lake 4.37 passes the solution path to a non-NanoDa callback and
            # still runs its own Lean kernel. Only the callback times replays.
            config.pop("enable_nanoda", None)
            config["external_kernels"] = {
                "independent": [str(Path(__file__).resolve()), "checker", str(bindir), json.dumps(axioms)]
            }
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            if not options.skip_cache:
                subprocess.run(["lake", "exe", "cache", "get"], check=True)
            subprocess.run(["lake", "comparator", "--config", str(path)], check=True)
        else:
            module = config["solution_module"]
            names = config["theorem_names"]
            holes = config.get("definition_names", [])
            if not names or not isinstance(names, list) or not isinstance(holes, list):
                raise VerificationError("invalid declaration lists")
            subprocess.run(["lake", "build", module], check=True)
            export = Path(tmp) / "solution.ndjson"
            with export.open("wb") as out:
                subprocess.run(["lake", "env", str(bindir / "leanexport"), module, "--",
                                *names, *holes], stdout=out, check=True)
            replay(bindir, export, axioms, (options.con_ron_timeout, options.con_leche_timeout,
                                            options.nanoda_timeout))


if __name__ == "__main__":
    try:
        main()
    except (VerificationError, OSError, subprocess.CalledProcessError, ValueError, KeyError) as exc:
        sys.exit(f"FAIL: {exc}")
