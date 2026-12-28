---
name: end-of-session-handoff
description: >-
  LocalCPA-specific repository closeout checklist (green GitHub Actions badge,
  `localcpa.app` direct-upload git sync, `skills/` vs `.agents/skills/` boundary,
  and handoff artifact). Use when closing out a standalone LocalCPA release or
  engineering session (global `session-wrap-up` already embeds these checks).
---

# LocalCPA Repository Closeout & Handoff

## 1. Git, Worktree, `:8742` & Live `site/` Parity
```bash
git status -sb && git worktree list && (lsof -i :8742 2>/dev/null || true)
```
- Confirm working tree is clean (or explicitly preserve active sibling-agent WIP without reverting it), remove merged subagent worktrees, and confirm no orphan server holds `:8742`.
- **Critical `site/` invariant:** Never deploy `site/` to `localcpa.app` via `wrangler` without committing `site/` to git in the same session.

## 2. Test Suite & 100% Green GitHub Badge Proof
```bash
PYTHONPATH=src python3 -m unittest discover -s tests -q
gh api repos/mozap01/localcpa/commits/HEAD/check-runs --jq '[.check_runs[] | select(.conclusion != "success" and .conclusion != "skipped") | {name, status, conclusion}]'
```
Confirm `0` test failures and `[]` (`0` failed/cancelled check-runs on `origin/main`).

## 3. Invariant & Skill Placement Check
- Record new platform/packaging/security gotchas in `AGENTS.md` (keep `AGENTS.md < 14 KB`; place detailed ML training logs in `docs/` + `.agents/skills/localcpa-model-training/SKILL.md`).
- Keep `skills/` strictly for **end-user CPA skills** and `.agents/skills/` for **maintainer skills**.

## 4. Handoff Artifact
Write `<artifactDir>/handoff_<YYYY-MM-DD>_<topic>.md` (`UserFacing: true`, `RequestFeedback: false`) with: `conversation://` link, `main` SHA + sync status, live release/Pages deploy IDs, exact `unittest` pass count, guardrails, and a 2-sentence next-session starter prompt.
