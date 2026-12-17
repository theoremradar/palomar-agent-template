# Proofs That Rest on a Large Computation

Read this when the paper's proof uses a computer search, a SAT or ILP solver, or a case analysis too large to write out, and Lean's kernel has to check it. Other formalizations can skip it.

The rules that always apply are in `AGENTS.md` (invariants 8 and 9). This file is the how.

## 1. Shape of the proof

- **Check a certificate; do not repeat the search.** Run the search outside Lean and record its evidence: a refutation trace, a witness, a list of cases with the reason each is closed. In Lean, write a small function that checks that evidence, and prove the function sound. The kernel then runs the checker, which is far cheaper than the search.
- **Keep the statement in Mathlib's own notions.** `Challenge.lean` talks about its objects as Mathlib defines them: graphs, finite sets, matrices, subspaces, ranks, whatever the paper is about. Encodings chosen for speed (bitmasks, lists, arrays) appear only in proofs, and each one has a proved lemma saying what it means in Mathlib's terms.
- **Prove every reduction sound.** Whatever a pruning or symmetry step discards must provably be unable to satisfy the claim. Reproducing the paper's counts is a sanity check, not a proof.
- **Derive the data in Lean.** Every case, clause set, subspace or representative that a checked statement is about is computed or defined in Lean, or proved equal to its definition. Only certificates may be supplied from outside, because the kernel checks them.

## 2. Where things go

A layout that has worked, as an example:
- `<Name>/Lemmas/Checkers.lean`: the functions the kernel runs.
- `<Name>/Lemmas/Cert/*.lean`: generated certificates and the theorems that run the checkers on them.
- A separate lemma file for what each checker means, and one for each soundness proof.

Whatever the names:
- Never `<Name>/Defs.lean`, which holds only what `Challenge.lean` restates.
- `tools/`: the generators (section 6).

## 3. Writing a checker that cannot be fooled

A checker that returns `true` on bad input makes the whole proof worthless, and its soundness proof is where that shows up. Write the soundness lemma for each checker before relying on it. The mistakes that come up:

- **A default that helps.** Looking up an index that is out of range must make the check fail. A lookup that quietly returns a default can return one that happens to count as success, such as an empty clause that reads as a contradiction.
- **Unbounded inputs.** A number used as a bitmask can carry bits above the width you meant. Bound the inputs in the checker, or state the bound as a hypothesis of the lemma that uses it.
- **Fuel.** If a checker takes a step budget, running out must mean failure.
- **One tamper test for each certificate checker**, as a theorem: the checker rejects a certificate with one entry changed. A theorem holds on every build, which a note that a test once succeeded does not.

## 4. Speed in the kernel

How the checker is written can change the time by orders of magnitude. Measure on a small case before generating everything.

- Arithmetic and comparison on natural numbers (`Nat.add`, `Nat.mul`, `Nat.ble`, `Nat.beq` and the like) are evaluated directly by the kernel. Do not assume the same of every operation, bitwise ones included, or that the external kernel matches Lean's: measure the ones you rely on.
- A natural number used as a bitmask is often much faster than a list of small structures, because there is less to unfold. That is a property of the encoding, not a promise about any one operation.
- `a != b` and `a ≠ b` both reach the answer through a typeclass (`BEq`, or `Decidable`), which gives the kernel more to unfold than calling `Nat.beq` directly. In an inner loop the difference can be several-fold.
- Use `decide +kernel` for large checks. Never `native_decide` or `bv_decide`: both rest on an axiom the template forbids.
- If a first version takes minutes where seconds were expected, change the encoding before changing anything else.

## 5. Memory and independent replay

- **Lean:** memory grows with the number of checks inside one theorem. Split a large check across several theorems, and chain heavy modules so Lake builds them one at a time.
- **Independent replay:** measure the combined export. Use con-ron with two workers. Pass `--verified --jobs=2`. If it cannot decide, allow time for con-leche from the same release on the same bytes. Rejection is final. Two inconclusive attempts leave the proof unverified.
- **NanoDa:** memory can grow across theorems. A recognised capacity failure is advisory. A rejection blocks verification. Reduce total work with a proved symmetry reduction, a smaller certificate or a lemma shared by many cases.
- Measure elapsed time and peak memory for each attempt and say what fraction of the proof was tested. A short development timeout can trigger a fallback that does not occur on a hosted runner. Confirm feasibility against the pinned preflight and the repository's CI budget (`docs/PROTOCOL.md`, Stage 2).

## 6. Generators

- Commit them to `tools/`, with the exact command that regenerates every generated file.
- Make them deterministic, and give them a mode that compares their output with the committed files and fails on any difference. Run it in Stage 4.
- Pin their inputs: constants in the generator itself, or files committed beside it.
- Generate from your own code, written independently of the paper's programs where you can; agreement between two independent computations is evidence, and a copy is not.

## 7. Imports and instances

- Lean can read identical text differently under different imports. With all of Mathlib imported it may choose another instance for a small field such as `ZMod 2`, or another module structure for a dimension. Check statement parity with the proof's real imports before the statement is pinned (`docs/PROTOCOL.md`, Stage 2).
- If parity breaks after the pin, change `Solution.lean`, never `Challenge.lean`. First try keeping `Solution.lean`'s imports as narrow as the Challenge's, importing only proof modules that bring in no competing instance. If that is not possible, spell out in `Solution.lean` the exact term the Challenge elaborates to.
- Proof files that mix a narrow statement with full Mathlib may each need the same instance fix. It changes how every statement below it is read, so it belongs in the frozen skeleton, in one shared file, put there by the Orchestrator. A prover that finds it needs one reports it; `scripts/check-frozen.py` stops a prover that adds one alone.

## 8. Reading results

- A build that is out of date can make an axiom report show `sorryAx` for a theorem that is finished. Rebuild the module, then read the report again.
- The reverse also holds: a module that is already built may not print an old warning. The axiom report on named declarations is the check that counts (`scripts/check-lemma.sh`).
