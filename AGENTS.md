# Agent Instructions (`palomar-agent-template`)

Rules for **any** coding agent harness (Claude Code, Codex, Antigravity, Grok Build, GitHub Copilot, or another). The step-by-step runbook is `docs/PROTOCOL.md`: read the stage you are in, on demand.

- **Files your harness may not load by itself.** Before editing any `.lean` file, read `.claude/rules/lean.md`. Before starting a helper, read its role brief in `.claude/agents/` (`statement-auditor.md`, `mathlib-scout.md`, `computational-skeptic.md`, `lean-prover.md`). This applies in every harness other than Claude Code, and in Claude Code when the session was started outside this repository.
- **Git hooks.** Run `./scripts/install-git-hooks.sh` once after cloning. They are the only guard that works in every harness.
- **Shell work.** Put anything longer than one command in a `bash` script file outside the repository and run that. At an interactive prompt some shells do not split a list held in a variable, which turns several paths into one.

## Template Updates

Before starting each stage, run `./scripts/update-guidance.sh`, then the model check (`docs/PROTOCOL.md`, Before Every Stage). The script refreshes these guidance files from the latest tagged version of the template this repository was created from. It changes guidance files only. Exit 3 means the owner must see the difference first; exit 1 means it could not run (no network, a sandbox, or `gh` not signed in), which is a failure to fix or report, never "up to date".

Before Stage 5, skip the update but not the model check. From the push of commit `A` until Palomar has registered it, the newest commit stays the one being submitted (`docs/PROTOCOL.md`, Before Every Stage).

## Owner Decisions

When a decision is the owner's, ask one question at a time, after the report and not inside it. Use your harness's question tool where it suits the question, with the recommended option first; otherwise end with the question on its own line and lettered choices, recommended first. Gate 1 is one question: the whole recommendation, accepted with a yes, with details such as the two titles proposed inside it. A new owner's identity (name, ORCID, the address on commits) is confirmed in a message of its own straight after, because a yes to a plan is not an answer about an ORCID (`docs/PROTOCOL.md`, Stage 1). This is about how to ask, not how often: never turn a status report into a question, and never ask what the protocol lets you decide.

## Authoritative Upstream Policy (Never Paraphrase)

Binding Palomar requirements live upstream. Defer to them and to the vendored scripts, never to memory:
- Submission policy: `https://github.com/PalomarRegistry/PalomarPolicy/blob/main/CONTRIBUTING.md`
- Agent intake spec: `https://submit.palomar-registry.org/llms.txt`
- Metadata schema (`formalization.yaml` v0.4): `https://github.com/mathlib-initiative/formalization.yaml`
- Vendored checks (keep unchanged): `scripts/check-lean-sources.py`, `scripts/validate-formalization.rb`, `scripts/verify-comparator.sh`.

## Hard Repository Invariants

1. **Modules, and no stray `.lean` files.** Every `.lean` file starts with `module`, with any doc comment after it. Never leave a scratch `.lean` file in the repository, even an ignored one: probe with `lake env lean --stdin`, and keep throwaway scripts outside the repository (`/tmp` or your harness's scratch folder). Scripts that generate data a proof relies on belong in `tools/`.
2. **Challenge/Solution parity.** Every custom definition restated in `Challenge.lean` lives in `<Name>/Defs.lean`, in the same order. Proofs go in `Basic.lean` and `Lemmas/*.lean`. Check with `./scripts/check-statements.sh`.
3. **Audit pin.** After the Statement Audit passes, pin `Challenge.lean` and `comparator.json` with `python3 scripts/check-audit-pin.py --record --auditor "..." --drafter "..."`. Never edit either without a new audit and a new pin.
4. **Non-vacuity.** `<Name>/Basic.lean` proves the main theorem's hypotheses can hold together.
5. **Toolchain parity.** `lean-toolchain` matches Mathlib's (`./scripts/check-toolchain-sync.sh`).
6. **No unlinked run results.** Never write that a run passed external kernels unless it links the GitHub Actions run, and never in `formalization.yaml`, `.zenodo.json` or `CITATION.cff` (`python3 scripts/lint-claims.py`).
7. **The `DONE` gate.** A lemma is `DONE` only when the Orchestrator runs `./scripts/check-lemma.sh <Module> <Decl...>` and it passes. Always give the declaration names: they are what the axiom check runs on. A clean `lake env lean` or `lake build` is not `DONE`.
8. **No unproved results as hypotheses.** Never state a result the paper proves, in particular one established by computation, as a hypothesis of the main theorem, and never build it into a class, structure or definition in `<Name>/Defs.lean`. A standard published theorem the paper cites, and Mathlib lacks, may be an explicit hypothesis only if the owner agreed at Gate 1 and `status.scope` and `fidelity.divergences` say the theorem is conditional. If part of the paper is out of reach, narrow the claim and say so there.
9. **Computational proofs.** State `Challenge.lean` with Mathlib's own notions, prove every reduction and checker sound, derive the data in Lean, and commit the generators to `tools/` (`docs/COMPUTATIONAL-PROOFS.md`).

## Working With Helpers

- **Tier 1 (1–3 lemmas):** one Orchestrator, plus the independent Statement Auditor. **Tier 2 (4 or more):** add a Mathlib Scout, a Computational Skeptic and 2–3 parallel Lean Provers. Each extra agent multiplies usage, so fan out only at Tier 2, and only where the lemmas are independent enough to gain from it: one lane is always allowed.
- **Gate 1 before any Lean:** the prior-work check, then what the proof rests on, then one recommendation with a fallback (`docs/PROTOCOL.md`, Stage 1).
- **Independent Statement Audit:** nothing else checks a statement. Run it from your own harness: a fresh-context, read-only helper on a different model from the drafter's, given only the files and the paper's source. Never let it fall back silently to the drafter's model or a weaker one (`docs/PROTOCOL.md`, Stage 2).
- **Freeze before fan-out:** freeze `<Name>/Defs.lean` and the `sorry`d skeleton, confirm `lake build` and `./scripts/check-statements.sh`, commit it, then start provers. After each one, `scripts/check-frozen.py` confirms it changed no statement it was given.
- **Skeptic before prover:** test non-trivial intermediate claims, including the paper's own, with exact arithmetic before formalizing them. A quick check you can run yourself; start a helper when the work is large.
- **One checkout, one file per prover.** No git worktrees. A prover edits only its own `<Name>/Lemmas/<lemma>.lean`. Only the Orchestrator writes `.swarm/BOARD.md`, recording each lemma's state and model tier, and checks `git status` after every helper. Give helpers a time or token budget, not a number of rounds.
- **Models.** Stay on the owner's model unless a trigger in `docs/PROTOCOL.md` (Model Check) fires. Choose each helper's model by its role brief's tier, and retry a `DEAD END` once on a stronger helper before changing its approach.
- Your harness may have its own feature called a swarm. This protocol does not use it; start helpers with your ordinary subagent tool.

## Submission & Release Guardrails

- **Ask before anything public.** Get the owner's yes before every `git push`, release, or submission command. Some harnesses have no guard that would stop you.
- **Preflight first.** Pass `CI` (`ci.yml`) and the manual `palomar-preflight.yml` (both `submission.yml` and `render-challenge.yml`) on the exact target commit before submitting.
- **Browser sign-in is primary.** The owner submits commit `A` at `https://submit.palomar-registry.org/`, from the submission card you hand them first (`docs/PROTOCOL.md`, Stage 5). Never automate the sign-in. Once the owner says they have submitted, start the read-only watch yourself, `python3 -u scripts/palomar-monitor.py --wait < /dev/null`; never ask for the status link, and never open `.palomar/token`. Registration is not the last step: once the entry is registered, confirm it with `--registered`, tell the owner that Stage 6 is next, and ask whether to start. `scripts/palomar-submit.sh` is a fallback only on the owner's explicit request.
- **No agent registration or withdrawal.** Never call a Palomar route that registers or withdraws, and use `.palomar/token` only for `GET /api/submission` and `GET /api/review`. Registration is permanent and is done by a person.
- **Exact SHA release.** Tag commit `A` itself (`./scripts/release.sh <owner/repo> v1.0.0 <commit-A> --palomar-id <ID>`), only after confirming the Zenodo webhook is active. The script stops if the public entry names another commit; `--entry-not-public` stands for the owner's word that `A` is the commit they registered, while the entry is not public yet, and never for more. The script's `--confirm` stands for the owner's yes to that release, asked for by name: never pass it on a wider yes, or on none.
- **After the release, look before you list.** `python3 scripts/after-release.py` says which of the three follow-ups are left: the Palomar entry in the Zenodo record, the links in this repository's files, the ORCID entry. After a later release usually none is. Tell the owner only what is left (`docs/PROTOCOL.md`, Stage 6, step 3).
- **Forms in the owner's browser.** The edit of the Zenodo record and the ORCID entry are the owner's. Where your harness can operate a browser the owner can watch and use themself, offer to fill them: the owner signs in, you stop before the button that saves, and you press it only on their yes to that question (`docs/PROTOCOL.md`, Stage 6). Never type a password or a code, pass a CAPTCHA or approve a request for access, and never try another route if the form fails. This is never for Palomar, the author note or a debrief.
- **Author email is a draft.** Never send it, and never open the owner's mailbox to check that it was sent: their word is the record.
- **Stage 6 has an end, and the run has a close.** Inside Stage 6, end every report with the next step and whose it is. When the run ends, finished or stopped early, say so, list what now exists, and offer a debrief (`docs/PROTOCOL.md`, When the Run Ends). Never send a debrief anywhere yourself: the owner passes it on.
