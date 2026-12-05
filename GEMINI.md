@AGENTS.md

## Antigravity Notes

- **Lean rules are not loaded for you.** Before editing any `.lean` file, read `.claude/rules/lean.md`.
- **Helpers.** Start them with your ordinary subagent tool and the role briefs in `.claude/agents/`. Do not use the native swarm feature unless the owner asked for it.
  - `statement-auditor` must be read-only. A helper's model can be chosen only by tier, so you may not be able to confirm it differs from yours: if you cannot, report a same-model audit (`docs/PROTOCOL.md`, Stage 2).
  - A helper that can run commands can also write files. Check `git status` after `mathlib-scout` and `computational-skeptic`, not only after `lean-prover`.
- **No guard settings.** Nothing here stops a push or an edit to `Challenge.lean` except the Git hooks, and those act only at commit time. Run `./scripts/install-git-hooks.sh` once, and ask the owner before `git push`, a release, or a submission command.
- **Sandbox.** Commands that need the network (`update-guidance.sh`, `check-prior-work.py`, `fetch-arxiv.py`, `lake exe cache get`, `palomar-monitor.py`, `release.sh`, `after-release.py`) fail in the standard sandbox. Ask the owner to allow the specific command or host; never treat a blocked command as a result.
- **Your model.** A fresh session may not be told which model it is on. Record "not reported" and carry on.
- The workflow skill is `.agents/skills/arxiv-to-palomar/SKILL.md`.
