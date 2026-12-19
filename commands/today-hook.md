---
hook: today
module: roadmap
name: Roadmap & Sprint Today Hook
priority: 75
section: "Roadmap & Sprints"
description: Surface active/expired sprints, near-horizon human blockers, and roadmap drift in /today
recall:
  scopes:
    - command:today-hook
  tags:
    - today-hook
    - roadmap
    - sprints
---

## Roadmap & Sprint Status

For each active space containing `roadmap.yaml` or sprint files:

1. Call `sprint_status(space)` (fast offline mode: `fetch=False`, `check_prs=False`) to detect running sprints, expired sprints still marked active, and schema/health issues.
2. Call `roadmap_summary(space)` to count `now` items, delegable items, and items where `blocked_on == "human"`.
3. Call `roadmap_drift(space, check_github=False)` to flag offline drift (`no-tasks` on `now` items, stale notes, stray roadmaps).

### Output Format

Only emit a section for spaces that have active/expired sprints, human-blocked `now` items, or drift findings:

```markdown
## Roadmap & Sprints

### <space>
- **Sprints:** <N> running (<ids>), <M> expired needing close
- **Now horizon:** <N> items (<D> delegable, <H> blocked on human)
- **Human blockers:** `<id>` <title> ...
- **Drift alerts:** <K> finding(s) (`no-tasks`: X, `stale-note`: Y, `stray-roadmap`: Z)
```

### CLI Fallback

```bash
python3 .datacore/modules/roadmap/lib/roadmap_api.py sprint_status --space <space>
python3 .datacore/modules/roadmap/lib/roadmap_api.py roadmap_summary --space <space>
python3 .datacore/modules/roadmap/lib/roadmap_api.py roadmap_drift --space <space>
```
