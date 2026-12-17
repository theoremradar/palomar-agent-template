---
paths:
  - "**/*.lean"
---

# Lean 4 & Palomar Module Rules

- Every `.lean` file in the repository MUST begin with `module`. Module doc comments (`/-! ... -/`) go **after** `module`.
- Keep every `.lean` file well below 10,000 physical lines; keep `Challenge.lean` under 300 lines / 32 KiB (hard limit: 1,000 lines / 100 KiB).
- Use `public import` and `public section` for exported interfaces, and `@[expose]` on public definitions whose bodies clients or Comparator must unfold.
- Put ALL custom definitions restated in `Challenge.lean` into `<Name>/Defs.lean` in the **exact same declaration order** as `Challenge.lean`. Put proofs in `Basic.lean` and `Lemmas/*.lean`; functions the kernel runs and generated data also go under `Lemmas/`, never in `Defs.lean`.
- In a proof inside a restated definition (a proof field of a structure, for example), never take a hypothesis apart with pattern-matching syntax: `let ⟨a, ha⟩ := h`, `have ⟨a, ha⟩ := h`, `fun ⟨a, ha⟩ => …`, `intro ⟨a, ha⟩` or `match`. Inside `by`, Lean compiles it into a matcher that is private to the module, so the definition's `_proof_N` helper can never be the same in `Challenge.lean` and `<Name>/Defs.lean`, and Comparator rejects it. Use `obtain`, `rcases`, `cases` or `Exists.elim`. `./scripts/check-statements.sh` names the helper if one slips through; a copy of that script from before template 0.20.1 passes it, and Comparator then fails with "Const does not match between challenge and target".
- Never use `sorry` (except the deliberate placeholders in `Challenge.lean`, and the Stage 3 skeleton until its proofs are done), `axiom`, `native_decide` or `bv_decide` (both rely on `Lean.ofReduceBool`). Ordinary `decide` is fine.
- State conditional hypotheses explicitly per theorem (or bundled typeclass), never via `axiom` or section `variable`s.
- Never state a result the paper proves, such as the outcome of a computer search, as a hypothesis. Narrow the claim instead and record it in `fidelity.divergences`. The same goes for building it into a class, structure or definition in `<Name>/Defs.lean`. A standard published result the paper cites, and Mathlib lacks, may be a hypothesis only with the owner's agreement at Gate 1 and a theorem advertised as conditional.
- In computational proofs, keep `Challenge.lean` in Mathlib's terms and confine encodings (bitmasks, lists) to proofs, each linked to its Mathlib meaning by a proved lemma. Split large `decide +kernel` checks across several theorems so Lean's memory stays bounded and measure independent replay memory on the combined export. See `docs/COMPUTATIONAL-PROOFS.md`.
- Never create scratch `.lean` files inside the repository (even if gitignored, `scripts/check-lean-sources.py` walks the working tree). Use `lake env lean --stdin` for quick `#check` / `exact?` probes.
- Verify completion via `./scripts/check-lemma.sh <Module> <Decl...>`, always with the declaration names — never rely on `lake env lean` exit code alone.
