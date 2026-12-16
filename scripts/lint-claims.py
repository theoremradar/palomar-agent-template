#!/usr/bin/env python3
"""Reject run-specific kernel claims in public docs/metadata unless linked to a run URL.

Run-specific claims such as 'all three kernels accepted', 'con-ron completed', or
'Checked by Lean's kernel, NanoDa and con-ron' have caused Palomar withdrawals when
later CI/registry runs differed (e.g. con-ron timeout).
Use run-independent wording (e.g. 'can be verified locally with NanoDa', 'Palomar
runs independent checks') or link the exact GitHub Actions run URL in
the same paragraph (allowed in docs/comments only; never in formalization.yaml,
.zenodo.json, or CITATION.cff). For rare benign prose in docs/comments, append
`lint-claims: ignore` to the paragraph.
"""
import pathlib
import re
import sys

NO_URL_EXEMPTION_FILES = {
    "formalization.yaml",
    ".zenodo.json",
    "CITATION.cff",
}

FIXED_TARGETS = [
    "README.md",
    "AGENTS.md",
    "formalization.yaml",
    ".zenodo.json",
    "CITATION.cff",
    "Challenge.lean",
    "Solution.lean",
]

SKIP_DIRS = {".git", ".lake", ".arxiv", ".palomar", ".swarm", "scripts"}

KERNEL = (
    r"(?:\bcon-(?:ron|leche)\b|\bnanoda\b|"
    r"\b(?:all\s+)?(?:three|four|3|4)\s+kernels\b|"
    r"\b(?:all|both|every|external)\s+kernels?\b)"
)
RESULT_VERB = (
    r"(?:(?<!\bto\s)\baccept\b|\b(?:accepted|accepts|passed|passes|completed|completes|"
    r"verified|verifies|succeeded|succeeds|checked|replayed|agreed|agrees|agree|"
    r"confirmed|confirms)\b|\bexit\s+code\s+0\b|[✓✔✅])"
)

# Policy/conditional/modal constructions that describe CI rules or capabilities rather than a run result.
BENIGN_POLICY_RE = re.compile(
    r"\b(?:can\s+be\s+(?:verified|checked)|"
    r"is\s+(?:checked|verified)\s+by\s+ci|"
    r"every\s+(?:push|commit|pr)\s+is\s+(?:checked|verified)|"
    r"(?:only\s+)?when\s+(?:nanoda|con-ron|con-leche|all|both|every|external)|"
    r"checked\s+against\s+lean\s+and\s+external\s+kernels|"
    r"never\s+(?:claim|write|state|assert))\b",
    re.IGNORECASE,
)

# Split paragraphs into sentences on period followed by whitespace (not version numbers like v4.35.0).
SENTENCE_SPLIT_RE = re.compile(r"(?<=\S)\.\s+")

FORBIDDEN_PATTERNS = [
    re.compile(rf"{KERNEL}.*{RESULT_VERB}", re.IGNORECASE),
    re.compile(rf"{RESULT_VERB}.*{KERNEL}", re.IGNORECASE),
]

RUN_URL_RE = re.compile(r"https://github\.com/[^/\s]+/[^/\s]+/actions/runs/\d+")
IGNORE_MARKER = "lint-claims: ignore"


def collect_targets(root: pathlib.Path) -> list[pathlib.Path]:
    paths: list[pathlib.Path] = []
    seen: set[pathlib.Path] = set()

    def add(p: pathlib.Path) -> None:
        if p.is_file() and p not in seen:
            seen.add(p)
            paths.append(p)

    for rel in FIXED_TARGETS:
        add(root / rel)

    docs_dir = root / "docs"
    if docs_dir.is_dir():
        for p in sorted(docs_dir.rglob("*.md")):
            add(p)

    for p in sorted(root.rglob("*.lean")):
        rel_parts = p.relative_to(root).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        add(p)

    return paths


def iter_paragraphs(text: str) -> list[tuple[int, str]]:
    paragraphs: list[tuple[int, str]] = []
    lines = text.splitlines()
    buf: list[str] = []
    start_line = 1
    for idx, line in enumerate(lines, 1):
        if line.strip() == "":
            if buf:
                paragraphs.append((start_line, " ".join(s.strip() for s in buf)))
                buf = []
        else:
            if not buf:
                start_line = idx
            buf.append(line)
    if buf:
        paragraphs.append((start_line, " ".join(s.strip() for s in buf)))
    return paragraphs


def sentence_has_claim(sentence: str) -> bool:
    if BENIGN_POLICY_RE.search(sentence):
        return False
    return any(pat.search(sentence) for pat in FORBIDDEN_PATTERNS)


def main() -> int:
    root = pathlib.Path(__file__).resolve().parents[1]
    failed = False
    for path in collect_targets(root):
        rel = str(path.relative_to(root))
        allow_exemptions = rel not in NO_URL_EXEMPTION_FILES
        text = path.read_text(encoding="utf-8")
        for lineno, para in iter_paragraphs(text):
            if allow_exemptions and (RUN_URL_RE.search(para) or IGNORE_MARKER in para):
                continue
            for sentence in SENTENCE_SPLIT_RE.split(para):
                if sentence_has_claim(sentence):
                    reason = (
                        "run-specific kernel claim is forbidden in metadata files"
                        if not allow_exemptions
                        else "run-specific kernel claim without an explicit GitHub Actions run URL"
                    )
                    print(f"FAIL: {rel}:{lineno}: {reason}:\n  {para}", file=sys.stderr)
                    failed = True
                    break
    if not failed:
        print("PASS: no unlinked run-specific kernel claims found.")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
