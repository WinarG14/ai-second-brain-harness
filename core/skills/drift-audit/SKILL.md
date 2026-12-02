---
name: drift-audit
description: "Audit Turn-0 token budgets, skill index caps, prompt sync drift, log bloat, and eval regressions, then course-correct in staging before going live."
type: skill
pack: core
source: core v3.0 measurable context-drift workflow (2026-12-03)
status: active
---

# Drift Audit and Measurable Course-Correction

Run this skill whenever global prompts, `AGENTS.md`, skills, or logs may have drifted, bloated, or
regressed (especially after a major model upgrade or weeks of ad-hoc edits).

## Guardrails
- **Stage first, never mutate live silently:** Keep all candidate edits inside a staging directory
  until every check passes and the user explicitly approves going live.
- **Prevent benchmark overfitting:** Keep the primary scorer frozen during prompt tuning, and verify
  generalization on the unseen Out-Of-Distribution (OOD) suite (`core/evals/harness_benchmark/ood_suite.json`).
  Never tune prompt rules on OOD prompts.
- **Transactional rollback:** Snapshot every touched destination before applying live changes and
  keep a matching rollback script.

## Stage 1: Zero-Token Health and Drift Audit (< 5 seconds)
Run these read-only checks first:
- `python3 core/scripts/validate.py`
- `python3 core/scripts/profile_budget.py --check-skills --fail-on-warn`
- `python3 core/scripts/rollover_logs.py`
- `python3 core/scripts/sim.py validate`
- `python3 core/scripts/sanitize_check.py`
- If using canonical global prompts: `python3 core/scripts/sync_global_prompts.py --src templates/global_prompts --overlay local/global_prompts/overlay.md --live --check`
- On a model switch: `python3 core/scripts/sim.py transfer-audit --target-model <model>`

If every check exits 0 with zero warnings and no behavioral regression is reported, stop and report green.

## Stage 2: Measurable Baseline and Staged Autoresearch
1. Run the primary regression suite (`core/evals/harness_benchmark/suite.json` scored by `score.py`)
   and the unseen OOD suite (`ood_suite.json` scored by `score_ood.py`) against isolated clean
   baselines before changing any instruction.
2. Pre-register each hypothesis in `local/logs/sim_memory.json` via `core/scripts/sim.py` with
   `--predicted` and a concrete `policy_model` (never `"all"`). Keep SIM out of Turn-0 task prompts.
3. Apply only universal, principle-level edits in staging (zero task-specific keywords or
   workspace-specific paths in global `core.md`). Re-check Turn-0 token and skill caps on every step.
4. Discard any candidate that regresses primary accuracy, OOD generalization, or Turn-0 budgets.
5. Verify repeatability (`n=2` or `n=3`) on stochastic checks and run a fresh-context cross-provider
   review before asking the user for explicit go-live confirmation.

## Stage 3: Live Verification
After user-approved promotion, re-run Stage 1 live checks AND start one fresh session to confirm the
runtime actually loads the updated rules and skills without budget truncation.
