---
summary: "Roadmap, intent graph, sprint, and project canvas management for any Datacore space."
triggers: ["roadmap review", "roadmap summary", "roadmap drift", "validate roadmap", "sprint status", "sprint plan", "sprint sync", "intent graph", "intent check", "project canvas"]
context: on_match
---

# Roadmap Module

## Purpose

Unifies four tightly coupled planning layers across any Datacore space:

1. **Intent Graph** (`org/intents.org`) — *why* work matters (Vision -> Intents -> Goals -> Initiatives -> Projects).
2. **Roadmap** (`roadmap.yaml`) — outcome-level commitments where every item `serves` an `INTENT_ID`.
3. **Sprints** (`sprints/<id>/sprint.yaml`) — time-boxed execution projected into `org/next_actions.org` and `org/nightshift.org`.
4. **Project Canvases** (`CANVAS.md`, `sprints/*/canvas.md`, `org/projects.org`) — scope, roles, working agreements, and multi-action project outcomes.

## Quick Start

- Say **"roadmap review <space>"** to validate `roadmap.yaml`, check intent coverage, and surface drift and human blockers.
- Say **"sprint plan <space>"** to inspect sprint health and dry-run `sprint_sync`.
- Say **"intent check <space>"** to inspect frontier gaps, high-leverage nodes, and open task placement.

## MCP Tools

All tools are exposed via `tools/index.js` backed by `lib/roadmap_api.py`:

| Tool | Purpose |
|------|---------|
| `roadmap_summary` | North star, goals, milestones, horizon/status/track counts, blockers, optional markdown view |
| `roadmap_validate` | Schema + intent-graph validation, intent coverage, optional `field=value` query |
| `roadmap_drift` | Detect `no-tasks`, `stale-note`, `stray-roadmap`, and (opt-in) GitHub issue drift |
| `intent_graph` | Hierarchy, high-leverage nodes, frontier gaps, spotlight alignment, outline, optional task placement |
| `sprint_status` | Discover sprints, classify running vs expired, validate schema, report health drift |
| `sprint_sync` | Dry-run (default) or explicitly applied projection into `next_actions.org` and `nightshift.org` |
| `canvas_list` | Discover `CANVAS.md`, sprint `canvas.md`, and `org/projects.org` entries |

## Commands

| Command | Purpose |
|---------|---------|
| `/roadmap-review` | Full roadmap validation, coverage, bottleneck, and drift review |
| `/sprint-plan` | Sprint health check, readiness verification, and dry-run/apply sync |
| `/intent-check` | Intent graph audit, frontier gaps, and unplaced task review |
| `/today-hook` | Morning `/today` briefing hook for sprints, blockers, and drift |

## Architecture & Boundaries

- `lib/roadmap_api.py` is a thin public facade wrapping the core libraries in `.datacore/lib/` (`roadmap_validate`, `roadmap_render`, `roadmap_drift`, `sprint_files`, `sprint_sync`, `sprint_validate`, `intent_outline`, `intent_tasks`, `priority_score`).
- Read-only by default: `sprint_sync` defaults to `apply=False` (dry-run), `roadmap_drift` defaults to `check_github=False`, and `sprint_status` defaults to `fetch=False`, `check_prs=False`.
- Embargoed items (`embargoed: true`) have their `note` withheld in generated summaries and views.
- Linked git worktrees (`.git` file) are skipped during canvas and stray-roadmap discovery to avoid duplicate reports.

---

*Stable structure and capabilities live here. Learned decisions and operational preferences live as engrams — call `plur_recall_hybrid` for those.*
