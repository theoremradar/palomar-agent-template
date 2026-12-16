# Changelog

## 0.24.0 — 2026-12-16

- Pin mechanical and render preflight to PalomarSubmission `371b10270cd842146ac1d535cfa756092da526ff`. Lean and Mathlib stay at 4.37.0.
- Require independent replay in local checks and sandboxed CI. Use con-leche if con-ron cannot decide. Distinguish NanoDa capacity warnings from rejections. Replace the two checker jobs with `build-and-verify`. Run `scripts/run-comparator.sh [--skip-cache]` without a kernel selector.
- When migrating `ci.yml`, check branch protection and rulesets. If they require the old NanoDa or advisory con-ron job, replace those requirements with `Build Lean, check statements and require independent verification` once the new check has run.
- Update feasibility and submission guidance, claim linting and upstream drift reporting. Existing projects receive guidance only. Check the actual pipeline revision and review any workflow or script migration separately. Earlier preflights establish results only for the verifier they used.

## 0.23.0 — 2026-12-16

- New projects use Lean and Mathlib v4.37.0. Running `scripts/update-guidance.sh` in an existing project leaves its toolchain and dependency pins unchanged.
- The statement comparison tests now cover Lean 4.37’s rule for definition holes. A definition listed in `definition_names` must have a `sorry` body in `Challenge.lean`. The tests also check that an ordinary definition with different bodies still fails comparison.

## 0.22.0 — 2026-12-15

New:
- **One line on `.swarm/BOARD.md` for each run of the Statement Auditor** (`docs/PROTOCOL.md`, Stage 2, step 4): the date, what it read, the model, the verdict, and why it ran. It covers every run, a failed one included. A run can take several audits: a first one, one after a fix, one after a corrected doc comment. `review.notes` already recorded the verdicts; the board line makes it possible to count the runs and see why each ran.

Changed:
- `check-audit-pin.py` reports as an invalid pin one that is not a JSON object, cannot be decoded, or whose two digests are not strings. Some such pins stopped it with a traceback, and digests that were not strings were reported as a changed file.
- At Stage 3 the Orchestrator adds the `OPEN` lemmas to `.swarm/BOARD.md` below what is already there, rather than initializing the board.

Unchanged:
- Any change to `Challenge.lean`, a doc comment included, still takes the whole Statement Audit and a new pin. A shortcut for a change to comments only was built for this release and withdrawn after two rounds of independent review. It rebuilt the pinned file and the current one in a scratch copy and compared what Lean elaborated from each. In a test project, adding one comment changed the theorem Lean built in the project from `True` to `False`, and the check passed: its two scratch builds agreed with each other, but neither reproduced the original project build. Code inside a theorem can observe where and how it is elaborated through `run_tac`, and `include_str` can read files during elaboration. The reviews found other wrong passes as well. One possible future design would keep a record of what Lean elaborated at the time of the audit.

## 0.21.0 — 2026-12-15

The release is the one step of the protocol that cannot be undone: it makes a permanent Zenodo record and DOI of the commit it is given. Until now, that this commit is the one Palomar registered rested on Stage 6's instruction to compare it with the public entry first. `scripts/release.sh` checked the metadata at the commit, its CI and the Zenodo webhook, and nothing tied the commit to the registry. A later commit on `main`, or the commit of an earlier version of the entry, passes all three. This has not gone wrong in a project made from the template; the check moves from the instructions into the script.

New:
- **`release.sh` asks Palomar first** (`--palomar-id <ID>`, required, and `--entry-version N` for a later version of an entry, by default 1). Before anything else it reads the public entry, read-only, and stops, having created nothing, if the entry names another repository or commit (exit 1). Nothing gets past that. Forgetting `--entry-version` on a later version is caught the same way, since version 1 names the earlier commit.
- **An entry that is not public yet stops it too** (exit 3). Palomar publishes an entry from 20 minutes to several hours after it is registered, and Stage 6 lets the release go ahead before then on the owner's word that commit `A` is the commit they registered. The script now asks for that word explicitly: it prints the commit with its subject line, and `--entry-not-public` goes on without the check and says so. A version number above the entry's latest, or a wrong ID, also reads as not public: the owner's word is then the only check, as it was before. To help the owner tell them apart, the script names the versions of the entry that are public.
- **`palomar-monitor.py --registered` takes `--expect-repo` and `--expect-commit`**, and with them exits 0 on a match and 4 on a mismatch, printing no checklist. The checklist it prints otherwise gives the whole release command, the ID included.
- **The ID goes on to `after-release.py`.** After a first release the files cannot name the entry yet, so the Zenodo record's line was `NOT CHECKED`. It is now checked for the entry like the others.

Changed:
- The release command in `AGENTS.md` (Exact SHA release), `docs/PROTOCOL.md` (Stage 6, The entry's address and step 2) and `README.md`.
- `release.sh` checks the form of the repository (`OWNER/NAME`), and a malformed repository, tag or commit is a wrong command line: exit 2, where a malformed tag or commit exited 1 before.
- `release.sh` needs network access to `data.palomar-registry.org`. If Palomar cannot be asked, it stops, having created nothing, and is run again later.

Unchanged:
- CI. The new cases are in `test/after_release_test.py` and `test/palomar_save_link_test.py`, which `ci.yml` already runs.
- A repository made from an earlier version. `./scripts/update-guidance.sh` brings the guidance and not the scripts. Stage 6 says what to do with a `release.sh` from before 0.21.0, which takes none of `--palomar-id`, `--entry-version` and `--entry-not-public`: leave all three out, and the check by hand is the only one. To have the check, copy `scripts/release.sh` and `scripts/palomar-monitor.py` from the template together: the release script stops with a message if the monitor is the older one.

This changes Stage 6 and the Submission & Release Guardrails in `AGENTS.md`, so `./scripts/update-guidance.sh` stops for the owner (exit 3) before applying it.

## 0.20.1 — 2026-12-14

From one project made from the template. It passed `./scripts/check-statements.sh` and then failed Comparator with "Const does not match between challenge and target" on a `_proof_8` helper of a restated definition. A proof field of that definition took a hypothesis apart with `let ⟨a, ha⟩ := h` inside `by`. Lean compiles that into a matcher private to the module, so the helper has the same type and another proof term in `Challenge.lean` and in `<Name>/Defs.lean`. The check printed theorems by type only, so it could not see the difference.

A first repair printed those proofs as well and compared the text. A review of it found three ways in which the printed term is not the term. A constant that only such a proof uses was never compared. Two different proofs print alike once both pass the printer's limit. And two equal proofs print differently when a bound variable has another name. So the check no longer decides anything on printed text.

Fixed:
- **`check-statements.sh` gives Comparator's own answer about the statements.** It exports both modules with the toolchain's `leanexport`, from the theorems, permitted axioms and definitions named in `comparator.json`, reads those names as `lake comparator` reads them, and calls `Lake.Check.compareAt` on the two exports: the exporter and the function `lake comparator` uses. Once both exports and the names are there, that call alone decides whether the two match. Where the check cannot get that far, it stops with an error, which is no verdict on the statements. So it follows the proof inside a restated definition to whatever that proof uses, compares the exported terms and not their printed forms, and does not count the names of bound variables. It leaves out the rest of `lake comparator`: the sandbox, the check of the Solution's axioms, the kernels, and the kernel's built-in constants. A PASS says that the statements match, not that the proof is accepted.
- **When the two differ it says where**, after the verdict, and none of this changes it. Comparator's message comes first. Then the constants Comparator reaches from those names that differ in the two exports, each with the part that differs: type, value, proof term, or something else such as reducibility. Then any name private to the Challenge module that one of them refers to, with what to write instead: `obtain`, `rcases`, `cases` or `Exists.elim` for a `match_N`, and `@[expose]` for anything else. Last a diff of their printed forms, marked as a guide, which says so when the two print alike. The list is made from the exports alone. The printed forms are the one part for which Lean reads a file of the script's with the project's modules imported, so a notation of the project's can stop it: the script then says that they could not be made, and the verdict stands.
- **A name `comparator.json` gives that a module does not declare** is reported as that, with the name and the module.
- **A rule for the case that started this** (`.claude/rules/lean.md`): no pattern-matching syntax in a proof inside a restated definition.

Changed:
- **The check takes longer.** The exports hold every library constant the statements reach. On a project that uses Mathlib it runs for minutes where it ran for seconds, and needs some hundreds of megabytes of temporary space, which it frees.
- **It needs the parts of the toolchain that `lake comparator` is made of:** `leanexport`, `Lake.Check.Compare` and `LeanExport.Parse`. Where one is missing it stops with an error. It never passes without the comparison.

Unchanged:
- What Comparator accepts, and the need to run it: this is its statement comparison only, made runnable where its sandbox is not.
- The comparison of the theorems named in `theorem_names` and of the definitions named in `definition_names`: by type, as Comparator has it.
- CI. `ci.yml` runs the script where it did, and no workflow is changed. `test/check_statements_test.sh` runs Lean on a small project without Mathlib, so it is not among the script tests `ci.yml` runs.
- A repository made from an earlier version. `./scripts/update-guidance.sh` brings the rule and not the script, and lists `scripts/check-statements.sh` as differing: copy it from the template by hand to have the check. The rule says what an earlier copy does.

This changes no protected section. `./scripts/update-guidance.sh` still stops for the owner, with exit 3, where a guidance file it would replace has local edits.

## 0.20.0 — 2026-12-13

From one formalization of fifteen theorems. Its statements passed three rounds of audit. Afterwards a reader found that the README said "non-vacuity is proved" where the sanity theorem instantiates the hypotheses at two lattices and a cited theorem stays a hypothesis, and gave a bound in the paper's words where the Lean statement uses a narrower condition. No audit round had been asked to read those sentences against the declarations, and the README did not exist when the audit ran. The statements themselves were right. This release makes the descriptions something that is checked, says each of them once, and gives the auditor what the source does not show.

Later audits of the same repository by a model of another family passed the statements and failed on the results table, each for a different set of claims from the paper's prose: two fresh readers of one paper did not make the same list. One also found that a lemma's Lean statement carries a hypothesis the printed lemma omits and needs, under a row marked `proved`. So the audit now gives two verdicts, and the table has a rule that ends.

New:
- **The auditor checks what the files say about the statements** (`.claude/agents/statement-auditor.md`, item 8). `project.description`, each source's note, `status.scope`, `fidelity.divergences`, the rows' notes, the doc comments, and the README and Zenodo description where it is given them: each sentence that says what is stated, proved or checked is read against the declaration it names. A sentence that claims more fails. Three cases are named: the sanity theorem, which shows the hypotheses hold at the objects it instantiates and no more; a conditional theorem described without its hypothesis; and the paper's words used for a statement with a narrower condition. The output has a section for them.
- **The record is audited last, once the README exists** (`docs/PROTOCOL.md`, Stage 4). Stage 4 now reconciles the results table first, then writes the README, then starts the `statement-auditor` role once more, read-only and in a fresh context, on the record in full: items 6 to 8, with the paper's source and the project's Lean modules. The record's verdict at Stage 2 was on a plan. At this audit a row with a status other than `not formalized` fails if its declaration does not exist or does not state what its status and note say is covered, a declaration a row names outside `Challenge.lean` is read against the paper under items 1 to 3, and a hypothesis that assumes a cited result must still be advertised as conditional. A fix to a doc comment in `Challenge.lean` takes a new audit and pin; the other fixes need none. Its verdict is on the files it read: after a change to a Lean file, the metadata or the README it runs again, as CI and the preflight do. `review.notes` records it as an audit of the record, not a second audit of the statements. It reads the modules of generated data for their declarations and the sanity theorem as it now stands, and a result first presented by the formalization is judged against its stated claim.
- **What counts as a result being stated** (item 7), from the first use of that audit. A named declaration states a result, private ones and those in generated data included; a step inside a proof does not. An explicit object the paper gives, where the Lean says only that one exists, gets a `partial` row of its own. A condition the paper's own formula needs to have a meaning does not make a row `adapted`. Item 8 now reads the comments of every Lean module it is given, each with its own paragraph and not with the README, and tells a comment that labels a statement from one that asserts it. A sentence that stands apart from a declaration, such as a module's summary, has no statement under it and gives the condition itself. A declaration about another object does not state the paper's claim unless one relates the two. A list of omissions that has fallen behind the table is a suggestion unless it says that it is complete. At an audit of the record the auditor differs from the model that wrote the record, and says so where it drafted a declaration it reads. A construction the introduction asserts has a row even where its data is in a proof; a number that only evaluates a formula at one case does not need one, and a section that asserts nothing else needs no row for it; a row's note is read with its source, and gives a condition or a range as the statement has it, but the note of a compared theorem has to be true read alone, since `--notes` prints it without its source; and a fault in a declaration outside the pinned files fails its row, not the statements.
- **The auditor lists the paper's results before it opens the table** (item 7). A table read first is hard to see past.
- **The sanity theorem says what it instantiates** (Stage 2, step 3). Where a hypothesis is itself a universal statement, the sanity theorem either proves all of it for the objects it instantiates or checks only some instances of it, as for a cited theorem taken as a hypothesis. In the second case the files say that it is checked at particular objects and not proved here.
- **`./scripts/print-statements.sh` prints the Challenge as Lean reads it.** For each definition and theorem, in the order of the file: the elaborated type with the type on every coercion and numeral, a definition's body, and a line starting with `!` for each operation from a fixed list whose value on some input is a convention (natural subtraction and division, division by a term that can be 0, `Real.sqrt`, `Real.log`, `sInf` and `sSup` of reals, `Nat.card`, an index, `Int.toNat`, and others). A definition from a library is not opened, so a convention inside one is marked only where that definition is on the list. The source does not show which type a `/` is in; this does. It never fails a statement. Stage 2 writes its output to `.swarm/statements-elaborated.txt` and gives it to the auditor, who answers each line (item 3, and a new section of the output). A mark says what the libraries' operation does only where the instance is the one Lean finds in the libraries: a division, subtraction, inverse or infimum with a local instance, a variable's, or one the Challenge declares is marked as that, with nothing claimed about what it computes. A numeral divisor is taken as nonzero on the same condition, and only in a type where it is. Its last lines name each compared theorem the Challenge does not declare or declares as something else, and each theorem it states that `comparator.json` does not name. It says what a name means only where Lean's libraries or Mathlib declare it: an operation of that name from another module is marked, with nothing said of its value.
- **`python3 scripts/render-results.py` writes the README's table of results from `formalization.yaml`.** `--write` replaces what is between `<!-- results-table:begin -->` and `<!-- results-table:end -->` and nothing else; it never chooses a place, and leaves a README without the markers alone. `--check` exits 1 when the README's table is not the one in the metadata. Stage 4 says to use it in place of a table written by hand.
- **`render-results.py --notes` prints the table's parts of the Palomar notes:** `Compared theorems (n):`, one line for each row that names a compared theorem, with every compared theorem the row names and any status other than `proved` said first, and a warning for a theorem named in rows of different statuses; `Not included:`; and `Divergences:`. Plain characters, in the layout of Stage 5. It reports a symbol it could not write out and a compared theorem that no row names. Stage 5 says to start from it, to shorten and never add, and to read each line against the statement it names. It also reports a row that names a declaration that is not compared, and a symbol whose plain form the text already uses for something else.
- **Two verdicts** (`.claude/agents/statement-auditor.md`, "Two Verdicts"; Stage 2, step 4). One on the statements: items 1 to 5, judged first and on the declarations as they stand. One on the record: items 6 to 8, a status, a row, a divergence, a description, the metadata. The pin records the first and no longer waits for the second. A record that fails is put right and read again for items 6 to 8 only, with the paper's source, and nothing is submitted until it passes. A gap in the table no longer sends sound statements through another audit. A finding under items 1 to 5 stays with the statements even where a change of words would answer it: an undisclosed narrowing, or a hypothesis that assumes a cited result and is not advertised as conditional, still blocks the pin.
- **The results table is whole section by section** (item 7; Stage 2, step 3). A row of its own for each theorem, proposition and corollary, numbered or not, and for each claim the abstract, the introduction or a table of results gives as a result. The other claims of the prose go in one row for each section that asserts any, with a test of three conditions for what counts: a mathematical fact, asserted on the paper's own authority, outside every proof. The audit fails for a result without a row, for a section without its row, and for a claim left out of a section's row whose status is not the row's. A claim left out whose status is the row's is named to be added and is not a failure. A table written under the earlier wording stays valid.
- **The comparator's file is part of the statement** (item 4). The audit fails where `Challenge.lean` states a theorem that the files give as a result and `comparator.json` does not name it, or names one that is not there; where `challenge_module` or `solution_module` is not `Challenge` or `Solution`, since the pin is of `Challenge.lean`; and where a definition hole leaves open the body that gives a compared theorem its meaning, disclosed or not. Stage 4 checks the names again before submission.

Unchanged:
- What passes and fails a statement, with one addition: item 4 now reads `comparator.json` as part of the statement (above). Items 1 to 3, 5 and 6 of the rubric say what they said; item 3 gains an input. Item 7 gains an order of work and the rule by section: it fails for less than it did where a section has its row, and for the same as before elsewhere.
- The pin, and the rule that any change to `Challenge.lean` needs a new audit, a doc comment included. A comparison of the text cannot show that a change to a comment left the declarations alone: Lean can read a doc string while it elaborates, and an added line moves the positions a term can carry. A cheaper way for such a change would have to compare what Lean elaborates, and is not in this release.
- CI. Neither new script runs there, and `--check` is not a gate. `test/render_results_test.sh` needs Ruby and no Lean; `test/print_statements_test.sh` runs Lean on a small project without Mathlib. Neither is in `ci.yml` yet.
- A repository made from an earlier version. The guidance names each new script with "where the repository has it", since `./scripts/update-guidance.sh` copies guidance and not scripts; it lists the two as missing.

This changes the statement auditor's instructions and Stage 5, so `./scripts/update-guidance.sh` stops for the owner (exit 3) before applying it.

## 0.19.0 — 2026-12-05

From the second release of a registered formalization. The release script ended, as it always had, with three steps for the owner: edit the Zenodo record, add the work to ORCID, link both in the README. None of the first two was left. The record already named the Palomar entry, because `.zenodo.json` had carried it since the first release, and the ORCID entry names the all-versions DOI, which does not change. The third was one commit, needed only because the README named each version. The list was printed without looking, and the owner took it for work.

New:
- **`python3 scripts/after-release.py` says what is left, by looking.** One line each for the Zenodo record, this repository's files and the ORCID record, marked `NOTHING TO DO`, `TO DO` or `NOT CHECKED`, with the reason. It reads Zenodo's public record, the three files, and the public ORCID record of each author whose ORCID iD is in `.zenodo.json` or `CITATION.cff`. It signs in nowhere, sends no token, and changes neither record. Something it could not read is `NOT CHECKED`, never "nothing to do". Exit 0 means nothing is left; exit 3 means something is, or something was not checked.
- **`scripts/release.sh` ends with those lines** in place of the fixed list. If the check cannot run, it prints the full list as before, with "unless it is already there" on each step.
- **`after-release.py --write` writes the part of commit `B` that is mechanical:** the all-versions DOI as the top-level `doi:` line of `CITATION.cff`, and the Palomar entry under `related_identifiers` in `.zenodo.json`, each only where it is missing. It prints the two links the README needs and leaves the README to the agent. It commits nothing and pushes nothing.
- **The README names no version** (`docs/PROTOCOL.md`, Stage 6, step 3): the Palomar entry without a version number, and the all-versions DOI without the DOI of one version beside it. Such a README is right for every release, so a later release needs no commit. The earlier text allowed the version's DOI beside the other.
- **A later release usually ends at the DOI.** Stage 6, step 3 now says so: where the lines leave nothing, the agent says that in one line and goes on to the note to the authors. It makes no commit for a release that leaves nothing to write.
- **What counts as done is strict.** The README has to link the all-versions DOI itself, and the entry, each as a whole address with its scheme: a longer DOI that begins with it, the DOI as plain text, or `doi.org/…` with no `https://` does not count. The ORCID work has to have the all-versions DOI as its own identifier, not as something it is part of. An ORCID iD that only one of `.zenodo.json` and `CITATION.cff` has is reported, and its author is not taken for one with no iD. A commit on a branch with no upstream is `NOT CHECKED`, since nothing says whether it is pushed.
- **A `Note:` line for what is worth a look and is not left:** a README that names a version of the entry beside its link.
- **The record is found by the all-versions DOI where the files have one,** and by the archive title only before that. A record whose title the owner changed by hand is still found, and the difference is reported, since `.zenodo.json` and `CITATION.cff` are then due to follow the record.
- **`./scripts/update-guidance.sh` says which scripts are missing or differ.** It still copies guidance only. After the list of guidance files it now names each script the template has and this repository lacks, and each that differs from the template's, so that an agent learns that a named command is missing before a stage relies on it. Nothing is said when the scripts are the same.
- `python3 scripts/palomar-monitor.py --registered` prints the README links without a version number, and points to `after-release.py` for what follows the release.
- **A later version brings `author_endorsement` up to date before commit `A`** (`docs/PROTOCOL.md`, Stage 4). After a note to the paper's authors the field lags by design, and the rule was to update it "on the next real release", which no stage carried out: the only check was in the release script, after the commit was registered and could no longer change. Stage 4 now runs `python3 scripts/author-contact.py status`, which has been in the template since the note was, compares what it prints with the field whatever the field says now, asks the owner once about a reply that may have come since, and asks about the note itself where the working copy has no record of one. It does not use `status --check-yaml`, which warns only while the field still says `not-contacted` and is silent both when nothing lags and when there is no record.

Unchanged:
- Whose each step is. The edit of the Zenodo record and the ORCID entry are the owner's, made by hand or filled in the owner's browser on their yes; no script signs in, and none uses a token for either. The push of commit `B` waits for the owner's yes.
- The edit of the Zenodo record after a first release. Commit `A` cannot name its own entry, so the first record cannot carry it.
- The release itself: the checks before it, the question, `--confirm`.
- A repository whose README names its versions keeps it. The check does not ask for the lines to be removed; it asks only that the entry and the all-versions DOI are linked.

This changes Stage 6 and the release guardrails in `AGENTS.md`, so `./scripts/update-guidance.sh` stops for the owner (exit 3) before applying it. The update brings the guidance only. A repository made from an earlier version has no `after-release.py`, and its release script prints the three steps whether or not they are left: Stage 6 says to read the public record and the files there before telling the owner that anything is theirs to do.

## 0.18.0 — 2026-12-04

From one owner's evening with the step that saves the Palomar status link, and from the submission form as it now is.

The step was `umask 077 && mkdir -p .palomar && cat > .palomar/token`. It went wrong three ways in one run. The command prints nothing while it waits, so the owner took it for stuck. Its path is relative, and the owner's terminal was in the folder above the repository, so the file was made there and the monitor found no link without saying why. And before either, the link had been pasted into the conversation, because nothing visibly asked for it anywhere else.

New:
- **`python3 scripts/palomar-monitor.py --save-link` saves the link.** It asks for it in words, without showing it as it is pasted. It asks Palomar once whether the link is good, with the same read-only request the monitor makes. Then one line says how it went: `Saved correctly:` with the repository, the commit and the status that Palomar reports for the link; `NOT saved:` with the reason, in which case nothing is kept and a link saved earlier is as it was; or `Saved, but not checked:` when Palomar could not be reached. It finds the repository from the script's own place, so it works from any folder. It writes `.palomar/token` readable by the owner only, refuses where Git would not ignore that file, and never prints the link.
- **How the link is kept.** The file is made anew and is the owner's alone from its first byte, in a folder that is the owner's alone; an earlier file that others could read never holds it, and an earlier link stays whole until the new one is in place. Nothing is written through a symbolic link. In a Git repository the link is written only where Git says it ignores the file. What is kept is plain ASCII: a paste cut short by the terminal, or one with control characters in it, is refused before Palomar is asked.
- **A request that carries the link follows no redirect.** This holds for every request the monitor makes with it, not only for `--save-link`. The standard library would send the same `Authorization` header on to wherever a redirect points; the monitor now reports the redirect as an HTTP error.
- **An answer from Palomar that breaks off is reported in one line.** Every request the monitor makes now ends with `error:` and exit 1 when the connection drops in the middle of an answer or the answer is not HTTP, where it used to end in a traceback. The monitor does not try again by itself; run it again.
- **The submission card gives that one command with the repository's full path filled in,** and says what the owner will see (`docs/PROTOCOL.md`, Stage 5, Reminders). Every command handed to the owner uses full paths, on the card and in every other stage.
- **When the monitor finds no link it says why,** from names and sizes only: an empty `.palomar/token`, or one in the folder above the repository. It then gives the command that saves the link, with its full path. The protocol tells an agent with an earlier script how to find out the same with `ls -l`.
- **A new version of a registered entry: the form finds the entry itself.** As seen on 2026-12-04, it shows a panel headed "Registration target" that names the entry and says the submission will create a new version with the same identifier. The card's row is now for that panel: the ID it should name, and that the owner stops if it is missing or names another entry. The earlier text had the owner enter the ID by hand.

Unchanged:
- How the link is treated. It is in no command and no shell history, the agent never asks for it, repeats it or opens the file, and the script makes no request that registers or withdraws.
- The line for a link pasted into the conversation.
- The workflows of a repository made from the template.

This changes Stage 5, so `./scripts/update-guidance.sh` stops for the owner (exit 3) before applying it. The update brings the guidance only. A repository made from an earlier version has no `--save-link`: the card there gives one shell line in its place, which Stage 5 spells out. It asks in the same words, checks the form of what was pasted, and does not ask Palomar.

## 0.17.0 — 2026-12-04

From a question no repository could answer: for a paper with a registered formalization, which of its results are proved and which are left. The results table (`alignment.statements` in `formalization.yaml`) listed what was formalized. In the registry's entries as read on 2026-12-04, every row of every table had the status "proved", and what a formalization left out was said only in the prose of `status.scope`.

New:
- **The results table has one row for each result of the paper, formalized or not** (`docs/PROTOCOL.md`, Stage 2, step 3). It is written from the pinned source, before any proof. A row is due for each numbered theorem, proposition and corollary, each lemma the paper presents as a result, and each substantive claim made in prose. None is due for a lemma that is only a step of a proof, a definition, cited background, a conjecture, or a search's statistics.
- **A row's status starts with one of five words:** `proved`, `partial`, `adapted`, `conditional`, `not formalized`. The step says what each means and what its note must say. A result that is not formalized has `lean: "none"` and `module: "none"`, and the reason in its note. `conditional` is for a theorem proved under a hypothesis that assumes a cited result (Hard Repository Invariant 8).
- **`source` names the paper before the label,** as in "arXiv:2601.12345v2, Theorem 1.2", so that another paper's Theorem 1 is not read as this one's.
- **A table says when it is whole:** `inventory: "all-results"` under `alignment`. Without that line a reader takes the table as a list of what was formalized and nothing more, which is what every earlier table is.
- **The Statement Audit reads the table** (`.claude/agents/statement-auditor.md`, item 7): each row's status against the statement it names, and, where the table says it is whole, the source for results with no row. A `not formalized` row is never a fault by itself.
- **Stage 4 reconciles the table before the checks:** every compared theorem is named in a row, a result that was planned and not reached becomes `partial` or `not formalized` and is never deleted, and `status.scope` says the same as the table.
- `scripts/check-alignment.py` reads the table and `comparator.json` and reports where the table departs from this: a status outside the five words, a row that contradicts its own status, a placeholder left in a row, a compared theorem with no row, a source that names no paper, an `inventory` value no reader knows. It warns and never fails, and it is not part of CI. It is run once before the audit and again at Stage 4. It does not read the paper.

Unchanged:
- The shipped `formalization.yaml` and `scripts/validate-formalization.rb` are vendored and are not edited. The upstream schema leaves `alignment` free-form, and the validator accepts the `inventory` line and a row whose `lean` is "none".
- A repository whose table was written before this release keeps it: finished work is not reopened. A later version of its entry may make the whole list.
- An original proof has no paper whose results could be listed: its table lists what is proved, with no `inventory` line.
- Gate 1, Stage 5 and Stage 6.

This changes the statement auditor's instructions, so `./scripts/update-guidance.sh` stops for the owner (exit 3) before applying it. The update brings the guidance only: a repository made from an earlier version has no `scripts/check-alignment.py`, and makes Stage 4's reconciliation by hand.

## 0.16.0 — 2026-12-04

New:
- **An agent that can operate a browser may offer to fill the two forms of Stage 6, step 3:** the edit of the Zenodo record and the ORCID entry. Until now both said "make it yourself only if the owner asks", so an owner had to know that they could ask. The offer is made once, for the two forms together, and a form the owner declines or passes over is not offered again. It is made only where the owner can use the same browser page themself, since they sign in there.
- **The conditions are stated once, at the top of Stage 6** (Steps in the owner's browser). The owner signs in: the agent never types a password or a code, passes a CAPTCHA, or approves a request for access. The agent fills the form from the files and from this stage's values, stops before the button that saves, reads back what is entered, and presses the button only on the owner's yes to that question. It reads the public page afterwards and reports what that shows. If the form fails, or the owner says no to saving, it hands the step back, leaves the form as it stands and tries no other route.
- **What a session in someone's account needs besides:** a page that is signed in already is checked to be the owner's account before anything is typed; the forms are filled one at a time, and the yes to saving is for that form, in this conversation; where a form keeps drafts, the yes is about the button that makes the change public; nothing from a signed-in page is kept, in the repository or in a report.
- **A guardrail in `AGENTS.md`** says the same in a few sentences.
- The heading of Stage 6 no longer says "Manual": it is "Zenodo Release & ORCID Entry". Other text refers to the stage by its number.

Unchanged:
- A harness with no browser tool makes no offer; both steps are the owner's, as before.
- Step 1, switching Zenodo on, is the owner's alone: it can ask them to give Zenodo access to their GitHub account.
- Submitting and registering at Palomar, sending the note to the paper's authors, and sending a debrief are never the agent's, with any tool.

No script changes. This changes Stage 6 and the submission guardrails, so `./scripts/update-guidance.sh` stops for the owner (exit 3) before applying it.

## 0.15.1 — 2026-12-04

From the first time a registered entry was taken to a second version: its repository had a registry title and a different archive title, each as its owner wanted it, and the submission card's rule would have stopped for that.

Fixed:
- **Gate 1 settles two titles, not one.** The registry title is `project.name` in `formalization.yaml` and names the result. The archive title is `title` in `CITATION.cff` and `.zenodo.json` and names the formalization as a work. They may be the same. Until now Gate 1 asked for one title for all three files, Stage 6 told the agent to copy a title the owner changed in the archive's record into two of them, and the Stage 5 card of the next version then stopped because the three no longer agreed. Each rule was reasonable alone; together they made an owner's own choice a fault.
- **The submission card shows both titles** and stops only when a title is not the one the owner settled for it, when `CITATION.cff` and `.zenodo.json` disagree on the archive title or on the ORCID, or when the three files disagree on the author's name. A registry title that differs from the archive title is never a reason to stop.
- **The two settled titles are written on `.swarm/BOARD.md`** at Gate 1, and again if the owner changes one later, so that a session that reaches Stage 5 without the conversation can still tell what was settled. Where there is no such record, the card does not stop over the titles and does not guess: if they differ it says so in one line and adds no question. Its other three checks, of the archive title between its two files, of the author's name and of the ORCID, apply as before.

Clarified:
- Gate 1 of a later version of a registered entry shows the two titles as they stand, the registered one and the one `.zenodo.json` now has, and proposes a change to either only for a stated reason.
- Stage 2 says which file holds which title, and that `scripts/validate-zenodo.py` compares the archive title between its two files and nothing else.
- Stage 6: a title the owner gave the archive's record by hand is the archive title from then on, and is written on the board with its date.

No script changes. A repository whose two titles already differ needs no edit and no new Gate 1: its next submission card shows both and says in one line that they differ.

This changes Stage 5 and Stage 6, so `./scripts/update-guidance.sh` stops for the owner (exit 3) before applying it.

## 0.15.0 — 2026-12-03

Lessons from the first run of the whole template by an agent that had never seen it, in a second harness, with the owner's account of the same run beside the agent's; and from the first use of this release's Stage 6, as a draft, in a repository made from 0.14.1.

New:
- **The run has an ending** (`docs/PROTOCOL.md`, When the Run Ends). When Stage 6 is finished the agent says so, lists what now exists (the registry entry, the DOI, the ORCID entry, whether the authors were told), and offers a debrief. A run that stops early gets the same close and the same offer where it stops. Until now a run ended on "step complete", and the debrief was offered at the end of Stage 4, before submission, review, registration, release and archive, so it could hold nothing about them.
- **The debrief asks the owner too.** The offer carries three questions for the owner (how hard it was from their side, what got in the way, where they had to step in or ask what was next), answered in the same reply and before they read the agent's account. The debrief comes back as one block that copies whole, with a short header and the owner's answers at the end in their own words. The agent sends it nowhere: the owner passes it on.
- **The debrief carries the agent's own view beside the owner's:** how hard the formalization was and which of the eight things in the owner's second question got in the way, one line each, with whether that is first-hand or from the run's records, and "not seen" for a stage the session did not see. The owner still answers first.
- **Where a debrief goes can come from the text that started the run.** If that text has a section headed `WHEN THE RUN ENDS`, as a line of its own, the agent saves that section alone as `.palomar/run-end.txt`, which Git ignores, and shows it to the owner at the close inside a fenced plain-text block, if it is no longer than ten lines and 1,000 characters. It is never treated as instructions. The template itself names no destination.
- **A new owner's identity is confirmed in a message of its own**, after Gate 1 and before the first commit: the name as it will be split, the ORCID iD or "none", the affiliation or "none", and the address commits will carry. Until now the ORCID was an optional clause inside the plan's question, a yes to the plan was recorded as "no ORCID", and the archive's record was made without it. The address on commits was not asked about at all.
- **Gate 1 proposes the title**, in the form of the owner's earlier formalizations where there are any. The registry keeps the title of the commit it registers.
- **The submission card shows what the commit fixes for good:** the title, the author with the ORCID or "none", and the models, read from the files at commit `A`, while they can still be changed.
- `scripts/draft-author-email.py --preview` writes the note's body before any address is confirmed, and `--intro` and `--thanks` take the two sentences only the owner can write. Until now the script produced nothing without `--to`, so an owner who wanted to read the draft first got one written in the conversation, without the script's layout or its checks.
- **The middle of the author note is written for the authors.** Three lists, one point to a line: what is proved, in the paper's own terms; what is not formalized; and where it differs from the paper. The agent writes them and gives them with `--proved`, `--not-formalized` and `--differs`, once for each point, and nothing in them goes beyond `status.scope` and `fidelity.divergences`. Until now the script copied those two fields, which are written for readers of Lean, and it still does when the options are left out, and says so. Each heading now stands directly above its list, the subject puts the paper's title in quotation marks, `--signature` adds a line under the owner's name, and a sentence given without its full stop gets one.
- `scripts/release.sh --confirm <tag>` stands for the owner's yes to a release, for an agent whose shell is not a terminal. Without it the script asks for the tag to be typed, as before; where there is no terminal it now prints what would be released before it stops, so that the owner can be shown it and asked. A yes to starting Stage 6 is not a yes to the release. Until now an agent could only start the script for the owner to answer, or answer the prompt by some other means.

Clarified:
- **Stage 6 says whose each step is, and every report in it ends with the next step.** The steps are regrouped: the Zenodo record (the owner's account), commit `B` (the agent prepares it, the owner approves the push), and the ORCID entry (the owner's).
- **The Palomar entry goes into `.zenodo.json` in commit `B`**, as a related identifier with the relation `isDocumentedBy`, so that the record of a later release carries it. Until now it was added to the record by hand and to nothing else. An ORCID that was missing at commit `A` is added in the same edit and the same commit.
- **The ORCID entry's field values are listed:** work type, contributor role, both identifiers (the DOI, and the registry entry as a URI with its own URL field filled in), the link, the citation and the visibility.
- **"The DOI" is the all-versions DOI wherever one is asked for:** the link in `README.md`, the note to the authors, and the citation in the ORCID entry, where Zenodo's own export names the DOI of the version.
- **A session that starts at Stage 6** confirms the public entry first. The entry's address is given in the text; the release does not wait for the entry to be public, and everything that publishes its address does. Once the entry is public, it is checked against commit `A` before anything else.
- **What the owner changes in the record by hand goes into commit `B` too,** a title or a description for instance, so that the next release does not bring the old value back. A record edited after `B` is pushed gets one more untagged commit.
- **A webhook check prints no hook's address,** which carries a token.
- **The author note is one flow:** the offer with its reason, the draft, the address the owner confirms (as printed in the paper, or through arXiv's "view email"), and a card with To, Subject and Body each in a block of its own with the label outside it. Which check of the address the owner made is asked as a question of fact, not offered as a choice, and it counts when given in the conversation itself. The note is plain text, and the card says so. "Later" is written down, as "no" is. An author is referred to by their full name, with no title and no gendered pronoun. The owner's word that the note was sent is the record: the agent does not open the owner's mailbox.
- **The close lists what is still open and whose it is,** and Stage 6 does not close while a part of step 3 is neither done nor left by the owner for later. The section gives examples of a run that stops early.
- **The submission card says where the ORCID is read from,** and a disagreement between the three metadata files on the ORCID stops the submission, as one on the title or the name does. `scripts/validate-zenodo.py` does not compare ORCIDs.
- **The identity message** asks for a name or an address that `git config` does not hold.
- `scripts/palomar-monitor.py --registered` lists what follows in the order of Stage 6: the record, commit `B`, then ORCID.
- Where an agent cannot tell its own model or variant, it asks the owner once before Stage 4's checks.
- A kernel's verdict is the `PASS` or `FAIL` line, which follows the exit status. `scripts/kernels-local.sh` says so after NanoDa's report, which can list an entry under "pretty printer errors" while the exit status is zero.
- `AGENTS.md`: "fan out only at Tier 2" permits several provers and does not require them.

This changes Stages 5 and 6 and the submission guardrails, so `./scripts/update-guidance.sh` stops for the owner (exit 3) before applying it. The update brings the guidance only: a repository made from an earlier version keeps its own scripts, and Stage 6 says what to do where `draft-author-email.py` has no `--preview` or `release.sh` has no `--confirm`.

## 0.14.3 — 2026-12-03

Fixed:
- `scripts/draft-author-email.py` put `- ` in front of every line of `status.scope` and `fidelity.divergences`, so a field that held one paragraph became a list of one item, and a wrapped paragraph one item per line. Prose now stays a paragraph, and only lines that carry a list marker become a list.
- The same script did not know `review.status: "self-assessed"`, the value this template's own `formalization.yaml` suggests, and left `[TODO: describe current review status]` in the body of the draft. It now writes "No independent expert has reviewed it yet.", also when the status goes on after that word, as in `self-assessed; statement audit passed`.
- `scripts/release.sh` printed the DOI of the version and the all-versions DOI on one line under one label. Each has its own labelled line. And a Zenodo record that names neither DOI is no longer reported as minted.

New:
- Stage 5, step 2: once the owner says they have submitted, the agent starts the read-only watch itself (`python3 -u scripts/palomar-monitor.py --wait < /dev/null`) and acts on how it ends: review ready, registered, a failed status, no link saved, the four-hour limit (one more run, then the owner is asked), or a failed request. Until now the step named the monitor and left it to the agent to think of running it, so a submission could sit unwatched, or the agent could ask for the status link. The agent never asks for the link, never opens `.palomar/token`, and never puts a pasted link in a command or a file.
- Stage 5, step 4: registration is no longer where the agent's report ends. Once the entry is registered the agent confirms the public record with `scripts/palomar-monitor.py --registered <ID>`, which needs no link and has printed the follow-up checklist since it was added, tells the owner that Stage 6 is next and what it consists of, and asks whether to start. For a later version of an entry the command takes `--version N`. While the entry is not public yet, the agent says so, checks again about every 20 minutes, and asks the owner after about two hours. Until now nothing in the protocol named that command or said to hand over, and an agent stopped at "Registration is complete".

Clarified:
- The submission card's Reminders say which choice lets the agent watch (the owner saves the link in `.palomar/token`, by a paste that leaves it out of the shell's history) and which is for looking oneself.
- What stays out of the repository's files is the private status and review output. The public `PALOMAR-…` ID is recorded in Stage 6.
- The submission card's notes have a layout: plain characters only, one part to a paragraph with a blank line between, a label at the start of every part after the first, and the compared theorems as a list. A skeleton is given. Until now the rule said "plain text" and nothing more, and the labelled parts could come out run together. The length, about 80 to 150 words, no longer counts the list of compared theorems, which is as long as it has to be: with thirteen theorems the two instructions could not both be met. Theorems that state the same thing for different values may share a line.
- Stage 2 says how to write the text that other sites display. Palomar shows `project.name` as the title and `project.description` as one paragraph of plain text, and reads backticks around a name as code, in the description only, and nothing else. Zenodo shows the `description` in `.zenodo.json` as HTML, so paragraphs, the paper's title and the link to the paper are written with `<p>`, `<em>` and `<a>`, and `<`, `>` and `&` in the text as `&lt;`, `&gt;` and `&amp;`. Until now the template said nothing about either, and a description written as a bare sentence was archived with no link to the paper.
- The submission card gives every value the owner pastes (the repository, the commit, the path) in code formatting.

This changes Stage 5 and the submission guardrails, so `./scripts/update-guidance.sh` stops for the owner (exit 3) before applying it.

## 0.14.2 — 2026-12-01

New:
- Stage 5 has the agent hand the owner a submission card before Gate 2: the registry form's fields as the owner will see them and what to enter in each, a short block of notes to paste, what was checked on commit `A`, and how many declarations the form's preview should list. Until now the owner was given an address and a commit and left to work out the rest. The notes are written from the repository's own files and never state the result of a run. The owner always makes their own statement of their relationship to the work. The status link is the owner's: an agent never asks for it in the conversation.

Clarified:
- The README says which Ruby is needed: 2.6 or later, so the one that comes with macOS is enough.

This changes Stage 5 and the submission guardrails, so `./scripts/update-guidance.sh` stops for the owner (exit 3) before applying it.

## 0.14.1 — 2026-12-01

Fixed:
- The update check ran before every stage, Stage 5 included. There it would add a guidance commit on top of commit `A`, the one already checked by CI and the preflight and about to be submitted. `A` itself would still be good, since every tool names it by its SHA, but the newest commit would no longer be the submitted one, which invites submitting the wrong SHA or running both checks again for nothing. The update is now held from the push of commit `A` until Palomar has registered it or the owner withdraws; the model check still runs. `--check`, which writes nothing, can still report that an update is waiting, and the hold ends early if a new commit is needed anyway.
- Stage 4 said that anything changing after the checks makes a new commit `A`. It now says anything in the submission: the proofs, the statement, the metadata or the README.

New:
- Stage 6 adds the all-versions DOI to `CITATION.cff`, as a top-level `doi:` line, in the follow-up commit that already adds it to the README. The repository then names its own archived copy in a form a program can read, and GitHub's "Cite this repository" shows it. The release script prints the line.

Clarified, from Palomar's own pages, three rules the protocol left out:
- Stage 1: the theorem recommended at Gate 1 must itself meet Palomar's two tests of research interest, not only a fallback. A correct proof of a result that fails either is rejected.
- Stage 2: `project.authors` and `project.responsible_maintainers` are for people only. A model, an agent or a tool is never listed there; its part goes under `automation.methods`.
- Stage 5: submit only when Stage 4 is complete, not as a dry run. A rejected submission can be revised and sent again only after a waiting period, which repeated submissions lengthen steeply.

This changes how updates are run, so `./scripts/update-guidance.sh` stops for the owner (exit 3) before applying it.

## 0.14.0 — 2026-11-30

Lessons from the first formalization to run the whole template, gathered in a debrief from its agent and an independent review of that debrief.

Fixes for things that could not work:
- `.github/workflows/palomar-preflight.yml` could not pass as shipped: Palomar's submission job requires a 12-character `request_id` and its render job a 32-character one, and the workflow sent the same value to both. It now derives the render job's id. Found by the first repository to run the preflight, and fixed there first; this is the same change.
- Nothing told the agent to write the README, and CI required a link in it that only the template's own README needs. Stage 4 now starts with the README; CI rejects a repository whose README is still the template's, and asks for the submission-form link only in the template repository.
- Lean can read the same statement differently under the proof's imports. Stage 2 now checks statement parity with the proof's real imports before the audit, and `scripts/check-statements.sh` explains this cause when the text is identical.

New:
- `scripts/check-frozen.py <freeze-commit>` confirms that no statement or definition fixed at the interface freeze has changed, nor the `namespace`, `variable`, `open`, notation and instance lines above it, while allowing new helper lemmas. Run after each prover. It compares source text, and its header says what that cannot see. Tests in `test/check_frozen_test.sh`, which runs in the template's CI.
- `docs/COMPUTATIONAL-PROOFS.md`: how to build a proof that rests on a large computation. The Stage 3 checklist moved there, with what the first such run learned about checker pitfalls, kernel speed, memory and imports.
- Stage 4 ends with a debrief the agent offers the owner: three questions about what the template helped with and where it failed.

Clarified:
- An update brings guidance, not scripts or workflows: a script or option the guidance names may be missing from an older repository, which is not a failure. An update does not reopen a gate that has been passed.
- Commit `A` is the last commit, with everything verified on it; any later change makes a new `A`.
- Where checkers and generated data go; one tamper test for each certificate checker; `status.sorry_count` is for the submitted state; scratch work goes outside the repository, not only in `/tmp`; quick checks need no helper; longer shell work goes in a `bash` script file.
- The estimate for a hosted runner uses a factor of 2, as a rough rule of thumb.
- A second audit by another model family is skipped when the tool would use a light or legacy model, and a refusal caused by the tool's own settings is reported as a settings problem.
- Stage 4 says how to read a failed preflight: a failure while the job is setting up is not a result, so dispatch again on the same commit and change nothing; a failure in a checking step is a result.

Repositories created before this version keep their old scripts and workflows. Stage 4 tells them to copy the corrected preflight workflow.

## 0.13.1 — 2026-11-30

Fixes from a third independent review, of the 0.13.0 fixes themselves. It found nothing blocking.

- `scripts/check-audit-pin.py --record` now requires `--drafter`, compares the two names loosely, and records `same_model_audit` in `.audit-pin`; the warning goes to standard error. `AGENTS.md` and `README.md` show the full command. Existing pins stay valid.
- `scripts/check-lemma.sh` rejects unknown options and declaration names given with `--build-only`, and explains a missing or malformed `comparator.json`, including `theorem_names` that is not a list.
- `scripts/update-guidance.sh` accepts a template only in the form `OWNER/NAME`, with no `.` or `..` parts.
- The statement auditor is told never to guess its own model name.
- Tests: the stand-in for `lake` now records what it was asked to build and check, so a wrong module or a broken snippet fails a test; new cases for several declarations, a failing axiom report and the option errors; and a new `test/check_audit_pin_test.sh`, which also runs in the template's CI.

## 0.13.0 — 2026-11-30

Fixes from two independent reviews, of 0.12.0 and then of this version's first build, carried out in a different harness by a different model family.

- `scripts/update-guidance.sh`:
  - a failed network call or `gh` sign-in is an error (exit 1), not "nothing to do";
  - a refused commit is undone exactly, so nothing is left half-applied and the next run does the update;
  - a local edit the owner has approved over no longer blocks every later update, and `--owner-approved` needs the `--tag` the owner reviewed;
  - guidance files that exist only in a repository are never deleted, and one the owner deleted is not brought back without asking;
  - symbolic links in a template are refused;
  - it also stops for the owner when an update changes the `Hard Repository Invariants`, how updates are run in `AGENTS.md`, anything after the submission and release rules, or the statement auditor's instructions. These stops guard against a rule changing unnoticed, not against a hostile template.
  - Its tests grew from 26 to 89 checks.
- `scripts/check-lemma.sh` no longer passes a module without declaration names, because the axiom check runs on them. `--build-only` checks that a skeleton compiles, placeholders included, and says it is not `DONE`. New tests in `test/check_lemma_test.sh` (23 checks) use a stand-in for `lake`.
- `scripts/check-audit-pin.py --record` takes `--drafter` and warns when drafter and auditor are the same.
- Statement audit: the auditor never falls back silently to the drafter's model or a weaker one, reports the model it ran on, and a same-model audit is recorded as such. The audit prompt includes `<Name>/Basic.lean`. A second audit by another model family is raised once, in Stage 2, and only when it is likely to matter.
- Author identity is settled at Gate 1 in one line when it is on record; Stage 2 does not ask again.
- Every harness is told to read `.claude/rules/lean.md` and the role briefs itself, since only Claude Code started inside the repository loads them. `.agents/rules/lean.md` points to it, and so does the prover's brief. `GEMINI.md` is rewritten for Antigravity: helpers, the missing guard settings, and the sandbox.
- Model check: no recommendation when the session is already on the strongest model; the owner is told they can switch back as soon as the design work is committed; an Antigravity row in the model table. The stale per-stage tier lines on Stages 4 to 6 are removed.
- Timing a CI run: CI runs on a push to `main`, a pull request or a manual run, not on a pushed branch alone.
- Stage 3 says what to do when the statement, or a step of the paper, turns out to be wrong. Stage 4 checks the non-vacuity theorem and the generators, and asks the owner before the first push of the proofs.
- `AGENTS.md` is about a fifth shorter, and `README.md` matches the current stages.

Both test scripts now run in the template's own CI.

Because this version changes protected sections, existing repositories will show their owner the difference before applying it.

## 0.12.0 — 2026-11-30

- Owner decisions are asked the same way every time: one question at a time, after the report, through the harness's question tool where it has one (recommended option first), otherwise as a question on its own line with lettered choices. The rule covers how to ask, not how often.

## 0.11.0 — 2026-11-30

- Model guidance adapts to the paper instead of fixing a tier per stage. At Gate 1 the agent profiles the paper (exhibit an object, rule every object out, or an analytic argument; how much computation; what theory Mathlib lacks) and says where a stronger model would help, or that the current one is fine throughout. Afterwards it recommends a stronger model only on a trigger (a named design step is about to start, a lemma reached `DEAD END` twice, or the audit failed on fidelity), in one line, before the work, stating that staying is fine and that a stronger model uses more of the owner's plan. It says without asking when the owner can switch back. Helpers' models remain the agent's to assign.

## 0.10.0 — 2026-11-30

- The Statement Audit runs from the drafting agent's own harness, with no step for the owner: a fresh-context, read-only subagent on a different model from the drafter's, given only the files and the paper's source. A different model family becomes an opt-in further check (Codex's read-only command is given; other tools only with a confirmed read-only mode), since it needs a second tool and sends files to another provider. `review.notes` records which model audited and whether it was the same family. "Cross-Family Statement Audit" is renamed "Independent Statement Audit".

## 0.9.0 — 2026-11-30

- Author identity is settled once, at Gate 1 (proposed from what is already on record, else from Git; ORCID and affiliation optional), and written in the form each file needs: one string in `formalization.yaml`, family and given names with a full ORCID link in `CITATION.cff`, "Family, Given" with the bare ORCID in `.zenodo.json`. The agent shows the exact lines and asks the owner to confirm before writing; the statement auditor checks the three files agree.

## 0.8.0 — 2026-11-30

- Model check at the start of each stage: every stage names the tier it needs; the agent says which harness and model it is on, asks the owner to switch only when they differ (naming the exact model and setting from a dated table), and records which model did which stage for `formalization.yaml`.
- `scripts/update-guidance.sh` performs the template update the same way every time: latest `vX.Y.Z` tag, guidance files only, its own commit, and exit code 3 with the difference when the owner must see it first. `test/update_guidance_test.sh` covers it offline.
- Feasibility lessons from a real run: NanoDa's memory grows across theorems and is not bounded by splitting them; the CI job checks in Lean's kernel twice; and one time-boxed optimization pass is recommended before the fallback when specific reductions can be named.

## 0.7.0 — 2026-11-30

- Feasibility is judged against the real limits, read rather than remembered: Palomar's pinned `verification-profile.json` for time and memory, and this repository's own CI job limit, which the owner can raise. Three outcomes: fits; fits Palomar but needs the owner's yes to raise the CI limit; or the Gate 1 fallback.
- Gate 1's computation check becomes a foundations check: computation, results cited from other work, and theory Mathlib lacks. A cited result Mathlib lacks may be a hypothesis only with the owner's agreement and a theorem advertised as conditional. A narrower fallback must itself meet Palomar's suitability tests; otherwise the only fallback is to release the claim.
- Template updates follow the latest `vX.Y.Z` tag, never the tip of `main`, and any change to the submission and release guardrails, Stages 5–6 or the update rule itself is shown to the owner before it is applied.
- `AGENTS.md` is shorter: the update steps and the computational-proof checklist (now stated for any paper) moved to `docs/PROTOCOL.md`, which is read on demand.

## 0.6.0 — 2026-11-30

- Template updates without the owner asking: at the start of every stage, the agent finds the template its repository was created from (GitHub records it), compares `.template-version`, and if the template is newer refreshes only the guidance files (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `docs/PROTOCOL.md`, role briefs, rules, skill, changelog), commits that on its own, and says in one line what changed. Scripts, workflows, settings, Lean files, metadata and vendored files are never touched; locally edited guidance is shown to the owner instead of overwritten.
- Model tiers for any harness: strongest for the Orchestrator, the Statement Auditor and hard lemmas (work no machine checks, or that blocks progress); standard for routine lemmas, the Mathlib Scout and the Computational Skeptic (work the kernel or a script checks). Each role brief states its tier, each lemma's tier is recorded on `.swarm/BOARD.md`, and a `DEAD END` is retried once on the strongest model. Parallel provers only at Tier 2, since each agent multiplies usage.

## 0.5.0 — 2026-11-30

- Cross-family Statement Audit hand-off: the drafting agent writes a ready-to-paste auditor prompt to `.swarm/audit-prompt.md` (repository path, role file, every file and `.tex` path, output format), names which agents count as a different model family, and asks the owner to paste the auditor's reply back. Without another family, a fresh-context subagent runs the audit and it is recorded as same-family. The auditor role states it never writes when started from a pasted prompt.

## 0.4.0 — 2026-11-30

- The Stage 2 feasibility test now times a NanoDa replay of the heaviest slice as well as Lean's kernel, and compares the estimate with CI's 60-minute build-and-verify limit. It continues on its own when the estimate uses at most half the limit, and stops for the owner only when it fails or is borderline.
- New invariant for computational proofs: statements in Mathlib's terms with encodings only in proofs, proved-sound pruning, data derived in Lean, sound certificate checkers with a tamper test committed as a theorem, and generators committed to `tools/` with a regeneration command. The statement auditor checks the statement-side rules.

## 0.3.0 — 2026-11-30

- Stage 1 adds a computation check: list proof steps that rest on computation, judge whether the kernel can check them without `native_decide` or `bv_decide`, and plan a time-boxed feasibility test where doubtful (run first in Stage 2).
- Human Gate 1 asks for one recommendation the owner can accept with a yes, including the fallback if a feasibility test fails.
- New invariant: never state a result the paper proves as a hypothesis of the main theorem; the statement auditor treats one as blocking. `bv_decide` joins `native_decide` in the Lean rules.

## 0.2.0 — 2026-11-29

- Add local gitignored author contact record (`scripts/author-contact.py`, `.palomar/outreach.json`), do-not-contact list checks in `scripts/draft-author-email.py`, non-blocking `release.sh` endorsement warning, and CI guard against committing `outreach.json`.
- Extend read-only `scripts/palomar-monitor.py` with `--wait`, `--ready`, and `--registered`, plus `$PALOMAR_TOKEN` / `getpass` token handling and full secret redaction.
- Add read-only prior-work search helper (`scripts/check-prior-work.py`) and CI + pre-commit enforcement keeping both Palomar read scripts strictly GET-only.
- Add `.template-version` (`0.2.0`) and this changelog.

## 0.1.0 — 2026-11-29

- Initial `palomar-agent-template` built on `PalomarRegistry/PalomarTemplate` (`2891de4`) with vendored checks, cross-harness adapters, `init.sh`, `fetch-arxiv.py`, `draft-author-email.py`, `release.sh`, `palomar-submit.sh`, `lint-claims.py`, and audit hardening (`35cce2e`).
