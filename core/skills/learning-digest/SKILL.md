---
name: learning-digest
description: "Review offline Self-Improvement Memory (SIM), the learning log, and the run ledger to propose evidence-backed changes to skills, recipes, processes, registries, or memory with pre-registered predictions and Turn-0 pruning. Run on request (weekly digest, review the learning log). Never applies a change without approval."
type: skill
pack: core
source: adapted from a private workspace and arXiv:2611.18856 (2026-11-27)
status: active
---

# Learning digest (SIM-backed continual self-improvement)

Turn captured corrections into verified harness improvements while preventing context rot and
cross-model negative transfer. `AGENTS.md` and `core/policy/approval_gates.md` own the approval
rules.

## Read-only review

1. Load optimizer-only Self-Improvement Memory (`local/logs/sim_memory.json`, adapted from
   arXiv:2611.18856). Never load this file into ordinary Turn-0 task prompts. Run (on Windows,
   use `py -3` if `python3` is not on PATH):
   - `python3 core/scripts/sim.py validate`
   - `python3 core/scripts/sim.py list`
   - `python3 core/scripts/sim.py transfer-audit --target-model <active-model>` (when switching
     models or runtimes, reassess old model-specific edits before carrying them forward).
2. Score open or pending SIM attempts against new `local/logs/run_ledger.md` evidence FIRST:
   record `fixed` vs `missed` against each attempt's pre-registered `predicted` cases. Never mark
   a root cause `verified` or `[done]` on a file edit alone; require verified reuse.
3. Read `local/logs/learning_log.md` and matching `local/logs/run_ledger.md` rows. Ignore entries
   tagged `[done→...]` or `[archived→stale]` except when checking whether a closed failure
   recurred.
4. Count occurrences of each `[pattern]` entry: 1 is watching, 2 or 3 is emerging, 4 or more is
   strong. Normal promotion bar is 2; one decisive occurrence can be promoted only with explicit
   approval in a live session.
5. For each candidate, read the destination file live. If the rule already exists there, log a
   reuse failure (not a missing rule) in SIM and propose a deterministic structural check (script,
   validator, or hook) instead of repeating prose.
6. Draft the exact change for each candidate, including pre-registered `predicted` outcomes and
   provenance (`runtime`, `policy_model`, `domain`) for `local/logs/sim_memory.json`:
   - Skill: file, exact edit, and trigger words for its description.
   - Process or knowledge: file and edit under `add-knowledge` rules.
   - Recipe: dated refinement and `valid_from` update.
   - Memory: one `local/memory/` file and its `INDEX.md` line (heading lookup, never brittle line
     numbers).
7. **Mandatory Prune / Supersede pass:** Run `python3 core/scripts/profile_budget.py` and
   `python3 core/scripts/rollover_logs.py` (dry run). Whenever proposing a new Turn-0 rule, name
   at least one superseded or niche rule to retire or move into an on-demand pack while keeping
   its rationale in SIM.
8. List patterns with no occurrence in the last eight weeks for review (not automatic deletion).
9. Run `python3 core/scripts/validate.py` and list any pack files past `review_by`.

## Report

Present one compact approval batch: source evidence, destination, exact edit, pre-registered
`predicted` checks, and any superseded rules to prune or archive. An approval, a saved edit, and
verified later reuse are three separate states.
