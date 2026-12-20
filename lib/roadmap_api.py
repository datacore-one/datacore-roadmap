#!/usr/bin/env python3
"""Public facade over Datacore's roadmap, intent graph, sprint, and canvas libraries.

Wraps the core implementations in `.datacore/lib/` (`roadmap_validate`,
`roadmap_render`, `roadmap_drift`, `sprint_files`, `sprint_sync`,
`sprint_validate`, `intent_outline`, `intent_tasks`, `priority_score`) plus
project canvas discovery (`CANVAS.md`, `org/projects.org`, sprint `canvas.md`).

Every operation returns a structured JSON-serializable dict for any space.

Library usage:
    from roadmap_api import (
        roadmap_summary,
        roadmap_validate,
        roadmap_drift,
        intent_graph,
        sprint_status,
        sprint_sync,
        canvas_list,
    )

CLI usage:
    python3 lib/roadmap_api.py roadmap_summary --space 1-example
    python3 lib/roadmap_api.py roadmap_validate --space 1-example --query horizon=now
    python3 lib/roadmap_api.py roadmap_drift --space 1-example
    python3 lib/roadmap_api.py intent_graph --space 1-example --tasks
    python3 lib/roadmap_api.py sprint_status --space 1-example
    python3 lib/roadmap_api.py sprint_sync --space 1-example
    python3 lib/roadmap_api.py canvas_list --space 1-example
    python3 lib/roadmap_api.py --stdin-json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

# Resolve `.datacore/lib` and Data root even under `python -I` (isolated mode).
_THIS_FILE = Path(__file__).resolve()
_MODULE_LIB = _THIS_FILE.parent
_DATACORE_DIR = _THIS_FILE.parents[3]
_DEFAULT_CORE_LIB = _DATACORE_DIR / "lib"
CORE_LIB = Path(os.environ.get("DATACORE_LIB") or _DEFAULT_CORE_LIB).resolve()
REPO = Path(os.environ.get("DATACORE_ROOT") or _DATACORE_DIR.parent).resolve()

for _p in (str(_MODULE_LIB), str(CORE_LIB), str(_DATACORE_DIR / "modules" / "gtd" / "lib")):
    if _p not in sys.path:
        sys.path.insert(0, _p)


# ── Helpers ──────────────────────────────────────────────────────────────────


def _json_default(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, set):
        return sorted(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _resolve_space(space: str, root: Path | str | None = None) -> tuple[Path, Path, str]:
    """Return (base_root, space_dir, space_rel_or_name) with path-traversal protection."""
    if not isinstance(space, str) or not space.strip() or "\x00" in space or len(space) > 1024:
        raise ValueError("space must be a non-empty string")
    base_root = Path(root).expanduser().resolve() if root is not None else REPO
    if not base_root.is_dir():
        raise FileNotFoundError(f"Data root not found: {base_root}")

    candidate = Path(space.strip()).expanduser()
    space_dir = candidate.resolve() if candidate.is_absolute() else (base_root / candidate).resolve()
    if not space_dir.is_relative_to(base_root) or space_dir == base_root:
        raise ValueError(f"space path escapes data root: {space!r}")
    space_label = space_dir.relative_to(base_root).as_posix()

    if not space_dir.is_dir():
        raise FileNotFoundError(f"Space directory not found: {space}")
    return base_root, space_dir, space_label


def _is_linked_worktree(directory: Path) -> bool:
    """Linked git worktrees have a `.git` file rather than a `.git` directory."""
    return (directory / ".git").is_file()


def _rel_posix(path: Path, base_root: Path) -> str:
    try:
        return path.resolve().relative_to(base_root).as_posix()
    except ValueError:
        return str(path)


def _load_org_nodes_readonly(org_path: Path) -> list[Any]:
    """Read org nodes cleanly via org-workspace (never raw text grep)."""
    if not org_path.is_file():
        return []
    from org_workspace import OrgWorkspace

    ws = OrgWorkspace()
    ws.load(org_path)
    return list(ws.all_nodes())


def _compact_item(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": item.get("id"),
        "title": item.get("title"),
        "track": item.get("track"),
        "horizon": item.get("horizon"),
        "status": item.get("status"),
        "blocked_on": item.get("blocked_on"),
        "delegable": bool(item.get("delegable", False)),
        "owner": item.get("owner"),
        "milestone": item.get("milestone"),
        "serves": list(item.get("serves") or []),
        "shipped": bool(item.get("shipped", False)),
        "embargoed": bool(item.get("embargoed", False)),
        "gate": item.get("gate"),
        "outcome": item.get("outcome"),
        "note": item.get("note"),
    }


def _fallback_render_md(data: dict[str, Any], space_label: str, public_items: list[dict[str, Any]]) -> str:
    lines = [
        f"# {space_label} Roadmap",
        "",
        f"_Generated from `{space_label}/roadmap.yaml` — updated {data.get('updated', 'unknown')}._",
        "",
    ]
    ns = data.get("north_star")
    if isinstance(ns, dict):
        status = f" ({ns['status']})" if ns.get("status") else ""
        lines.append(
            f"**North star:** {ns.get('metric', '')} — {ns.get('target', '')} by {ns.get('by', '')}{status}"
        )
        lines.append("")
    for horizon in ("now", "next", "gated", "later"):
        group = [i for i in public_items if i.get("horizon") == horizon]
        if not group:
            continue
        lines.append(f"## {horizon.title()}")
        lines.append("")
        for item in group:
            block = f" — blocked on {item['blocked_on']}" if item.get("blocked_on") else ""
            lines.append(
                f"- **{item.get('id')} · {item.get('title')}** `{item.get('track')}`{block}"
            )
            if item.get("outcome"):
                lines.append(f"  {item['outcome']}")
            if item.get("gate"):
                lines.append(f"  Gate: _{item['gate']}_")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ── 1. roadmap_summary ───────────────────────────────────────────────────────


def roadmap_summary(
    space: str,
    *,
    root: Path | str | None = None,
    include_markdown: bool = False,
    track: str | None = None,
    horizon: str | None = None,
) -> dict[str, Any]:
    """Summarize a space's roadmap.yaml with embargo redaction."""
    import roadmap_render as rr

    base_root, space_dir, space_label = _resolve_space(space, root)
    roadmap_path = space_dir / "roadmap.yaml"
    if not roadmap_path.is_file():
        return {
            "space": space_label,
            "exists": False,
            "path": _rel_posix(roadmap_path, base_root),
            "error": "roadmap.yaml not found",
        }

    data = yaml.safe_load(roadmap_path.read_text(encoding="utf-8")) or {}
    raw_items = list(data.get("items") or [])
    safe_items = rr.public_items({"items": raw_items})

    by_horizon = Counter(str(i.get("horizon") or "unspecified") for i in safe_items)
    by_status = Counter(str(i.get("status") or "unspecified") for i in safe_items)
    by_track = Counter(str(i.get("track") or "unspecified") for i in safe_items)
    by_milestone = Counter(str(i.get("milestone") or "unassigned") for i in safe_items)

    filtered = safe_items
    if track:
        filtered = [i for i in filtered if i.get("track") == track]
    if horizon:
        filtered = [i for i in filtered if i.get("horizon") == horizon]

    now_items = [_compact_item(i) for i in safe_items if i.get("horizon") == "now"]
    blocked_items = [
        _compact_item(i)
        for i in safe_items
        if i.get("status") == "blocked" or i.get("blocked_on") is not None
    ]

    tracks_raw = data.get("tracks") or {}
    tracks = list(tracks_raw.keys()) if isinstance(tracks_raw, dict) else list(tracks_raw)

    goals = []
    for g in data.get("goals") or []:
        if isinstance(g, dict):
            goals.append(
                {
                    "id": g.get("id"),
                    "goal": g.get("goal"),
                    "from": g.get("from"),
                    "next": g.get("next"),
                    "rung": g.get("rung"),
                    "serves": list(g.get("serves") or []),
                }
            )

    milestones = []
    ms_raw = data.get("milestones")
    if isinstance(ms_raw, list):
        for m in ms_raw:
            if isinstance(m, dict):
                milestones.append(
                    {
                        "id": m.get("id"),
                        "title": m.get("title") or m.get("name"),
                        "state": m.get("state") or m.get("status"),
                        "gate": m.get("gate"),
                    }
                )
    elif isinstance(ms_raw, dict):
        for mid, m in ms_raw.items():
            if isinstance(m, dict):
                milestones.append(
                    {
                        "id": mid,
                        "title": m.get("title") or m.get("name"),
                        "state": m.get("state") or m.get("status"),
                        "gate": m.get("gate"),
                    }
                )

    result: dict[str, Any] = {
        "space": space_label,
        "exists": True,
        "path": _rel_posix(roadmap_path, base_root),
        "version": data.get("version"),
        "updated": data.get("updated"),
        "north_star": data.get("north_star"),
        "goals": goals,
        "milestones": milestones,
        "tracks": tracks,
        "counts": {
            "total_items": len(safe_items),
            "by_horizon": dict(sorted(by_horizon.items())),
            "by_status": dict(sorted(by_status.items())),
            "by_track": dict(sorted(by_track.items())),
            "by_milestone": dict(sorted(by_milestone.items())),
            "delegable": sum(1 for i in safe_items if i.get("delegable")),
            "blocked_on_human": sum(1 for i in safe_items if i.get("blocked_on") == "human"),
            "embargoed": sum(1 for i in safe_items if i.get("embargoed")),
            "shipped": sum(1 for i in safe_items if i.get("shipped")),
        },
        "now_items": now_items,
        "blocked_items": blocked_items,
    }

    if track or horizon:
        result["filtered_items"] = [_compact_item(i) for i in filtered]
        result["filter"] = {"track": track, "horizon": horizon, "count": len(filtered)}

    if include_markdown:
        if isinstance(data.get("north_star"), dict):
            rr.configure(str(space_dir))
            result["markdown"] = rr.render_md(data)
        else:
            result["markdown"] = _fallback_render_md(data, space_label, safe_items)

    return result


# ── 2. roadmap_validate ──────────────────────────────────────────────────────


def roadmap_validate(
    space: str,
    *,
    root: Path | str | None = None,
    file: str | None = None,
    query: str | None = None,
    include_coverage: bool = True,
) -> dict[str, Any]:
    """Validate roadmap.yaml against org/intents.org, with optional query & coverage."""
    import roadmap_render as rr
    import roadmap_validate as rv

    base_root, space_dir, space_label = _resolve_space(space, root)
    if file:
        candidate = Path(file).expanduser()
        roadmap_path = candidate.resolve() if candidate.is_absolute() else (space_dir / candidate).resolve()
        if not roadmap_path.is_relative_to(space_dir):
            raise ValueError(f"roadmap file escapes target space: {file!r}")
    else:
        roadmap_path = space_dir / "roadmap.yaml"

    intents_path = space_dir / "org" / "intents.org"
    if not roadmap_path.is_file():
        return {
            "space": space_label,
            "valid": False,
            "path": _rel_posix(roadmap_path, base_root),
            "item_count": 0,
            "errors": [f"roadmap file not found: {_rel_posix(roadmap_path, base_root)}"],
            "notes": [],
        }
    if not intents_path.is_file():
        return {
            "space": space_label,
            "valid": False,
            "path": _rel_posix(roadmap_path, base_root),
            "item_count": 0,
            "errors": [f"intents file not found: {_rel_posix(intents_path, base_root)}"],
            "notes": [],
        }

    roadmap = yaml.safe_load(roadmap_path.read_text(encoding="utf-8")) or {}
    intents = rv.load_intents(intents_path)
    items = list(roadmap.get("items") or [])

    messages = rv.validate(roadmap, set(intents))
    notes = [m.removeprefix("NOTE ").strip() for m in messages if m.startswith("NOTE")]
    errors = [m for m in messages if not m.startswith("NOTE")]

    result: dict[str, Any] = {
        "space": space_label,
        "path": _rel_posix(roadmap_path, base_root),
        "intents_path": _rel_posix(intents_path, base_root),
        "valid": len(errors) == 0,
        "item_count": len(items),
        "error_count": len(errors),
        "errors": errors,
        "notes": notes,
    }

    if include_coverage:
        served = {s for item in items for s in (item.get("serves") or [])}
        bearing = rv.item_bearing(intents_path)
        covered = served & bearing
        uncovered = sorted(bearing - served)
        skipped = sorted(set(intents) - bearing - served)
        result["coverage"] = {
            "item_bearing_count": len(bearing),
            "covered_count": len(covered),
            "coverage_pct": (100 * len(covered) // len(bearing)) if bearing else 100,
            "uncovered_intents": [{"id": iid, "kind": intents.get(iid)} for iid in uncovered],
            "skipped_intents": [{"id": iid, "kind": intents.get(iid)} for iid in skipped],
        }

    if query:
        field, sep, value = query.partition("=")
        if not sep:
            raise ValueError("query must be formatted as field=value")
        want: Any = {"true": True, "false": False, "null": None}.get(value.lower(), value)
        safe_items = rr.public_items({"items": items})
        hits = [_compact_item(i) for i in safe_items if i.get(field) == want]
        result["query"] = {
            "expression": query,
            "field": field,
            "value": want,
            "count": len(hits),
            "items": hits,
        }

    return result


# ── 3. roadmap_drift ─────────────────────────────────────────────────────────


_STRAY_SKIP_DIRS = frozenset({".git", "node_modules", "worktrees", "4-archive", "3-knowledge", "presentations"})
_OPEN_ORG_STATES = frozenset({"NEXT", "TODO", "WAITING", "REVIEW"})


def _linked_roadmap_epics(space_dir: Path) -> set[str]:
    seen: set[str] = set()
    for fname in ("next_actions.org", "someday.org", "inbox.org"):
        org_path = space_dir / "org" / fname
        for node in _load_org_nodes_readonly(org_path):
            if node.todo not in _OPEN_ORG_STATES:
                continue
            rid = (node.properties or {}).get("ROADMAP")
            if rid:
                seen.add(str(rid).strip())
    return seen


def _find_stray_roadmaps(space_dir: Path, base_root: Path) -> list[dict[str, str]]:
    strays: list[dict[str, str]] = []
    for dirpath, dirnames, filenames in os.walk(space_dir):
        current = Path(dirpath)
        # Prune excluded dirs and linked git worktrees so we stay fast and accurate.
        pruned: list[str] = []
        for d in sorted(dirnames):
            if d in _STRAY_SKIP_DIRS or "-wt" in d:
                continue
            child = current / d
            if _is_linked_worktree(child):
                continue
            pruned.append(d)
        dirnames[:] = pruned

        for fname in sorted(filenames):
            if not fname.endswith(".md"):
                continue
            if "oadmap" not in fname and fname != "ROADMAP.md":
                continue
            if re.search(r"20\d\d-\d\d-\d\d", fname):
                continue
            pp = current / fname
            try:
                head = pp.read_text(encoding="utf-8", errors="ignore")[:1200]
            except OSError:
                continue
            if "CANONICAL POINTER" in head or "source of truth" in head:
                continue
            rel = _rel_posix(pp, base_root)
            strays.append(
                {
                    "ref": rel,
                    "message": (
                        f"{rel} reads as a roadmap and declares no canonical pointer — "
                        f"an idea landing there is invisible to every check"
                    ),
                }
            )
    return strays


def roadmap_drift(
    space: str,
    *,
    root: Path | str | None = None,
    check_github: bool = False,
    stale_days: int | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Reconcile roadmap.yaml claims against org tasks, note dates, stray files, and optionally GitHub."""
    import roadmap_drift as rd

    base_root, space_dir, space_label = _resolve_space(space, root)
    roadmap_path = space_dir / "roadmap.yaml"
    if not roadmap_path.is_file():
        return {
            "space": space_label,
            "exists": False,
            "path": _rel_posix(roadmap_path, base_root),
            "epics_checked": 0,
            "github_checked": check_github,
            "total_findings": 0,
            "clean": False,
            "error": "roadmap.yaml not found",
            "counts_by_kind": {},
            "findings": {},
        }

    stale_limit = rd.STALE_DAYS if stale_days is None else int(stale_days)
    ref_today = today or date.today()

    data = yaml.safe_load(roadmap_path.read_text(encoding="utf-8")) or {}
    items = list(data.get("items") or [])
    have_tasks = _linked_roadmap_epics(space_dir)

    findings: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for item in items:
        iid = item.get("id")
        ref = item.get("gh")
        status = item.get("status")

        if ref and check_github:
            st, why = rd.gh_state(ref)
            if st == "CLOSED" and status != "done" and why == "NOT_PLANNED":
                findings["gh-rejected"].append(
                    {
                        "id": iid,
                        "gh": ref,
                        "message": (
                            f"{iid} is {status!r} and {ref} was closed as NOT PLANNED — "
                            f"the epic points at a rejected issue and needs a live one"
                        ),
                    }
                )
            elif st == "CLOSED" and status != "done":
                findings["gh-closed"].append(
                    {
                        "id": iid,
                        "gh": ref,
                        "message": (
                            f"{iid} is {status!r} but {ref} is CLOSED as completed — "
                            f"the epic may be done, or narrower than the issue it names"
                        ),
                    }
                )
            elif st == "OPEN" and status == "done":
                findings["gh-open"].append(
                    {
                        "id": iid,
                        "gh": ref,
                        "message": f"{iid} is done but {ref} is still OPEN",
                    }
                )

        if item.get("horizon") == "now" and iid not in have_tasks:
            findings["no-tasks"].append(
                {
                    "id": iid,
                    "title": item.get("title"),
                    "message": (
                        f"{iid} is on the now horizon and no task points at it — "
                        f"nothing distinguishes 'not started' from 'finished'"
                    ),
                }
            )

        note = str(item.get("note", "")) + " " + str(item.get("evidence") or "")
        for m in re.finditer(r"(20\d\d)-(\d\d)-(\d\d)", note):
            try:
                when = date(*map(int, m.groups()))
            except ValueError:
                continue
            age = (ref_today - when).days
            if age <= stale_limit:
                continue
            near = note[max(0, m.start() - 90) : m.end() + 90]
            if re.search(
                r"NOT SHIPPED|as of\b|currently|today|still\b|remains|unchanged",
                near,
                re.I,
            ):
                findings["stale-note"].append(
                    {
                        "id": iid,
                        "dated": when.isoformat(),
                        "age_days": age,
                        "message": (
                            f"{iid} asserts a state dated {when} ({age}d old) — "
                            f"re-check or restate"
                        ),
                    }
                )
                break

    for stray in _find_stray_roadmaps(space_dir, base_root):
        findings["stray-roadmap"].append(stray)

    ordered_kinds = ("gh-rejected", "gh-closed", "gh-open", "no-tasks", "stale-note", "stray-roadmap")
    structured = {k: findings[k] for k in ordered_kinds if findings.get(k)}
    counts_by_kind = {k: len(v) for k, v in structured.items()}
    total = sum(counts_by_kind.values())

    return {
        "space": space_label,
        "exists": True,
        "path": _rel_posix(roadmap_path, base_root),
        "epics_checked": len(items),
        "github_checked": check_github,
        "stale_days": stale_limit,
        "total_findings": total,
        "clean": total == 0,
        "counts_by_kind": counts_by_kind,
        "findings": structured,
    }


# ── 4. intent_graph ──────────────────────────────────────────────────────────


def intent_graph(
    space: str,
    *,
    root: Path | str | None = None,
    include_tasks: bool = False,
    include_outline: bool = True,
) -> dict[str, Any]:
    """Inspect a space's intent graph, frontier gaps, high-leverage nodes, and task placement."""
    from intent_outline import outline as render_outline
    from intent_tasks import place as place_tasks
    from priority_score import IntentGraph

    base_root, space_dir, space_label = _resolve_space(space, root)
    intents_path = space_dir / "org" / "intents.org"
    if not intents_path.is_file():
        return {
            "space": space_label,
            "exists": False,
            "path": _rel_posix(intents_path, base_root),
            "node_count": 0,
            "nodes": [],
            "gaps": [],
            "error": "org/intents.org not found",
        }

    graph = IntentGraph.load(base_root)
    canonical = graph.canonical_space(space_label)
    prefix = f"{canonical}:"

    placement = place_tasks(base_root, graph) if include_tasks else None
    task_idx = placement["index"] if placement else None

    space_nodes = [n for n in graph.nodes.values() if n.id.startswith(prefix)]
    space_node_ids = {n.id for n in space_nodes}
    frontier_ids = sorted(
        fid for fid in (getattr(f, "id", f) for f in graph.frontier()) if fid in space_node_ids
    )
    high_leverage_ids = sorted(n.id for n in space_nodes if graph.is_high_leverage(n.id))

    by_kind = Counter(n.kind or "unspecified" for n in space_nodes)
    by_level = Counter(str(n.level) for n in space_nodes)

    all_gaps = graph.gaps(task_idx)
    space_gaps = [
        g for g in all_gaps if g.get("id") in space_node_ids or str(g.get("id") or "").startswith(prefix)
    ]

    nodes_out = []
    for n in sorted(space_nodes, key=lambda item: (item.level, item.title.lower(), item.id)):
        entry: dict[str, Any] = {
            "id": n.id,
            "local_id": n.id.split(":", 1)[1] if ":" in n.id else n.id,
            "title": n.title,
            "level": n.level,
            "kind": n.kind or None,
            "parent": n.parent,
            "children": list(n.children),
            "serves": list(n.serves),
            "high_leverage": graph.is_high_leverage(n.id),
            "success": n.success or None,
            "gate": n.gate or None,
            "metric": n.metric or None,
            "owner": n.owner or None,
            "status": n.status or None,
            "canvas": n.canvas or None,
            "roadmap": n.roadmap or None,
            "done_when": n.done_when or None,
        }
        if task_idx is not None:
            entry["task_count"] = task_idx.get(n.id, 0)
        nodes_out.append(entry)

    spotlight = [
        {
            "rank": s.get("rank"),
            "id": s.get("id"),
            "statement": s.get("statement"),
        }
        for s in sorted(graph.spotlight, key=lambda x: x.get("rank", 999))
        if s.get("id") in space_node_ids
    ]

    result: dict[str, Any] = {
        "space": space_label,
        "canonical_space": canonical,
        "exists": True,
        "path": _rel_posix(intents_path, base_root),
        "node_count": len(space_nodes),
        "counts": {
            "by_kind": dict(sorted(by_kind.items())),
            "by_level": dict(sorted(by_level.items())),
            "high_leverage": len(high_leverage_ids),
            "frontier": len(frontier_ids),
            "gaps": len(space_gaps),
        },
        "high_leverage_ids": high_leverage_ids,
        "frontier_ids": frontier_ids,
        "spotlight": spotlight,
        "gaps": space_gaps,
        "nodes": nodes_out,
    }

    if placement is not None:
        result["task_placement"] = {
            "total_open_tasks_all_spaces": placement["total"],
            "by_method": placement["by_method"],
            "unplaced_in_space": placement["unplaced_by_space"].get(canonical, 0),
        }

    if include_outline:
        lines = render_outline(graph, canonical, task_idx)
        result["outline_markdown"] = "\n".join(lines)

    return result


# ── 5. sprint_status ─────────────────────────────────────────────────────────


def _validate_sprint_data(data: dict[str, Any], schema: dict[str, Any] | None) -> list[str]:
    try:
        import jsonschema
        import sprint_validate as sv
    except ImportError:
        return []
    if schema is None:
        return []
    coerced = sv._coerce(data)
    validator = jsonschema.Draft7Validator(schema)
    errors = [
        f"{'.'.join(str(p) for p in err.path) or '(root)'}: {err.message}"
        for err in sorted(validator.iter_errors(coerced), key=lambda e: list(e.path))
    ]
    return errors or sv.closed_sprint_errors(coerced)


def sprint_status(
    space: str,
    *,
    root: Path | str | None = None,
    fetch: bool = False,
    check_prs: bool = False,
    validate: bool = True,
    today: date | None = None,
) -> dict[str, Any]:
    """Discover sprints, classify running vs expired, validate schema, and run health checks."""
    import sprint_files as sf

    base_root, _, space_label = _resolve_space(space, root)
    disc = sf.discover(space_label, fetch=fetch, root=base_root)
    running, expired = sf.active(disc, today=today)
    running_ids = {s.sprint_id for s in running}
    expired_ids = {s.sprint_id for s in expired}

    pr_lookup = sf.gh_pr_state if check_prs else None
    problems = sf.health(disc, today=today, pr_lookup=pr_lookup)

    schema = None
    validation_available = False
    if validate:
        try:
            import sprint_validate as sv

            schema = sv.load_schema()
            validation_available = True
        except (ImportError, OSError):
            schema = None

    sprints_out = []
    for sp in disc.sprints:
        data = sp.data
        dates = data.get("dates") or {}
        backlog = [it for it in (data.get("backlog") or []) if isinstance(it, dict)]
        stretch = [it for it in (data.get("stretch") or []) if isinstance(it, dict)]
        state_counts = Counter(str(it.get("state") or "unspecified") for it in backlog + stretch)

        if sp.sprint_id in running_ids:
            classification = "running"
        elif sp.sprint_id in expired_ids:
            classification = "expired"
        else:
            classification = str(data.get("status") or "unknown")

        v_errors = _validate_sprint_data(data, schema) if validate and schema is not None else []

        sprints_out.append(
            {
                "sprint_id": sp.sprint_id,
                "status": data.get("status"),
                "classification": classification,
                "start_date": dates.get("start"),
                "end_date": dates.get("end"),
                "where": sp.where,
                "source": sp.source,
                "path": _rel_posix(sp.path, base_root),
                "backlog_count": len(backlog),
                "stretch_count": len(stretch),
                "state_counts": dict(sorted(state_counts.items())),
                "validation_errors": v_errors,
                "valid": len(v_errors) == 0,
            }
        )

    return {
        "space": space_label,
        "total_sprints": len(sprints_out),
        "running_count": len(running),
        "expired_count": len(expired),
        "running": [s.sprint_id for s in running],
        "expired": [s.sprint_id for s in expired],
        "validation_available": validation_available,
        "invalid_count": sum(1 for s in sprints_out if not s["valid"]),
        "warnings": list(disc.warnings),
        "health_problems": problems,
        "healthy": len(problems) == 0 and all(s["valid"] for s in sprints_out),
        "sprints": sprints_out,
    }


# ── 6. sprint_sync ───────────────────────────────────────────────────────────


def _sync_queue_at_root(
    ws: Any,
    base_root: Path,
    space_label: str,
    wanted: list[dict[str, Any]],
    apply: bool,
    seen_sprints: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    import sprint_sync as ss

    qfile = base_root / space_label / "org" / "nightshift.org"
    if not qfile.exists():
        if not apply:
            added = [
                {"id": f"{w['id']}-q", "source_id": w["id"], "title": w["title"], "note": f"would create {_rel_posix(qfile, base_root)}"}
                for w in wanted
            ]
            return added, [], []
        qfile.parent.mkdir(parents=True, exist_ok=True)
        qfile.write_text(ss.QUEUE_HEADER.format(space=space_label, slug=ss.slug(space_label)), encoding="utf-8")

    ws.load(qfile)
    want_by_qid = {f"{w['id']}-q": w for w in wanted}
    have: dict[str, tuple[str, str]] = {}
    for n in ws.all_nodes():
        if "nightshift.org" not in str(n.path):
            continue
        pr = n.properties or {}
        nid = pr.get("ID") or ""
        if pr.get("SOURCE_ID") and pr.get("SPRINT") and nid.endswith("-q"):
            have[nid] = (str(pr.get("SPRINT") or ""), str(n.heading or ""))

    added: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    foreign: list[dict[str, Any]] = []

    for qid, w in want_by_qid.items():
        if qid in have:
            continue
        added.append({"id": qid, "source_id": w["id"], "title": w["title"], "note": "queued"})
        if apply:
            ws.create_node(
                file=qfile,
                heading=w["title"],
                state="NEXT",
                tags=["AI"] + w["tags"],
                body=f"Reference entry. The specification lives on {w['id']}.",
                ID=qid,
                SOURCE_ID=w["id"],
                SPACE=space_label,
                SPRINT=w["sprint"],
                ASSIGNEE=w["assignee"],
                SURFACE=w["surface"],
            )

    for qid, (owner, heading) in have.items():
        if qid in want_by_qid:
            continue
        if owner and owner not in seen_sprints:
            foreign.append({"id": qid, "heading": heading[:60], "sprint": owner})
            continue
        removed.append({"id": qid, "heading": heading[:60]})
        if apply:
            target_node = ws.find_by_id(qid)
            if target_node is not None:
                ws.remove_node(target_node)

    return added, removed, foreign


def sprint_sync(
    space: str,
    *,
    root: Path | str | None = None,
    sprint: str | None = None,
    active: bool = True,
    stretch: bool = False,
    apply: bool = False,
    fetch: bool = False,
    check_prs: bool = False,
    prune_limit: int | None = None,
) -> dict[str, Any]:
    """Dry-run (default) or explicitly apply sprint projection into org tasks and nightshift queue."""
    if apply:
        from org_transaction import serialized

        @serialized
        def _apply_serialized() -> dict[str, Any]:
            return _sprint_sync_impl(
                space,
                root=root,
                sprint=sprint,
                active=active,
                stretch=stretch,
                apply=True,
                fetch=fetch,
                check_prs=check_prs,
                prune_limit=prune_limit,
            )

        return _apply_serialized()
    return _sprint_sync_impl(
        space,
        root=root,
        sprint=sprint,
        active=active,
        stretch=stretch,
        apply=False,
        fetch=fetch,
        check_prs=check_prs,
        prune_limit=prune_limit,
    )


def _sprint_sync_impl(
    space: str,
    *,
    root: Path | str | None = None,
    sprint: str | None = None,
    active: bool = True,
    stretch: bool = False,
    apply: bool = False,
    fetch: bool = False,
    check_prs: bool = False,
    prune_limit: int | None = None,
) -> dict[str, Any]:
    import sprint_files as sf
    import sprint_sync as ss
    from org_transaction import SafeOrgWorkspace

    base_root, space_dir, space_label = _resolve_space(space, root)

    pruned_raw = ss.prune_dead_entries(space_label, apply=apply, root=base_root, limit=prune_limit)
    pruned = [{"id": qid, "source_id": src, "heading": heading} for qid, src, heading in pruned_raw]

    disc = sf.discover(space_label, fetch=fetch, root=base_root)
    ignored_expired: list[dict[str, Any]] = []
    if sprint:
        selected = [s for s in disc.sprints if sprint in s.sprint_id or sprint in s.where]
        if not selected:
            return {
                "space": space_label,
                "mode": "applied" if apply else "dry_run",
                "selected_sprints": [],
                "ignored_expired_sprints": [],
                "pruned_dead_entries": pruned,
                "warnings": list(disc.warnings),
                "error": f"No sprint matching {sprint!r} under {space_label}/",
            }
    elif active:
        running, expired = sf.active(disc)
        ignored_expired = [
            {"sprint_id": s.sprint_id, "end_date": sf._end_date(s)}
            for s in expired
        ]
        selected = running
    else:
        selected = list(disc.sprints)

    if not selected:
        return {
            "space": space_label,
            "mode": "applied" if apply else "dry_run",
            "selected_sprints": [],
            "ignored_expired_sprints": ignored_expired,
            "created": [],
            "updated": [],
            "queue_added": [],
            "queue_removed": [],
            "unqueued": [],
            "held_in_flight": [],
            "stuck": [],
            "foreign": [],
            "pruned_dead_entries": pruned,
            "refused": [],
            "warnings": list(disc.warnings),
        }

    org_dir = space_dir / "org"
    target = org_dir / "next_actions.org"
    if apply and not target.exists():
        org_dir.mkdir(parents=True, exist_ok=True)
        target.write_text(f"#+TITLE: Next Actions — {space_label}\n", encoding="utf-8")

    org_files = [
        p
        for p in (org_dir / "next_actions.org", org_dir / "inbox.org", org_dir / "someday.org")
        if p.exists()
    ]
    ws = SafeOrgWorkspace()
    for f in org_files:
        ws.load(f)

    keep_ids: set[str] = set()
    created: list[dict[str, Any]] = []
    updated: list[dict[str, Any]] = []
    refused: list[str] = []
    queue_want: list[dict[str, Any]] = []
    seen_sprints: set[str] = set()
    pr_lookup = sf.gh_pr_state if check_prs else None

    for sp in selected:
        sid = sp.sprint_id
        seen_sprints.add(sid)
        mine, probs = ss.agent_items(sp.data, stretch)
        refused.extend(f"{sid}: {p}" for p in probs)

        for it in mine:
            if check_prs and it.get("state") in sf.IN_FLIGHT and sf.pr_is_merged(it, pr_lookup=pr_lookup):
                refused.append(
                    f"{sid}: {it['id']} says {it['state']!r} but its PR ({it.get('pr')}) "
                    f"has merged — not projected; mark the item done in the sprint file"
                )
                continue

            adopted = str(it.get("org") or "").strip()
            tid = adopted or f"org-sprint-{ss.slug(sid)}-{ss.slug(it['id'])}"
            keep_ids.add(tid)
            tags = ["AI"] + [ss.tag_slug(t) for t in (it.get("labels") or [])]
            props = {
                "ID": tid,
                "ROADMAP": str(it.get("roadmap") or ""),
                "MILESTONE": str(it.get("milestone") or ""),
                "SURFACE": str(it.get("surface") or ""),
                "DONE_WHEN": ss.one_line(it.get("acceptance") or ""),
                "SPRINT": sid,
                "SPRINT_ITEM": str(it["id"]),
                "ASSIGNEE": str(it.get("default_claimer") or ""),
                "SOURCE": "sprint_sync",
                "REF": str(it.get("ref") or ""),
            }
            if it.get("effort_estimate"):
                props["EFFORT"] = str(it["effort_estimate"])

            if adopted:
                existing = ws.find_by_id(adopted)
                if existing is None:
                    refused.append(
                        f"{sid}: {it['id']} adopts org task {adopted!r}, which does not exist"
                    )
                    keep_ids.discard(tid)
                    continue
                have = existing.properties or {}
                for k in ("ROADMAP", "MILESTONE", "SURFACE", "DONE_WHEN", "REF", "EFFORT", "ASSIGNEE"):
                    if str(have.get(k) or "").strip():
                        props[k] = have[k]
                gaps = [k for k in ("ROADMAP", "SURFACE", "DONE_WHEN") if not str(props.get(k) or "").strip()]
                if gaps:
                    refused.append(
                        f"{sid}: {it['id']} adopts {adopted} but neither sprint nor task supplies {', '.join(gaps)}"
                    )
                    keep_ids.discard(tid)
                    continue

            node = ws.find_by_id(tid)
            if node is None or node.todo not in ss.CLOSED_STATES:
                queue_want.append(
                    {
                        "id": tid,
                        "title": str(it["title"]),
                        "tags": [ss.tag_slug(t) for t in (it.get("labels") or [])],
                        "sprint": sid,
                        "assignee": str(it.get("default_claimer") or ""),
                        "surface": str(props.get("SURFACE") or ""),
                    }
                )

            if node is None:
                if apply:
                    ws.create_node(
                        file=target,
                        heading=str(it["title"]),
                        state="TODO",
                        tags=tags,
                        body=ss.one_line(it.get("acceptance") or ""),
                        **props,
                    )
                created.append({"id": tid, "title": str(it["title"]), "sprint": sid})
            else:
                changed: list[str] = []
                for k, v in props.items():
                    if k == "ID":
                        continue
                    if (node.properties or {}).get(k) != v:
                        changed.append(k)
                        if apply:
                            ws.set_property(node, k, v)
                cur = set(node.shallow_tags or [])
                want_tags = set(tags)
                if not want_tags.issubset(cur) or any("-" in t for t in cur):
                    changed.append("tags")
                    if apply:
                        keep = {t for t in cur if "-" not in t}
                        ws.set_tags(node, sorted(keep | want_tags))
                if changed:
                    updated.append({"id": tid, "title": str(it["title"]), "changed": changed})

    unqueued: list[dict[str, Any]] = []
    held: list[dict[str, Any]] = []
    stuck: list[dict[str, Any]] = []
    foreign: list[dict[str, Any]] = []

    for node in ws.all_nodes():
        if node.todo not in ("TODO", "NEXT"):
            continue
        tags = list(node.shallow_tags or [])
        if "AI" not in tags:
            continue
        props = node.properties or {}
        nid = props.get("ID")
        if nid in keep_ids:
            continue
        owner = props.get("SPRINT")
        if owner and owner not in seen_sprints:
            foreign.append({"id": nid, "heading": str(node.heading or "")[:60], "sprint": owner})
            continue
        status = str(props.get("NIGHTSHIFT_STATUS") or "").lower()
        if status in ss.IN_FLIGHT:
            age = ss._age_days(props)
            if age is None or age <= ss.STALE_AFTER_DAYS:
                held.append({"id": nid, "heading": str(node.heading or "")[:60], "status": status})
                continue
            stuck.append(
                {
                    "id": nid,
                    "heading": str(node.heading or "")[:60],
                    "status": status,
                    "age_days": round(age, 1),
                }
            )
        if apply:
            ws.set_tags(node, [t for t in tags if t != "AI"])
        unqueued.append({"id": nid, "heading": str(node.heading or "")[:60]})

    q_added, q_removed, q_foreign = _sync_queue_at_root(
        ws, base_root, space_label, queue_want, apply=apply, seen_sprints=seen_sprints
    )
    if apply:
        ws.save_all()

    return {
        "space": space_label,
        "mode": "applied" if apply else "dry_run",
        "selected_sprints": [s.sprint_id for s in selected],
        "ignored_expired_sprints": ignored_expired,
        "created": created,
        "updated": updated,
        "queue_added": q_added,
        "queue_removed": q_removed,
        "unqueued": unqueued,
        "held_in_flight": held,
        "stuck": stuck,
        "foreign": foreign + q_foreign,
        "pruned_dead_entries": pruned,
        "refused": refused,
        "warnings": list(disc.warnings),
    }


# ── 7. canvas_list ───────────────────────────────────────────────────────────


def _parse_canvas_file(
    path: Path,
    *,
    kind: str,
    name: str,
    base_root: Path,
    sprint_id: str | None = None,
) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace")
    title = None
    sections: list[str] = []
    linked_intents: list[str] = []

    for line in text.splitlines():
        if title is None and line.startswith("# "):
            title = line[2:].strip()
        elif line.startswith("## "):
            sections.append(line[3:].strip())
        m = re.search(r"\bIntent:\s*(.+)$", line)
        if m:
            linked_intents.append(m.group(1).strip())

    placeholders = len(re.findall(r"\b(?:owner to fill|TBD|TODO)\b", text, re.I))

    entry: dict[str, Any] = {
        "kind": kind,
        "name": name,
        "title": title or name,
        "path": _rel_posix(path, base_root),
        "sections": sections,
        "open_placeholders": placeholders,
        "linked_intents": linked_intents,
    }
    if sprint_id is not None:
        entry["sprint_id"] = sprint_id
    return entry


def _find_case_insensitive_file(directory: Path, target_lower: str) -> Path | None:
    if not directory.is_dir():
        return None
    for child in sorted(directory.iterdir()):
        if child.is_file() and child.name.lower() == target_lower:
            return child
    return None


def canvas_list(
    space: str,
    *,
    root: Path | str | None = None,
    include_projects_org: bool = True,
) -> dict[str, Any]:
    """Discover project canvases (CANVAS.md), sprint canvases, and org/projects.org entries."""
    base_root, space_dir, space_label = _resolve_space(space, root)
    canvases: list[dict[str, Any]] = []
    seen_paths: set[Path] = set()

    def _add(p: Path | None, *, kind: str, name: str, sprint_id: str | None = None) -> None:
        if p is None:
            return
        resolved = p.resolve()
        if resolved in seen_paths or not resolved.is_file():
            return
        seen_paths.add(resolved)
        canvases.append(_parse_canvas_file(resolved, kind=kind, name=name, base_root=base_root, sprint_id=sprint_id))

    # 1. Space root CANVAS.md
    _add(_find_case_insensitive_file(space_dir, "canvas.md"), kind="space_canvas", name=space_dir.name)

    # 2. Track canvases and track sprint canvases
    tracks_dir = space_dir / "1-tracks"
    if tracks_dir.is_dir():
        for track in sorted(tracks_dir.iterdir()):
            if not track.is_dir() or track.name.startswith("."):
                continue
            _add(_find_case_insensitive_file(track, "canvas.md"), kind="track_canvas", name=track.name)
            sprints_dir = track / "sprints"
            if sprints_dir.is_dir():
                for sp in sorted(sprints_dir.iterdir()):
                    if not sp.is_dir() or sp.name.startswith("_") or sp.name.startswith("."):
                        continue
                    _add(
                        _find_case_insensitive_file(sp, "canvas.md"),
                        kind="sprint_canvas",
                        name=f"{track.name}/{sp.name}",
                        sprint_id=sp.name,
                    )

    # 3. Project canvases and project sprint canvases (skip linked git worktrees)
    projects_dir = space_dir / "2-projects"
    if projects_dir.is_dir():
        for proj in sorted(projects_dir.iterdir()):
            if not proj.is_dir() or proj.name.startswith("."):
                continue
            if _is_linked_worktree(proj):
                continue
            _add(_find_case_insensitive_file(proj, "canvas.md"), kind="project_canvas", name=proj.name)
            sprints_dir = proj / "sprints"
            if sprints_dir.is_dir():
                for sp in sorted(sprints_dir.iterdir()):
                    if not sp.is_dir() or sp.name.startswith("_") or sp.name.startswith("."):
                        continue
                    _add(
                        _find_case_insensitive_file(sp, "canvas.md"),
                        kind="sprint_canvas",
                        name=f"{proj.name}/{sp.name}",
                        sprint_id=sp.name,
                    )

    # 4. org/projects.org structured outcomes (via org-workspace)
    projects_org_path = space_dir / "org" / "projects.org"
    projects_entries: list[dict[str, Any]] = []
    if include_projects_org and projects_org_path.is_file():
        for node in _load_org_nodes_readonly(projects_org_path):
            if not node.todo:
                continue
            props = node.properties or {}
            projects_entries.append(
                {
                    "id": props.get("ID"),
                    "heading": str(node.heading or "").strip(),
                    "state": node.todo,
                    "tags": list(node.shallow_tags or []),
                    "owner": props.get("OWNER"),
                    "outcome": props.get("OUTCOME"),
                    "done_when": props.get("DONE_WHEN"),
                    "roadmap": props.get("ROADMAP"),
                    "canvas": props.get("CANVAS"),
                    "next_action_file": props.get("NEXT_ACTION_FILE"),
                    "next_action_id": props.get("NEXT_ACTION_ID"),
                }
            )

    canvases.sort(key=lambda c: (c["kind"], c["path"]))
    by_kind = Counter(c["kind"] for c in canvases)

    return {
        "space": space_label,
        "canvas_count": len(canvases),
        "counts_by_kind": dict(sorted(by_kind.items())),
        "canvases": canvases,
        "projects_org": {
            "exists": projects_org_path.is_file(),
            "path": _rel_posix(projects_org_path, base_root),
            "count": len(projects_entries),
            "projects": projects_entries,
        },
    }


# ── Dispatcher & CLI ─────────────────────────────────────────────────────────


OPERATIONS = {
    "roadmap_summary",
    "roadmap_validate",
    "roadmap_drift",
    "intent_graph",
    "sprint_status",
    "sprint_sync",
    "canvas_list",
}


def dispatch(action: str, params: dict[str, Any]) -> dict[str, Any]:
    """Dispatch a tool request dict to the matching operation."""
    if action not in OPERATIONS:
        raise ValueError(f"Unsupported operation: {action!r}")
    space = params.get("space")
    if not space:
        raise ValueError("Missing required parameter: 'space'")
    root = params.get("root")

    if action == "roadmap_summary":
        return roadmap_summary(
            space,
            root=root,
            include_markdown=bool(params.get("include_markdown", False)),
            track=params.get("track"),
            horizon=params.get("horizon"),
        )
    if action == "roadmap_validate":
        return roadmap_validate(
            space,
            root=root,
            file=params.get("file"),
            query=params.get("query"),
            include_coverage=bool(params.get("include_coverage", True)),
        )
    if action == "roadmap_drift":
        return roadmap_drift(
            space,
            root=root,
            check_github=bool(params.get("check_github", False)),
            stale_days=params.get("stale_days"),
        )
    if action == "intent_graph":
        return intent_graph(
            space,
            root=root,
            include_tasks=bool(params.get("include_tasks", False)),
            include_outline=bool(params.get("include_outline", True)),
        )
    if action == "sprint_status":
        return sprint_status(
            space,
            root=root,
            fetch=bool(params.get("fetch", False)),
            check_prs=bool(params.get("check_prs", False)),
            validate=bool(params.get("validate", True)),
        )
    if action == "sprint_sync":
        return sprint_sync(
            space,
            root=root,
            sprint=params.get("sprint"),
            active=bool(params.get("active", True)),
            stretch=bool(params.get("stretch", False)),
            apply=bool(params.get("apply", False)),
            fetch=bool(params.get("fetch", False)),
            check_prs=bool(params.get("check_prs", False)),
            prune_limit=params.get("prune_limit"),
        )
    return canvas_list(
        space,
        root=root,
        include_projects_org=bool(params.get("include_projects_org", True)),
    )


def _run_stdin_json() -> int:
    try:
        raw = sys.stdin.buffer.read(16385)
        if len(raw) > 16384:
            raise ValueError("request exceeds size limit")
        request = json.loads(raw.decode("utf-8"))
        if not isinstance(request, dict):
            raise ValueError("request must be a JSON object")
        action = request.get("action")
        if not isinstance(action, str) or action not in OPERATIONS:
            raise ValueError("invalid operation")
        result = dispatch(action, request)
        payload = json.dumps({"version": 1, "result": result}, default=_json_default, allow_nan=False)
        if len(payload.encode("utf-8")) > 4 * 1024**2:
            raise ValueError("response exceeds size limit")
        print(payload)
        return 0
    except Exception as exc:
        print(f"roadmap_api error: {exc}", file=sys.stderr)
        return 1


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Datacore roadmap module CLI facade")
    ap.add_argument("--stdin-json", action="store_true", help="Read a single JSON tool request from stdin")
    sub = ap.add_subparsers(dest="op")

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--space", required=True, help="Target space (e.g. 1-example or absolute path)")
        p.add_argument("--root", default=None, help="Override Datacore root directory")

    p_sum = sub.add_parser("roadmap_summary")
    add_common(p_sum)
    p_sum.add_argument("--markdown", action="store_true", dest="include_markdown")
    p_sum.add_argument("--track", default=None)
    p_sum.add_argument("--horizon", default=None)

    p_val = sub.add_parser("roadmap_validate")
    add_common(p_val)
    p_val.add_argument("--file", default=None)
    p_val.add_argument("--query", default=None)
    p_val.add_argument("--no-coverage", action="store_false", dest="include_coverage")

    p_drift = sub.add_parser("roadmap_drift")
    add_common(p_drift)
    p_drift.add_argument("--check-github", action="store_true")
    p_drift.add_argument("--stale-days", type=int, default=None)

    p_int = sub.add_parser("intent_graph")
    add_common(p_int)
    p_int.add_argument("--tasks", action="store_true", dest="include_tasks")
    p_int.add_argument("--no-outline", action="store_false", dest="include_outline")

    p_st = sub.add_parser("sprint_status")
    add_common(p_st)
    p_st.add_argument("--fetch", action="store_true")
    p_st.add_argument("--check-prs", action="store_true")
    p_st.add_argument("--no-validate", action="store_false", dest="validate")

    p_sync = sub.add_parser("sprint_sync")
    add_common(p_sync)
    p_sync.add_argument("--sprint", default=None)
    p_sync.add_argument("--all", action="store_false", dest="active")
    p_sync.add_argument("--stretch", action="store_true")
    p_sync.add_argument("--apply", action="store_true")
    p_sync.add_argument("--fetch", action="store_true")
    p_sync.add_argument("--check-prs", action="store_true")
    p_sync.add_argument("--prune-limit", type=int, default=None)

    p_can = sub.add_parser("canvas_list")
    add_common(p_can)
    p_can.add_argument("--no-projects-org", action="store_false", dest="include_projects_org")

    return ap


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.stdin_json:
        return _run_stdin_json()
    if not args.op:
        parser.print_help(sys.stderr)
        return 2
    params = vars(args).copy()
    op = params.pop("op")
    params.pop("stdin_json", None)
    try:
        result = dispatch(op, params)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, default=_json_default, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
