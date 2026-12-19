---
name: intent-check
description: Inspect a space's intent graph — hierarchy, high-leverage nodes, frontier gaps, spotlight alignment, and open task placement
recall:
  scopes:
    - command:intent-check
  tags:
    - intent-check
    - intents
    - roadmap
---

# Intent Check

Audits alignment between why work matters (`org/intents.org`), what is planned (`roadmap.yaml`), and what is actually open (`org/next_actions.org`). Surfaces high-leverage multi-intent nodes, undefined frontiers, and unplaced work.

## Command Context

| Question | Answer |
|---|---|
| Target space | `$ARGUMENTS` (e.g. `1-example`, `2-project`), or the current space |
| Source of truth | `<space>/org/intents.org` (composed with `.datacore/intents.org` and `0-personal/org/priorities.yaml`) |
| Tools used | `intent_graph`, `roadmap_validate`, `canvas_list` |
| CLI fallback | `python3 .datacore/modules/roadmap/lib/roadmap_api.py intent_graph --space <space> --tasks` |

## Steps

1. **Load the intent graph with task placement.** Call `intent_graph(space, include_tasks=True, include_outline=True)`.
2. **Review graph shape & spotlight.**
   - Summarize node counts by level/kind, high-leverage nodes (`serves` more than one intent), and active spotlight entries touching this space.
   - Check the graph's priority rule: flag any `ignored_high_leverage` node (high-leverage node with zero open tasks).
3. **Inspect gaps.** Group `gaps` by kind:
   - `frontier_no_work` — leaf nodes with no open children and no tasks (where the next action or project canvas needs to be defined).
   - `no_work` — intents with zero open tasks anywhere beneath them (ask: deliberate pause or missing next action?).
   - `unmeasurable` / `uninstrumented` — goals missing a measurable `:SUCCESS:` criterion.
   - `broken_link` — `:SERVES:` target that does not resolve.
4. **Cross-check roadmap coverage.** Call `roadmap_validate(space, include_coverage=True)` and list any item-bearing intents with no roadmap item serving them.
5. **Inspect unplaced work.** Report `task_placement.unplaced_in_space` and `by_method` (`property`, `tag`, `keyword`, `none`). Unplaced tasks are not noise — either they need an `:INTENT:` link / tag mapping, or the graph is missing a branch.
6. **Produce actionable decisions.** Present the outline and a short list of decisions for the owner (branches to add, dead goals to prune, high-leverage nodes to staff, or next actions to create).

## Boundaries

- Read-only by default — never edit `org/intents.org` or `0-personal/org/priorities.yaml` without owner confirmation.
- Respect owner-private review reports (`.datacore/lib/intent_review.py` writes only to private state, never into shared spaces).
