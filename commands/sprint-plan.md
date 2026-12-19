---
name: sprint-plan
description: Plan, validate, and dry-run sync a space's sprint against the roadmap, sprint schema, and agent execution queue
recall:
  scopes:
    - command:sprint-plan
  tags:
    - sprint-plan
    - sprints
    - roadmap
---

# Sprint Plan

Guides sprint hygiene, planning, validation, and projection from `sprint.yaml` into `org/next_actions.org` and `org/nightshift.org`. Enforces that `sprint.yaml` is the single source of truth and that underspecified agent items are caught before the overnight queue runs.

## Command Context

| Question | Answer |
|---|---|
| Target space | `$ARGUMENTS` (space name and optional sprint ID), or the current space |
| Sprint files | `<space>/1-tracks/*/sprints/<id>/sprint.yaml` and `<space>/2-projects/*/sprints/<id>/sprint.yaml` |
| Tools used | `sprint_status`, `sprint_sync`, `roadmap_summary`, `canvas_list` |
| CLI fallback | `python3 .datacore/modules/roadmap/lib/roadmap_api.py <op> --space <space>` |

## Steps

1. **Inspect current sprint health.** Call `sprint_status(space, validate=True)`.
   - Flag any **expired** sprint still marked `active` (end date has passed) — expired sprints must be closed before opening a new one.
   - Flag any closed sprint with in-flight items (`claimed`, `in-progress`, `review`) not listed in `carryover` or lacking a terminal state (`done` / `dropped` with reason).
   - Flag any schema validation errors against `.datacore/schemas/sprint.schema.json`.
2. **Check roadmap priorities.** Call `roadmap_summary(space, horizon="now")`.
   - Select candidate items from `horizon: now` that are NOT `blocked_on: standing_block` and NOT `horizon: gated`.
   - Verify each agent-claimed sprint item specifies all required readiness fields (`title`, `roadmap`, `milestone`, `surface`, `acceptance`) — or adopts an existing org task via `org: <task-id>` that already carries `ROADMAP`, `SURFACE`, and `DONE_WHEN`.
3. **Check sprint canvas.** Call `canvas_list(space)` and verify the sprint's `canvas.md` records scope discipline, execution order, working agreement, and escalation defaults.
4. **Dry-run projection.** Call `sprint_sync(space, apply=False)` (pass `sprint="<id>"` if targeting a specific sprint).
   - Review `created`, `updated`, `queue_added`, `queue_removed`, `unqueued`, `held_in_flight`, `stuck`, `pruned_dead_entries`, and `refused`.
   - If `refused` is non-empty, fix the underspecified items in `sprint.yaml` before applying.
5. **Apply on approval.** Only after the user confirms the dry-run diff, run `sprint_sync(space, apply=True)` (or `python3 .datacore/lib/sprint_sync.py --space <space> --active --apply`).
6. **Confirm clean state.** Re-run `sprint_status(space)` and report active sprint summary, queued agent items, and any remaining human-owned actions.

## Boundaries

- Never run `sprint_sync` with `apply=True` without showing the dry-run plan first (unless explicitly instructed).
- Never silently drop or un-queue in-flight work unless it is confirmed stuck past `STALE_AFTER_DAYS`.
- Human-owned sprint items stay in `sprint.yaml` and are never projected into the agent queue.
