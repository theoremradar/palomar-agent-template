# palomar-agent-template

A harness-agnostic (**Claude Code**, **Codex**, **Antigravity**, **Grok Build**, **GitHub Copilot**, or another) GitHub Template Repository for formalizing mathematical and ML/AI theorems from arXiv in **Lean 4**, verifying them for the **[Palomar Registry](https://palomar-registry.org/)**, and archiving releases on **Zenodo** (with DOI and ORCID citation metadata).

Built directly on upstream [`PalomarRegistry/PalomarTemplate`](https://github.com/PalomarRegistry/PalomarTemplate) with vendored verification scripts, cross-harness orchestration adapters (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.agents/skills/`, `.claude/`), macOS-compatible local checks, and release tooling.

## Prerequisites

Before running the local checks and release tooling, make sure you have:

- **`elan`** (Lean 4 toolchain manager; installs the pinned Lean toolchain automatically)
- **Ruby** 2.6 or later (the one that comes with macOS is enough; Bundler only if running the local license check)
- **Python 3.9+** (`str.removeprefix`, `Path.is_relative_to`, PEP 585 type hints)
- **GitHub CLI (`gh`)** signed in with `admin:repo_hook` (for Zenodo webhook verification in `release.sh`) and `gist` (if using the `palomar-submit.sh` fallback)
- **`curl` 7.76+** (`--fail-with-body` support)
- **`bubblewrap`** on Linux (required by `lake comparator`; macOS uses `scripts/kernels-local.sh`)

## Quickstart (creating a new formalization)

Most people point an agent at this repository and let it follow `AGENTS.md` and `docs/PROTOCOL.md`. These are the same steps by hand.

1. Create a new public GitHub repository from this template, clone it, and install the local pre-commit guard:
   ```bash
   ./scripts/install-git-hooks.sh
   ```
2. Check for prior formalizations before anything else:
   ```bash
   python3 scripts/check-prior-work.py 2601.12345v1 "paper title keywords"
   ```
   and run the GitHub and `formal-conjectures` searches it prints.
3. Decide what to formalize (Human Gate 1). List what the proof rests on: computation, results cited from other work, and theory Mathlib lacks. A proof that rests on a large computation gets a time-boxed feasibility test before the statement is written (`docs/PROTOCOL.md`, Stages 1 and 2).
4. Rename the placeholder library, fetch the prebuilt Mathlib cache, and fetch the pinned arXiv version's LaTeX source into `.arxiv/` (gitignored):
   ```bash
   ./scripts/init.sh MyTheoremName
   lake exe cache get
   python3 scripts/fetch-arxiv.py 2601.12345v1
   ```
   *(Once `init.sh` removes `PalomarTemplate.lean`, CI switches from template mode to derived-repository mode. The metadata job stays red until every `TEMPLATE:` placeholder in `formalization.yaml`, `.zenodo.json` and `CITATION.cff` is replaced and `.audit-pin` is recorded in step 5.)*
5. Write the statement and its metadata: `Challenge.lean`, `MyTheoremName/Defs.lean` (every definition the Challenge restates, in the same order), a non-vacuity theorem in `MyTheoremName/Basic.lean`, `comparator.json`, `formalization.yaml`, `CITATION.cff` and `.zenodo.json`. Then have the statement audited independently: a fresh context, read-only, on a different model from the one that wrote it. A different model family is an optional further check. Record the audit pin:
   ```bash
   python3 scripts/check-audit-pin.py --record --auditor "<the model or person that audited>" --drafter "<the model or person that wrote the statement>"
   ```
6. Prove the theorem across `MyTheoremName/Basic.lean`, `MyTheoremName/Lemmas/*.lean` and `Solution.lean`. A lemma is done when `./scripts/check-lemma.sh <Module> <Decl...>` passes for it, and `python3 scripts/check-frozen.py <freeze-commit>` shows that no statement fixed at the freeze has changed. Scripts that generate data a proof relies on go in `tools/`.
7. Replace this README with one for your formalization (CI rejects the template's), then run the full local verification suite before pushing:
   ```bash
   python3 scripts/check-lean-sources.py
   ruby scripts/validate-formalization.rb
   python3 scripts/validate-zenodo.py
   python3 scripts/check-audit-pin.py --require
   python3 scripts/lint-claims.py
   ./scripts/bump-palomar-submission.sh --check
   ./scripts/check-toolchain-sync.sh
   ./scripts/check-lemma.sh Solution
   ./scripts/check-lemma.sh MyTheoremName.Basic <the non-vacuity theorem>
   ./scripts/check-statements.sh
   ./scripts/kernels-local.sh
   ```
8. Push commit `A` to `main`, wait for green `CI`, and dispatch **Palomar Preflight** (`palomar-preflight.yml`) on exact commit `A`.
9. Submit commit `A` at **https://submit.palomar-registry.org/** via browser sign-in (primary route). Monitor status with `python3 scripts/palomar-monitor.py --review`.
10. After Palomar registers commit `A`, enable the repo in Zenodo and run:
    ```bash
    ./scripts/release.sh <owner>/<repo> v1.0.0 <40-char-commit-A> --palomar-id <PALOMAR-ID>
    ```
    The script ends by saying what is left, which `python3 scripts/after-release.py --palomar-id <the ID>` looks up again at any time. After a first release that is: the Palomar entry in the Zenodo record's metadata (no new version); the all-versions DOI in ORCID; and one untagged commit on `main` with the Palomar + Zenodo links in `README.md`, the all-versions DOI in `CITATION.cff` as a top-level `doi:` line, and the Palomar entry in `.zenodo.json` (`--write` adds the last two). After a later release usually nothing is left, as long as the README names no version. Telling the paper's author is optional: `scripts/draft-author-email.py` writes a draft for you to send yourself. The agent then closes the run: it says what now exists and offers a debrief.

## After a run: ask for a debrief

One debrief from an agent that has done the work finds problems that no review of the text does. When a run ends, finished or stopped early, the agent offers one, and asks you three questions of your own first; the questions are in `docs/PROTOCOL.md` (When the Run Ends). It sends nothing: the text is yours to pass on. If you maintain or use this template, send what it says to the template's maintainers.

## Verification

For trusted development on macOS or Linux, `scripts/kernels-local.sh` builds Solution and replays one export of the named declarations. Always run `./scripts/check-lemma.sh Solution` for the separate axiom check. Local replay can finish even when NanoDa gives no verdict. The limits in seconds are configurable with `--con-ron-timeout` (120), `--con-leche-timeout` (300) and `--nanoda-timeout` (300).

On Linux, `scripts/run-comparator.sh` runs sandboxed Lake Comparator. Its checker callback uses the same Solution export for each attempt, with limits of 600, 1200 and 300 seconds respectively. Comparator also runs Lean's kernel and checks statement agreement and axioms. Always check the final exit status.

Both paths use the pinned toolchain's con-ron and fall back to con-leche only for a recognised non-verdict. An independent verdict is required. A rejection blocks verification. NanoDa runs afterward, with warnings for known resource limits or a recognised decline. Ambiguous results and unexpected failures stop the check.

These development limits and diagnostics differ from [Palomar's protected replay](https://github.com/PalomarRegistry/PalomarSubmission/blob/371b10270cd842146ac1d535cfa756092da526ff/README.md#L287-L331). The full mechanical preflight and Challenge render must both succeed on the exact commit. Check the workflow revision separately in older repositories.

## Keeping the guidance current

The rules in `AGENTS.md` and `docs/PROTOCOL.md` improve after a repository is created. `./scripts/update-guidance.sh` refreshes them from the template's latest version tag. It changes guidance files only, never scripts or workflows, so a repository's scripts stay as they were when it was created, and it says which of the template's scripts are missing there or differ; commits them on their own, and stops for your approval when an update changes the invariants, how updates are run, the submission and release rules, or the statement auditor's instructions, or when it would overwrite guidance you edited or bring back guidance you deleted. `.template-version` records which version a repository has, and `CHANGELOG.md` says what changed.

## Documentation

- [`AGENTS.md`](AGENTS.md) — The rules every agent follows, in any harness.
- [`docs/PROTOCOL.md`](docs/PROTOCOL.md) — The six-stage runbook, from choosing a paper to the release.
- [`docs/COMPUTATIONAL-PROOFS.md`](docs/COMPUTATIONAL-PROOFS.md) — For proofs that rest on a large computation.
- [`.claude/rules/lean.md`](.claude/rules/lean.md) and [`.claude/agents/`](.claude/agents/) — Lean rules and role briefs for helper agents.
- [`.agents/skills/arxiv-to-palomar/SKILL.md`](.agents/skills/arxiv-to-palomar/SKILL.md) — The workflow as an agent skill.
- [`CHANGELOG.md`](CHANGELOG.md) — What changed in each template version.
- [Palomar Submission Policy](https://github.com/PalomarRegistry/PalomarPolicy/blob/main/CONTRIBUTING.md) — Binding rules for Palomar Registry submissions.
