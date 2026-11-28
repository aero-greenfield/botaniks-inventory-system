---
name: ponytail-coding
description: Required whenever writing, editing, fixing, refactoring or reviewing code in this repo (Python, SQL, Jinja templates, JS, CSS, scripts, tests). Runs the ponytail:ponytail skill at the right level for the task, announces the level and why, and re-picks the level when the task changes.
---

# Ponytail coding (this repo)

Before writing or changing any code, invoke the `ponytail:ponytail` skill at the level chosen below. If the skill is not installed, say so in one line and follow its rules anyway: the smallest complete change, using what already exists in the codebase.

## Pick the level

| Level | Use when |
|---|---|
| **lite** | The user gave an exact spec or already approved a plan (e.g. "use format X", "do Phase 2 as agreed"), or it's a small UI or copy change they described. Build it as asked and name any smaller option in one line. |
| **full** (default) | Bug fixes, refactors, tests, and anything else not listed here. |
| **ultra** | New features, new scripts or files, new dependencies, schema changes, anything touching stock math (lots, batch deductions, promotions), or a vague "build me X". Question the parts the need doesn't justify before building. |

If a task fits two levels, take the stricter one (ultra > full > lite).

## Announce it

Start the first reply that writes code with one line:

```
ponytail: <level> — <why, in a few words>
```

Example: `ponytail: ultra — new analytics script; checking it's needed before adding a file`

## Self-correct

Re-check the level whenever the task changes, and announce every switch:

```
ponytail: full → ultra — fix grew into a schema change
```

Switch when:
- The scope grows (a fix needs a new table, a new file or a dependency) → go stricter.
- The user says "too much", "simpler" or "I only asked for X" → go stricter.
- The user says "just do it as I said" or approves a specific plan → go to lite.
- The work drops to a one-line tweak → full is enough.

## Never overridden by ponytail

Repo rules in CLAUDE.md win: propose changes and wait for approval, get explicit approval for production schema changes, keep the services/routes layering, log mutations with `log_action`, and run the pytest suite.
