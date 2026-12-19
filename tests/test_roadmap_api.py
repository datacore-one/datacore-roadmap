"""Tests for the Datacore roadmap module (lib/roadmap_api.py, module.yaml, tools/index.js).

Covers isolated synthetic fixtures for all 7 operations: happy paths,
validation errors, drift detection, sprint schema/health checks, dry-run and
applied sprint_sync, canvas discovery (including linked-worktree skipping),
CLI and stdin-JSON protocols, and manifest/tool parity.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml

MODULE_DIR = Path(__file__).resolve().parents[1]
LIB_DIR = MODULE_DIR / "lib"
API_SCRIPT = LIB_DIR / "roadmap_api.py"

if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import roadmap_api as api  # noqa: E402


# ── Synthetic Fixture ────────────────────────────────────────────────────────


@pytest.fixture()
def demo_root(tmp_path: Path) -> Path:
    """Create an isolated synthetic Datacore root with a complete `1-demo` space."""
    space = tmp_path / "1-demo"
    (space / "org").mkdir(parents=True)
    (space / "1-tracks" / "dev" / "sprints" / "2026-W50-demo").mkdir(parents=True)
    (space / "1-tracks" / "dev" / "sprints" / "2025-W01-expired").mkdir(parents=True)
    (space / "1-tracks" / "dev" / "sprints" / "2025-W02-badclosed").mkdir(parents=True)
    (space / "2-projects" / "alpha").mkdir(parents=True)
    (space / "2-projects" / "alpha" / ".git").mkdir()  # main checkout
    (space / "2-projects" / "alpha-wt").mkdir(parents=True)
    (space / "2-projects" / "alpha-wt" / ".git").write_text("gitdir: ../alpha/.git/worktrees/alpha-wt\n")

    # Space intents.org
    (space / "org" / "intents.org").write_text(
        """#+TITLE: Intents — Demo
* Build reliable developer tooling :intent:
  :PROPERTIES:
  :INTENT_ID: dev-tooling
  :LEVEL: 1
  :END:
** Ship core CLI :goal:
   :PROPERTIES:
   :INTENT_ID: ship-cli
   :LEVEL: 2
   :SUCCESS: CLI runs end-to-end with zero errors
   :END:
** Ship documentation portal :goal:
   :PROPERTIES:
   :INTENT_ID: ship-docs
   :LEVEL: 2
   :SUCCESS: Docs published and searchable
   :END:
** Never break backwards compatibility :constraint:
   :PROPERTIES:
   :INTENT_ID: no-breaking-changes
   :LEVEL: 2
   :END:
* Grow open-source adoption :intent:
  :PROPERTIES:
  :INTENT_ID: oss-growth
  :LEVEL: 1
  :END:
** Publish starter templates :goal:
   :PROPERTIES:
   :INTENT_ID: starter-templates
   :LEVEL: 2
   :SERVES: dev-tooling
   :SUCCESS: Three runnable templates published
   :END:
""",
        encoding="utf-8",
    )

    # Space roadmap.yaml
    roadmap_data = {
        "version": 2,
        "updated": "2026-12-01",
        "north_star": {
            "metric": "Weekly active installations",
            "target": "500 active installs",
            "by": "2027-06-01",
        },
        "goals": [
            {
                "id": "G1",
                "goal": "Core CLI adopted",
                "from": "beta",
                "next": "v1.0 release",
                "rung": "SHIP",
                "serves": ["ship-cli"],
            }
        ],
        "tracks": {
            "core": "Core engineering",
            "docs": "Documentation",
        },
        "milestones": [
            {"id": "M1", "title": "v1.0 launch", "state": "in_progress", "gate": "CLI tests green"},
        ],
        "items": [
            {
                "id": "R-001",
                "track": "core",
                "title": "CLI command runner",
                "outcome": "Users execute all commands deterministically from a single entrypoint",
                "serves": ["ship-cli"],
                "horizon": "now",
                "status": "in_progress",
                "delegable": True,
                "owner": "agent",
                "milestone": "M1",
                "shipped": False,
                "done_when": {
                    "condition": "All CLI integration tests pass",
                    "evidence": "test",
                    "verify": "pytest tests/test_cli.py",
                },
            },
            {
                "id": "R-002",
                "track": "core",
                "title": "Security signing key setup",
                "outcome": "Release artifacts are signed with hardware-backed keys",
                "serves": ["ship-cli"],
                "horizon": "now",
                "status": "blocked",
                "blocked_on": "human",
                "delegable": False,
                "owner": "maintainer",
                "milestone": "M1",
                "shipped": False,
                "embargoed": True,
                "note": "SECRET_EMBARGO_DETAIL — as of 2025-01-01 still pending hardware token",
                "done_when": {
                    "condition": "Signed release verifies cleanly",
                    "evidence": "artifact",
                    "verify": "cosign verify release.tar.gz",
                },
            },
            {
                "id": "R-003",
                "track": "docs",
                "title": "Interactive tutorial site",
                "outcome": "New users complete onboarding in under 10 minutes",
                "serves": ["starter-templates"],
                "horizon": "gated",
                "status": "ready",
                "gate": "Core CLI v1.0 release published",
                "milestone": "continuous",
                "shipped": False,
            },
        ],
    }
    (space / "roadmap.yaml").write_text(yaml.safe_dump(roadmap_data, sort_keys=False), encoding="utf-8")

    # Org files
    (space / "org" / "next_actions.org").write_text(
        """#+TITLE: Next Actions — Demo
#+SEQ_TODO: TODO(t) NEXT(n!) WAITING(w!) REVIEW(r!) | DONE(d!) DEFERRED(f!) CANCELLED(c!)

* NEXT Wire CLI command runner :dev:
  :PROPERTIES:
  :ID: org-demo-r001
  :ROADMAP: R-001
  :INTENT: ship-cli
  :END:
  Implementation task for R-001.

* TODO Old non-sprint AI task :AI:
  :PROPERTIES:
  :ID: org-demo-old-ai
  :END:
  Should lose :AI: tag when sprint_sync runs.
""",
        encoding="utf-8",
    )

    (space / "org" / "projects.org").write_text(
        """#+TITLE: Projects — Demo
#+SEQ_TODO: TODO(t) NEXT(n!) WAITING(w!) REVIEW(r!) | DONE(d!) DEFERRED(f!) CANCELLED(c!)

* Projects
** TODO Launch Core CLI v1.0 :core:release:
   :PROPERTIES:
   :ID: org-proj-cli-v1
   :OWNER: maintainer
   :OUTCOME: Public v1.0 CLI tagged and documented
   :ROADMAP: R-001
   :CANVAS: 2-projects/alpha/CANVAS.md
   :END:
""",
        encoding="utf-8",
    )

    # Stray roadmap vs allowed roadmap files
    (space / "stray-roadmap.md").write_text("# Informal Roadmap\nSome unlinked ideas.\n", encoding="utf-8")
    (space / "roadmap-review-2026-08-01.md").write_text("# Dated Review\nMinutes.\n", encoding="utf-8")
    (space / "ROADMAP.md").write_text("# Roadmap\nCANONICAL POINTER: see roadmap.yaml\n", encoding="utf-8")

    # Canvases
    (space / "CANVAS.md").write_text("# Demo Space Canvas\n\n## Vision\nBuild clean tools.\n", encoding="utf-8")
    (space / "1-tracks" / "dev" / "CANVAS.md").write_text(
        "# Dev Track Canvas\n\n## Scope\nCore delivery.\n", encoding="utf-8"
    )
    (space / "2-projects" / "alpha" / "CANVAS.md").write_text(
        "# Alpha Project Canvas\n\n## Foundation\n- Investment: owner to fill\n- Intent: `1-demo` > `ship-cli`\n",
        encoding="utf-8",
    )
    # Linked worktree duplicate canvas — MUST be skipped by canvas_list
    (space / "2-projects" / "alpha-wt" / "CANVAS.md").write_text(
        "# Alpha Worktree Duplicate\n", encoding="utf-8"
    )
    (space / "1-tracks" / "dev" / "sprints" / "2026-W50-demo" / "canvas.md").write_text(
        "# CANVAS — Demo Sprint\n\n## Working agreement\nKeep scope frozen.\n", encoding="utf-8"
    )

    # Sprints
    today = date.today()
    start_str = (today - timedelta(days=1)).isoformat()
    end_str = (today + timedelta(days=13)).isoformat()

    active_sprint = {
        "sprint_id": "2026-W50-demo",
        "title": "Demo Sprint",
        "status": "active",
        "dates": {"start": start_str, "end": end_str},
        "goal": "Ship CLI command runner",
        "backlog": [
            {
                "id": "B1",
                "title": "Implement CLI flags and exit codes",
                "state": "ready",
                "default_claimer": "nightshift-agent",
                "roadmap": "R-001",
                "milestone": "M1",
                "surface": "2-projects/alpha",
                "acceptance": "All CLI flag tests pass with exit code 0.",
                "labels": ["core-cli"],
            },
            {
                "id": "B2",
                "title": "Underspecified agent item",
                "state": "ready",
                "default_claimer": "nightshift-agent",
                # intentionally missing roadmap/milestone/surface/acceptance
            },
            {
                "id": "B3",
                "title": "Maintainer review of signing ceremony",
                "state": "ready",
                "default_claimer": "maintainer-human",
            },
        ],
    }
    (space / "1-tracks" / "dev" / "sprints" / "2026-W50-demo" / "sprint.yaml").write_text(
        yaml.safe_dump(active_sprint, sort_keys=False), encoding="utf-8"
    )

    expired_sprint = {
        "sprint_id": "2025-W01-expired",
        "title": "Expired Sprint",
        "status": "active",
        "dates": {"start": "2025-01-01", "end": "2025-01-07"},
        "goal": "Old sprint never closed",
        "backlog": [{"id": "B1", "title": "Old item", "state": "done"}],
    }
    (space / "1-tracks" / "dev" / "sprints" / "2025-W01-expired" / "sprint.yaml").write_text(
        yaml.safe_dump(expired_sprint, sort_keys=False), encoding="utf-8"
    )

    bad_closed = {
        "sprint_id": "2025-W02-badclosed",
        "title": "Bad Closed Sprint",
        "status": "closed",
        "dates": {"start": "2025-01-08", "end": "2025-01-14"},
        "goal": "Closed sprint with dangling review item",
        "backlog": [{"id": "B1", "title": "Dangling review", "state": "review"}],
    }
    (space / "1-tracks" / "dev" / "sprints" / "2025-W02-badclosed" / "sprint.yaml").write_text(
        yaml.safe_dump(bad_closed, sort_keys=False), encoding="utf-8"
    )

    return tmp_path


# ── Synthetic Fixture Tests ──────────────────────────────────────────────────


class TestSyntheticFixture:
    def test_roadmap_summary_filters_and_embargo(self, demo_root: Path):
        res = api.roadmap_summary("1-demo", root=demo_root, track="core", include_markdown=True)
        assert res["exists"] is True
        assert res["counts"]["total_items"] == 3
        assert res["counts"]["blocked_on_human"] == 1
        assert res["counts"]["delegable"] == 1
        assert res["counts"]["embargoed"] == 1
        assert res["filter"]["count"] == 2
        # Embargoed note must never leak
        serialized = json.dumps(res, default=str)
        assert "SECRET_EMBARGO_DETAIL" not in serialized

    def test_roadmap_validate_pass_and_errors(self, demo_root: Path):
        ok = api.roadmap_validate("1-demo", root=demo_root, query="blocked_on=human")
        assert ok["valid"] is True
        assert ok["error_count"] == 0
        assert ok["query"]["count"] == 1
        assert ok["query"]["items"][0]["id"] == "R-002"
        # `ship-docs` has no roadmap item -> uncovered
        uncovered_ids = [u["id"] for u in ok["coverage"]["uncovered_intents"]]
        assert "ship-docs" in uncovered_ids

        # Write an invalid roadmap copy and validate it via `file=`
        bad_path = demo_root / "1-demo" / "bad-roadmap.yaml"
        bad_data = {
            "tracks": {"core": "Core"},
            "items": [
                {
                    "id": "R-BAD",
                    "track": "core",
                    "title": "Same text",
                    "outcome": "Same text",
                    "serves": ["nonexistent-intent"],
                    "horizon": "now",
                    "status": "blocked",
                    "blocked_on": "human",
                    "delegable": True,
                    "shipped": False,
                }
            ],
        }
        bad_path.write_text(yaml.safe_dump(bad_data), encoding="utf-8")
        bad = api.roadmap_validate("1-demo", root=demo_root, file="bad-roadmap.yaml")
        assert bad["valid"] is False
        assert bad["error_count"] >= 3
        joined = "\n".join(bad["errors"])
        assert "done_when" in joined
        assert "contradicts delegable=true" in joined
        assert "nonexistent-intent" in joined

    def test_roadmap_drift_findings(self, demo_root: Path):
        res = api.roadmap_drift("1-demo", root=demo_root, check_github=False, stale_days=45)
        assert res["exists"] is True
        assert res["clean"] is False
        # R-002 is horizon=now with no org task
        assert any(f["id"] == "R-002" for f in res["findings"].get("no-tasks", []))
        # R-001 has org-demo-r001 -> must NOT appear in no-tasks
        assert not any(f["id"] == "R-001" for f in res["findings"].get("no-tasks", []))
        # R-002 has stale note dated 2025-01-01
        assert any(f["id"] == "R-002" for f in res["findings"].get("stale-note", []))
        # stray-roadmap.md flagged, ROADMAP.md (canonical pointer) and dated review ignored
        strays = [f["ref"] for f in res["findings"].get("stray-roadmap", [])]
        assert "1-demo/stray-roadmap.md" in strays
        assert "1-demo/ROADMAP.md" not in strays
        assert "1-demo/roadmap-review-2026-08-01.md" not in strays

    def test_intent_graph_hierarchy_and_tasks(self, demo_root: Path):
        res = api.intent_graph("1-demo", root=demo_root, include_tasks=True, include_outline=True)
        assert res["exists"] is True
        assert res["canonical_space"] == "demo"
        assert res["node_count"] == 6
        assert "demo:starter-templates" in res["high_leverage_ids"]
        assert "Ship core CLI" in res["outline_markdown"]
        by_local = {n["local_id"]: n for n in res["nodes"]}
        assert by_local["ship-cli"]["task_count"] >= 1
        assert by_local["dev-tooling"]["task_count"] >= 1

    def test_sprint_status_classification_and_validation(self, demo_root: Path):
        res = api.sprint_status("1-demo", root=demo_root, fetch=False, check_prs=False, validate=True)
        assert res["total_sprints"] == 3
        assert res["running"] == ["2026-W50-demo"]
        assert res["expired"] == ["2025-W01-expired"]
        assert res["healthy"] is False
        assert any("2025-W01-expired" in p for p in res["health_problems"])
        assert any("2025-W02-badclosed#B1" in p for p in res["health_problems"])
        by_id = {s["sprint_id"]: s for s in res["sprints"]}
        assert by_id["2025-W02-badclosed"]["valid"] is False

    def test_sprint_sync_dry_run_then_apply_idempotent(self, demo_root: Path):
        next_actions = demo_root / "1-demo" / "org" / "next_actions.org"
        nightshift = demo_root / "1-demo" / "org" / "nightshift.org"
        before_text = next_actions.read_text(encoding="utf-8")

        dry = api.sprint_sync("1-demo", root=demo_root, apply=False, fetch=False)
        assert dry["mode"] == "dry_run"
        assert dry["selected_sprints"] == ["2026-W50-demo"]
        assert any(e["sprint_id"] == "2025-W01-expired" for e in dry["ignored_expired_sprints"])
        assert len(dry["created"]) == 1
        assert dry["created"][0]["id"] == "org-sprint-2026-w50-demo-b1"
        assert len(dry["refused"]) == 1 and "B2" in dry["refused"][0]
        assert any(u["id"] == "org-demo-old-ai" for u in dry["unqueued"])
        assert len(dry["queue_added"]) == 1
        # Dry run must not write anything
        assert next_actions.read_text(encoding="utf-8") == before_text
        assert not nightshift.exists()

        # Apply once
        applied = api.sprint_sync("1-demo", root=demo_root, apply=True, fetch=False)
        assert applied["mode"] == "applied"
        assert len(applied["created"]) == 1
        assert len(applied["queue_added"]) == 1
        assert nightshift.is_file()
        assert "org-sprint-2026-w50-demo-b1" in next_actions.read_text(encoding="utf-8")
        assert "org-sprint-2026-w50-demo-b1-q" in nightshift.read_text(encoding="utf-8")

        # Second apply is idempotent
        second = api.sprint_sync("1-demo", root=demo_root, apply=True, fetch=False)
        assert second["created"] == []
        assert second["updated"] == []
        assert second["queue_added"] == []
        assert second["unqueued"] == []

    def test_canvas_list_skips_worktree_and_reads_projects_org(self, demo_root: Path):
        res = api.canvas_list("1-demo", root=demo_root, include_projects_org=True)
        paths = [c["path"] for c in res["canvases"]]
        assert "1-demo/CANVAS.md" in paths
        assert "1-demo/1-tracks/dev/CANVAS.md" in paths
        assert "1-demo/2-projects/alpha/CANVAS.md" in paths
        assert "1-demo/1-tracks/dev/sprints/2026-W50-demo/canvas.md" in paths
        # Linked worktree canvas must be skipped
        assert "1-demo/2-projects/alpha-wt/CANVAS.md" not in paths

        alpha = next(c for c in res["canvases"] if c["path"] == "1-demo/2-projects/alpha/CANVAS.md")
        assert alpha["open_placeholders"] == 1
        assert len(alpha["linked_intents"]) == 1

        assert res["projects_org"]["exists"] is True
        assert res["projects_org"]["count"] == 1
        proj = res["projects_org"]["projects"][0]
        assert proj["id"] == "org-proj-cli-v1"
        assert proj["roadmap"] == "R-001"

    def test_cli_and_stdin_json_and_path_traversal(self, demo_root: Path):
        # CLI invocation
        proc = subprocess.run(
            [sys.executable, str(API_SCRIPT), "roadmap_summary", "--space", "1-demo", "--root", str(demo_root)],
            capture_output=True,
            text=True,
            check=True,
        )
        parsed = json.loads(proc.stdout)
        assert parsed["exists"] is True
        assert parsed["counts"]["total_items"] == 3

        # Stdin JSON invocation (the exact protocol tools/index.js uses, including -I -B)
        stdin_payload = json.dumps({"action": "canvas_list", "space": "1-demo", "root": str(demo_root)})
        proc2 = subprocess.run(
            [sys.executable, "-I", "-B", str(API_SCRIPT), "--stdin-json"],
            input=stdin_payload,
            capture_output=True,
            text=True,
            check=True,
        )
        envelope = json.loads(proc2.stdout)
        assert envelope["version"] == 1
        assert envelope["result"]["canvas_count"] == 4

        # Path traversal rejection (relative, absolute outside root, home ~, and cross-space file)
        with pytest.raises(ValueError, match="escapes data root"):
            api.roadmap_summary("../outside", root=demo_root)
        with pytest.raises(ValueError, match="escapes data root"):
            api.canvas_list("/tmp", root=demo_root)
        with pytest.raises(ValueError, match="escapes data root"):
            api.canvas_list("~", root=demo_root)
        with pytest.raises(ValueError, match="escapes target space"):
            api.roadmap_validate("1-demo", root=demo_root, file="../other/roadmap.yaml")


# ── Module Manifest & Surface Parity ─────────────────────────────────────────


def test_module_manifest_and_surface_parity():
    manifest = yaml.safe_load((MODULE_DIR / "module.yaml").read_text(encoding="utf-8"))
    assert manifest["manifest_version"] == 2
    assert manifest["name"] == "roadmap"
    assert manifest["version"] == "0.1.0"
    assert "core@>=1.0.0" in manifest["dependencies"]
    assert manifest["hooks"]["today"] == "commands/today-hook.md"

    # Every declared command file exists
    cmd_names = {c["name"] for c in manifest["provides"]["commands"]}
    assert {"roadmap-review", "sprint-plan", "intent-check", "today-hook"}.issubset(cmd_names)
    for name in cmd_names:
        assert (MODULE_DIR / "commands" / f"{name}.md").is_file()

    # Every declared tool exists in tools/index.js and roadmap_api.OPERATIONS
    tool_names = {t["name"] for t in manifest["provides"]["tools"]}
    expected_tools = {
        "roadmap_summary",
        "roadmap_validate",
        "roadmap_drift",
        "intent_graph",
        "sprint_status",
        "sprint_sync",
        "canvas_list",
    }
    assert tool_names == expected_tools
    assert api.OPERATIONS == expected_tools

    js_source = (MODULE_DIR / "tools" / "index.js").read_text(encoding="utf-8")
    js_names = set(re.findall(r"name:\s*'([a-z_]+)'", js_source))
    assert js_names == expected_tools
