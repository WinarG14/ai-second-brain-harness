---
name: handoff
description: "Write a concise phase-handoff note (goal, verified decisions, file paths, next step) for a fresh thread or parallel fork instead of compacting mid-task."
type: skill
pack: core
source: core v3.0 phase-boundary context hygiene (2026-12-03)
status: active
---

# Phase Handoff

Use this skill at a major phase boundary (for example, moving from investigation or planning to
implementation, or from build to release) instead of running `/compact` in one long thread.

1. **Do not run `/compact` at a phase boundary.** Long compacted threads blur file paths, verified
   constraints, and earlier rejections.
2. **Draft a tight handoff block (under 30 lines)** containing only:
   - **Goal:** One sentence stating what done looks like for the next phase.
   - **Verified decisions and constraints:** Concrete choices already confirmed (with sources).
   - **Exact file paths and key lines:** Every file the next thread must read or edit.
   - **Open questions or blockers:** Anything still unverified.
   - **Next concrete step:** The exact first action for the fresh thread.
3. **Choose the right thread topology:**
   - **Next sequential phase:** Start a **fresh thread** and pass the handoff note.
   - **Parallel side track needing loaded context:** **Fork** the current thread when the second
     track depends directly on logs, tables, or state already loaded here.
4. Keep the handoff in chat for read-only turns, or save it under `work/` when the user asks for a
   persistent handoff file.
