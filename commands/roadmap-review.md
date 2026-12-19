---
name: roadmap-review
description: Review a space's roadmap health — validate schema and intent coverage, reconcile drift, surface near-horizon blockers, and produce concrete next actions
recall:
  scopes:
    - command:roadmap-review
  tags:
    - roadmap-review
    - roadmap
---

# Roadmap Review

Runs a structured, evidence-backed review of a space's `roadmap.yaml` against its intent graph, org task pool, and repositories. Prevents hand-maintained roadmap claims from drifting out of sync with reality.

## Command Context

| Question | Answer |
|---|---|
| Target space | `$ARGUMENTS` (e.g. `1-example`, `2-project`), or the current space if omitted |
| Source of truth | `<space>/roadmap.yaml` + `<space>/org/intents.org` |
| Tools used | `roadmap_validate`, `roadmap_summary`, `roadmap_drift`, `canvas_list` |
| CLI fallback | `python3 .datacore/modules/roadmap/lib/roadmap_api.py <op> --space <space>` |

## Steps

1. **Recall context.** Call `plur_recall_hybrid` for recent roadmap decisions, horizon rules, or known drift exceptions in the target space.
2. **Validate structure and intent coverage.** Call `roadmap_validate(space, include_coverage=True)`.
   - Any hard validation error (missing `done_when` on `now`/`next`, unresolved `serves`, `blocked_on: human` paired with `delegable: true`, date-based `gate`) must be listed first as a repair item.
   - Report intent coverage percentage and list any uncovered item-bearing intents (gap or deletion candidate).
3. **Inspect summary & bottlenecks.** Call `roadmap_summary(space)`.
   - Highlight total counts by horizon (`now`, `next`, `gated`, `later`) and status.
   - Surface every item where `blocked_on == "human"` or `blocked_on == "standing_block"` separately from delegable `now` items.
   - Respect `embargoed: true` items — never leak withheld notes into public or shared views.
4. **Check drift.** Call `roadmap_drift(space, check_github=True)` (use `check_github=False` if offline).
   - Group findings by kind: `gh-rejected`, `gh-closed`, `gh-open`, `no-tasks`, `stale-note`, `stray-roadmap`.
   - For each finding, propose a concrete verdict: mark done, link an open org task, re-verify note date, replace rejected issue, or add a canonical pointer to the stray markdown file.
5. **Cross-check canvases.** Call `canvas_list(space)` to surface `org/projects.org` outcomes and project `CANVAS.md` files that still have open placeholders or lack a roadmap link.
6. **Report & decide.** Present a concise review table (Validation · Coverage · Bottlenecks · Drift Verdicts · Proposed Edits). Do not edit `roadmap.yaml` without confirmation unless the user explicitly asked to apply fixes.
7. **Capture.** After approved edits, re-run `roadmap_validate` to verify 0 errors and record a brief summary in today's journal via `datacore_capture`.

## Boundaries

- Never invent status updates from prose; status comes from code, tests, PRs, and issues.
- Never schedule `horizon: gated` or `blocked_on: standing_block` items into active sprints.
- Keep `roadmap.yaml` outcome-level; individual tasks stay in `org/next_actions.org` and link upward via `:ROADMAP:`.
