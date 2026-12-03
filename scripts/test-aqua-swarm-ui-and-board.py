#!/usr/bin/env python3
"""100% silent regression suite for Companion /swarm Graph, Role Chip alignment & Board deduplication.

Covers:
1. Backend (`swarm_store.py`):
   - Single consolidated `@coordinator` kickoff brief (zero 1+N coordinator card spam)
   - Distinct role-specific default tasks when subtasks echo raw goal verbatim
   - Legacy persisted `swarm_state.json` kickoff brief consolidation (idempotent, preserves seq/timestamps/nextSeq/non-kickoff posts)
   - Accurate `delegates`/`feeds`/`verifies`/`reports` edge active/completed states & compact tier indices
2. Silent Offscreen QML Runtime (`AquaSwarmPane.qml` inside isolated `private_wayland`):
   - Boundary widths: 264px (min), 320px (default), 480px (wide)
   - Members role chips (`Researcher`, `Planner`, `Coder`, `Executor`, `Verifier`): zero clipping, zero overlap, zero label truncation, exact height 26px, symmetric horizontal centering, uniform widths at 320px (3+2) and 480px (5x1)
   - Layered vertical DAG Graph: compact occupied tiers, zero node overlap across 1/4/6/5-wide graphs, zero node label/title truncation, strict vertical tier ordering, HUD clearance, zoom/fit controls, selection inspector, malformed mock graph resilience
   - Board tab: single consolidated `#1 @coordinator` kickoff brief card
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
COMP_ROOT = Path(os.environ["ALIS_COMPANION_SOURCE"]).resolve() if os.environ.get("ALIS_COMPANION_SOURCE") else ROOT
AQUA_DIR = COMP_ROOT / "scripts" / "aqua"
if str(AQUA_DIR) not in sys.path:
    sys.path.insert(0, str(AQUA_DIR))

import swarm_store  # noqa: E402


def _find_alis_root() -> Path | None:
    if (ROOT / "services" / "AlisCompanion.qml").is_file():
        return ROOT
    for candidate in (
        Path(os.environ.get("ALIS_ROOT", "")) if os.environ.get("ALIS_ROOT") else None,
        COMP_ROOT.parent / "Alis",
    ):
        if candidate and (candidate / "services" / "AlisCompanion.qml").is_file():
            return candidate.resolve()
    return None


def test_backend_board_consolidation_legacy_migration_and_graph() -> None:
    with tempfile.TemporaryDirectory(prefix="swarm-store-unit-") as td:
        tmp = Path(td)
        with patch.dict(os.environ, {"XDG_STATE_HOME": str(tmp / "state")}):
            # 1. Fresh mission with identical subtask strings -> distinct role tasks + SINGLE kickoff coordinator post
            st = swarm_store.start_swarm_mission(
                "Audit shell health",
                [
                    {"role": "researcher", "task": "Audit shell health"},
                    {"role": "planner", "task": "Audit shell health"},
                ],
                model="qwen3.6-35b-a3b-mtp",
                execution_mode="serial",
                now_ms=10000,
                emit=False,
            )
            assert len(st["members"]) == 4, f"Expected coordinator + 3 workers, got {len(st['members'])}"
            assert len(st["board"]) == 1, f"Expected 1 consolidated kickoff brief, got {len(st['board'])}: {st['board']}"
            kickoff = st["board"][0]
            assert kickoff["sender"] == "coordinator" and kickoff["kind"] == "brief"
            assert kickoff["seq"] == 1
            asgns = kickoff.get("assignments") or []
            assert len(asgns) == 3, f"Expected 3 structured assignments, got {asgns}"
            tasks = [a["task"] for a in asgns]
            assert len(set(tasks)) == 3, f"Role briefs should be distinct, got duplicate tasks: {tasks}"
            assert "**" not in kickoff["text"] and "`" not in kickoff["text"], f"Raw markdown leaked: {kickoff['text']}"

            # Compact tiers: layers [0, 1, 3] -> tiers [0, 1, 2], tierCount == 3
            nodes_by_id = {n["id"]: n for n in st["graph"]["nodes"]}
            assert nodes_by_id["coordinator"]["tier"] == 0
            assert nodes_by_id["researcher-1"]["tier"] == 1
            assert nodes_by_id["planner-1"]["tier"] == 1
            assert nodes_by_id["verifier-1"]["tier"] == 2
            assert nodes_by_id["verifier-1"]["tierCount"] == 3

            # Live edge transitions: working -> completed
            st = swarm_store.mark_worker_working(st, "researcher-1", now_ms=11000, emit=False)
            edges_by_id = {e["id"]: e for e in st["graph"]["edges"]}
            assert edges_by_id["coordinator->researcher-1"]["active"] is True
            assert edges_by_id["coordinator->planner-1"]["active"] is False

            st = swarm_store.record_worker_completion(
                st,
                "researcher-1",
                {"summary": "Indexed 180 files cleanly.", "toolCount": 2, "elapsedMs": 850},
                now_ms=12000,
                emit=False,
            )
            assert len(st["board"]) == 2
            edges_by_id = {e["id"]: e for e in st["graph"]["edges"]}
            assert edges_by_id["coordinator->researcher-1"]["completed"] is True
            assert edges_by_id["coordinator->researcher-1"]["active"] is False

            st = swarm_store.record_worker_completion(
                st,
                "planner-1",
                {"summary": "Plan ready.", "toolCount": 1, "elapsedMs": 620},
                now_ms=13000,
                emit=False,
            )
            st = swarm_store.mark_worker_working(st, "verifier-1", now_ms=14000, emit=False)
            edges_by_id = {e["id"]: e for e in st["graph"]["edges"]}
            assert edges_by_id["researcher-1->verifier-1"]["active"] is True
            assert edges_by_id["planner-1->verifier-1"]["active"] is True
            assert edges_by_id["verifier-1->coordinator"]["active"] is True

            st = swarm_store.record_worker_completion(
                st,
                "verifier-1",
                {"summary": "Checks passed.", "role": "verifier", "toolCount": 1, "elapsedMs": 410},
                now_ms=15000,
                emit=False,
            )
            st = swarm_store.finish_swarm_mission(st, "Shell health verified.", now_ms=16000, emit=False)
            assert len(st["board"]) == 5  # 1 brief + 3 workers + 1 synthesis
            coord_posts = [b for b in st["board"] if b["sender"] == "coordinator"]
            assert len(coord_posts) == 2 and [p["kind"] for p in coord_posts] == ["brief", "synthesis"]
            for edge in st["graph"]["edges"]:
                assert edge["completed"] is True and edge["active"] is False, f"Expected completed edge: {edge}"

            # 2. Custom distinct subtasks are preserved verbatim
            custom = swarm_store.start_swarm_mission(
                "Optimize shaders",
                [
                    {"role": "researcher", "task": "Inspect QSB shader cache"},
                    {"role": "coder", "task": "Rewrite uniform buffer packing"},
                ],
                execution_mode="parallel",
                now_ms=20000,
                emit=False,
            )
            c_asgns = {a["id"]: a["task"] for a in custom["board"][0]["assignments"]}
            assert c_asgns["researcher-1"] == "Inspect QSB shader cache"
            assert c_asgns["coder-1"] == "Rewrite uniform buffer packing"
            assert "parallel layer execution" in custom["board"][0]["text"]

            # 3. Legacy persisted swarm_state.json migration (Rule 9) — idempotent & lossless
            legacy_file = swarm_store._state_file()
            legacy_payload = {
                "schemaVersion": 1,
                "swarmId": "swarm_legacy01",
                "title": "Audit shell health",
                "goal": "Audit shell health",
                "status": "completed",
                "model": "qwen3.6-35b-a3b-mtp",
                "createdMs": 1700000001000,
                "updatedMs": 1700000009000,
                "nextSeq": 11,
                "members": [
                    swarm_store._make_member("coordinator", "coordinator", status="done"),
                    swarm_store._make_member("researcher-1", "researcher", status="done"),
                    swarm_store._make_member("planner-1", "planner", status="done"),
                    swarm_store._make_member("verifier-1", "verifier", status="error"),
                ],
                "board": [
                    {
                        "seq": 1,
                        "sender": "coordinator",
                        "senderTitle": "Swarm Coordinator",
                        "role": "coordinator",
                        "kind": "brief",
                        "mentions": ["all", "researcher-1", "planner-1", "verifier-1"],
                        "text": "@all Mission started: **Audit shell health**\nPinned model: `qwen3.6-35b-a3b-mtp` (sequential VRAM-safe execution across 3 workers).",
                        "timestampMs": 1700000001000,
                    },
                    {
                        "seq": 2,
                        "sender": "coordinator",
                        "senderTitle": "Swarm Coordinator",
                        "role": "coordinator",
                        "kind": "brief",
                        "mentions": ["researcher-1"],
                        "text": "@researcher-1 [Discovery Researcher] Assignment: Audit shell health",
                        "timestampMs": 1700000001000,
                    },
                    {
                        "seq": 3,
                        "sender": "coordinator",
                        "senderTitle": "Swarm Coordinator",
                        "role": "coordinator",
                        "kind": "brief",
                        "mentions": ["planner-1"],
                        "text": "@planner-1 [Architecture Planner] Assignment: Audit shell health",
                        "timestampMs": 1700000001000,
                    },
                    {
                        "seq": 4,
                        "sender": "coordinator",
                        "senderTitle": "Swarm Coordinator",
                        "role": "coordinator",
                        "kind": "brief",
                        "mentions": ["verifier-1"],
                        "text": "@verifier-1 [Quality Verifier] Assignment: Audit worker outputs",
                        "timestampMs": 1700000001000,
                    },
                    {
                        "seq": 5,
                        "sender": "researcher-1",
                        "senderTitle": "Discovery Researcher",
                        "role": "researcher",
                        "kind": "finding",
                        "mentions": ["coordinator"],
                        "text": "@coordinator Found 180 files.",
                        "timestampMs": 1700000003000,
                    },
                    {
                        "seq": 8,
                        "sender": "coordinator",
                        "senderTitle": "Swarm Coordinator",
                        "role": "coordinator",
                        "kind": "synthesis",
                        "mentions": ["all"],
                        "text": "@all **Synthesis (completed)**: Done.",
                        "timestampMs": 1700000007000,
                    },
                    {
                        "seq": 9,
                        "sender": "coordinator",
                        "senderTitle": "Swarm Coordinator",
                        "role": "coordinator",
                        "kind": "brief",
                        "mentions": ["coder-1"],
                        "text": "@coder-1 [Code Implementer] Joined swarm. Brief: Follow up",
                        "timestampMs": 1700000008000,
                    },
                    {
                        "seq": 10,
                        "sender": "user",
                        "senderTitle": "Owner",
                        "role": "user",
                        "kind": "user",
                        "mentions": ["coder-1"],
                        "text": "@coder-1 Please patch config",
                        "timestampMs": 1700000009000,
                    },
                ],
            }
            legacy_file.write_text(json.dumps(legacy_payload), encoding="utf-8")
            loaded_1 = swarm_store.load_state(1700000010000)
            assert len(loaded_1["board"]) == 5, f"Expected 5 posts after folding #2..#4 into #1, got {loaded_1['board']}"
            assert [p["seq"] for p in loaded_1["board"]] == [1, 5, 8, 9, 10]
            assert loaded_1["nextSeq"] == 11, f"nextSeq must not regress: {loaded_1['nextSeq']}"
            assert loaded_1["board"][0]["timestampMs"] == 1700000001000
            assert len(loaded_1["board"][0]["assignments"]) == 3
            assert [a["id"] for a in loaded_1["board"][0]["assignments"]] == ["researcher-1", "planner-1", "verifier-1"]
            assert any(m["id"] == "verifier-1" and m["status"] == "error" for m in loaded_1["members"])

            # Idempotent save + reload
            swarm_store.save_state(loaded_1, emit=False, now_ms=1700000011000)
            loaded_2 = swarm_store.load_state(1700000012000)
            assert loaded_2["board"] == loaded_1["board"]
            assert loaded_2["nextSeq"] == 11

            # 4. Multiline legacy goal preserves full goal text & pinned model cleanly
            multiline_legacy = {
                "schemaVersion": 1,
                "swarmId": "swarm_legacy_ml",
                "title": "Line one",
                "goal": "Line one\nLine two detail",
                "status": "completed",
                "model": "qwen3.6-35b-a3b-mtp",
                "nextSeq": 4,
                "members": [
                    swarm_store._make_member("coordinator", "coordinator", status="done"),
                    swarm_store._make_member("researcher-1", "researcher", status="done"),
                ],
                "board": [
                    {
                        "seq": 1,
                        "sender": "coordinator",
                        "senderTitle": "Swarm Coordinator",
                        "role": "coordinator",
                        "kind": "brief",
                        "mentions": ["all", "researcher-1"],
                        "text": "@all Mission started: **Line one\nLine two detail**\nPinned model: `qwen3.6-35b-a3b-mtp` (parallel execution across 1 worker).",
                        "timestampMs": 1700000020000,
                    },
                    {
                        "seq": 2,
                        "sender": "coordinator",
                        "senderTitle": "Swarm Coordinator",
                        "role": "coordinator",
                        "kind": "brief",
                        "mentions": ["researcher-1"],
                        "text": "@researcher-1 [Discovery Researcher] Assignment: Inspect both lines",
                        "timestampMs": 1700000020000,
                    },
                ],
            }
            legacy_file.write_text(json.dumps(multiline_legacy), encoding="utf-8")
            loaded_ml = swarm_store.load_state(1700000025000)
            assert len(loaded_ml["board"]) == 1
            ml_text = loaded_ml["board"][0]["text"]
            assert "Line one Line two detail" in ml_text, f"Multiline goal lost: {ml_text}"
            assert "qwen3.6-35b-a3b-mtp" in ml_text, f"Pinned model lost on multiline goal: {ml_text}"
            assert "parallel layer execution" in ml_text, f"Execution mode lost: {ml_text}"
            assert "**" not in ml_text and "`" not in ml_text, f"Dangling markdown: {ml_text}"


def test_qml_swarm_layout_and_graph_offscreen(dump_dir: Path | None = None) -> None:
    if not shutil.which("qs"):
        print("SKIP: qs unavailable")
        return
    alis_root = _find_alis_root()
    if alis_root is None:
        print("SKIP: Alis host root unavailable")
        return

    dump_dir_js = json.dumps(str(dump_dir.resolve())) if dump_dir else '""'

    qml_code = r'''
import QtQuick
import QtQuick.Controls
import QtTest
import Quickshell
import qs
import qs.modules.common
import qs.services
import "optional/alis-companion/services" as CompSvc
import "optional/alis-companion/modules/abyss/companion" as CompMod

ShellRoot {
    id: root
    Component.onCompleted: Quickshell.watchFiles = false
    property string dumpDir: __DUMP_DIR__

    function fail(msg) {
        throw new Error(msg);
    }
    function findObj(node, name) {
        if (!node) return null;
        if (node.objectName === name) return node;
        const kids = node.children ?? node.data ?? [];
        for (let i = 0; i < kids.length; ++i) {
            const hit = findObj(kids[i], name);
            if (hit) return hit;
        }
        return null;
    }
    function rectOverlaps(a, b, tol) {
        return a.x < b.x + b.w - tol && a.x + a.w > b.x + tol
            && a.y < b.y + b.h - tol && a.y + a.h > b.y + tol;
    }

    FloatingWindow {
        id: win
        visible: true
        implicitWidth: 520
        implicitHeight: 560
        color: "#16110f"

        CompMod.AquaSwarmPane {
            id: pane
            x: 10
            y: 10
            width: 320
            height: 520
        }

        TestCase {
            id: tc
            when: false
            optional: true

            function snap(name) {
                if (!root.dumpDir) return;
                wait(40);
                pane.grabToImage(res => {
                    res.saveToFile(root.dumpDir + "/" + name + ".png");
                });
                wait(80);
            }

            function buildFourNodeState() {
                return {
                    schemaVersion: 1,
                    swarmId: "swarm_four_01",
                    title: "Audit shell health",
                    goal: "Audit shell health",
                    status: "running",
                    model: "qwen3.6-35b-a3b-mtp",
                    members: [
                        { id: "coordinator", name: "coordinator", role: "coordinator", title: "Swarm Coordinator", icon: "hub", layer: 0, readOnly: true, status: "waiting", model: "qwen3.6-35b-a3b-mtp", task: "Coordinate swarm mission", summary: "Waiting on @researcher-1...", toolCount: 0, elapsedMs: 0 },
                        { id: "researcher-1", name: "researcher-1", role: "researcher", title: "Discovery Researcher", icon: "travel_explore", layer: 1, readOnly: true, status: "working", model: "qwen3.6-35b-a3b-mtp", task: "Inspect context, files, and diagnostics for: Audit shell health", summary: "Executing assigned brief...", toolCount: 2, elapsedMs: 920 },
                        { id: "planner-1", name: "planner-1", role: "planner", title: "Architecture Planner", icon: "architecture", layer: 1, readOnly: true, status: "waiting", model: "qwen3.6-35b-a3b-mtp", task: "Design execution steps and trade-offs for: Audit shell health", summary: "Queued on shared board", toolCount: 0, elapsedMs: 0 },
                        { id: "verifier-1", name: "verifier-1", role: "verifier", title: "Quality Verifier", icon: "verified", layer: 3, readOnly: true, status: "waiting", model: "qwen3.6-35b-a3b-mtp", task: "Audit worker outputs, regressions, and completion criteria for: Audit shell health", summary: "Queued on shared board", toolCount: 0, elapsedMs: 0 }
                    ],
                    board: [
                        {
                            seq: 1,
                            sender: "coordinator",
                            senderTitle: "Swarm Coordinator",
                            role: "coordinator",
                            kind: "brief",
                            mentions: ["all", "researcher-1", "planner-1", "verifier-1"],
                            assignments: [
                                { id: "researcher-1", role: "researcher", title: "Discovery Researcher", icon: "travel_explore", task: "Inspect context, files, and diagnostics for: Audit shell health" },
                                { id: "planner-1", role: "planner", title: "Architecture Planner", icon: "architecture", task: "Design execution steps and trade-offs for: Audit shell health" },
                                { id: "verifier-1", role: "verifier", title: "Quality Verifier", icon: "verified", task: "Audit worker outputs, regressions, and completion criteria" }
                            ],
                            text: "Mission: Audit shell health\nModel: qwen3.6-35b-a3b-mtp · 3 workers (sequential VRAM-safe execution)\nAssignments:\n• @researcher-1 (Discovery Researcher): Inspect context, files, and diagnostics\n• @planner-1 (Architecture Planner): Design execution steps\n• @verifier-1 (Quality Verifier): Audit worker outputs"
                        },
                        {
                            seq: 2,
                            sender: "researcher-1",
                            senderTitle: "Discovery Researcher",
                            role: "researcher",
                            kind: "finding",
                            mentions: ["coordinator"],
                            text: "@coordinator [Researcher 1/3] Workspace Alis-Companion context: 180 files indexed."
                        }
                    ],
                    graph: {
                        nodes: [
                            { id: "coordinator", label: "coordinator", role: "coordinator", title: "Swarm Coordinator", icon: "hub", layer: 0, slot: 0, layerCount: 1, status: "waiting", readOnly: true, task: "Coordinate swarm mission", summary: "Waiting on @researcher-1...", toolCount: 0, elapsedMs: 0 },
                            { id: "researcher-1", label: "researcher-1", role: "researcher", title: "Discovery Researcher", icon: "travel_explore", layer: 1, slot: 0, layerCount: 2, status: "working", readOnly: true, task: "Inspect context", summary: "Executing assigned brief...", toolCount: 2, elapsedMs: 920 },
                            { id: "planner-1", label: "planner-1", role: "planner", title: "Architecture Planner", icon: "architecture", layer: 1, slot: 1, layerCount: 2, status: "waiting", readOnly: true, task: "Design execution steps", summary: "Queued on shared board", toolCount: 0, elapsedMs: 0 },
                            { id: "verifier-1", label: "verifier-1", role: "verifier", title: "Quality Verifier", icon: "verified", layer: 3, slot: 0, layerCount: 1, status: "waiting", readOnly: true, task: "Audit worker outputs", summary: "Queued on shared board", toolCount: 0, elapsedMs: 0 }
                        ],
                        edges: [
                            { id: "coordinator->researcher-1", from: "coordinator", to: "researcher-1", kind: "delegates", label: "brief", active: true, completed: false },
                            { id: "coordinator->planner-1", from: "coordinator", to: "planner-1", kind: "delegates", label: "brief", active: false, completed: false },
                            { id: "researcher-1->verifier-1", from: "researcher-1", to: "verifier-1", kind: "verifies", label: "verify", active: false, completed: false },
                            { id: "planner-1->verifier-1", from: "planner-1", to: "verifier-1", kind: "verifies", label: "verify", active: false, completed: false },
                            { id: "verifier-1->coordinator", from: "verifier-1", to: "coordinator", kind: "reports", label: "report", active: false, completed: false }
                        ]
                    }
                };
            }

            function buildSixNodeState() {
                return {
                    schemaVersion: 1,
                    swarmId: "swarm_six_01",
                    title: "Full 4-tier pipeline",
                    goal: "Full 4-tier pipeline",
                    status: "running",
                    model: "gpt-4o",
                    members: [
                        { id: "coordinator", role: "coordinator", title: "Swarm Coordinator", icon: "hub", layer: 0, readOnly: true, status: "waiting" },
                        { id: "researcher-1", role: "researcher", title: "Discovery Researcher", icon: "travel_explore", layer: 1, readOnly: true, status: "done" },
                        { id: "planner-1", role: "planner", title: "Architecture Planner", icon: "architecture", layer: 1, readOnly: true, status: "done" },
                        { id: "coder-1", role: "coder", title: "Code Implementer", icon: "code", layer: 2, readOnly: false, status: "working" },
                        { id: "executor-1", role: "executor", title: "Desktop Executor", icon: "terminal", layer: 2, readOnly: false, status: "waiting" },
                        { id: "verifier-1", role: "verifier", title: "Quality Verifier", icon: "verified", layer: 3, readOnly: true, status: "waiting" }
                    ],
                    board: [],
                    graph: {
                        nodes: [
                            { id: "coordinator", label: "coordinator", role: "coordinator", title: "Swarm Coordinator", icon: "hub", layer: 0, slot: 0, layerCount: 1, status: "waiting", readOnly: true },
                            { id: "researcher-1", label: "researcher-1", role: "researcher", title: "Discovery Researcher", icon: "travel_explore", layer: 1, slot: 0, layerCount: 2, status: "done", readOnly: true },
                            { id: "planner-1", label: "planner-1", role: "planner", title: "Architecture Planner", icon: "architecture", layer: 1, slot: 1, layerCount: 2, status: "done", readOnly: true },
                            { id: "coder-1", label: "coder-1", role: "coder", title: "Code Implementer", icon: "code", layer: 2, slot: 0, layerCount: 2, status: "working", readOnly: false },
                            { id: "executor-1", label: "executor-1", role: "executor", title: "Desktop Executor", icon: "terminal", layer: 2, slot: 1, layerCount: 2, status: "waiting", readOnly: false },
                            { id: "verifier-1", label: "verifier-1", role: "verifier", title: "Quality Verifier", icon: "verified", layer: 3, slot: 0, layerCount: 1, status: "waiting", readOnly: true }
                        ],
                        edges: [
                            { id: "coordinator->researcher-1", from: "coordinator", to: "researcher-1", kind: "delegates", label: "brief", active: false, completed: true },
                            { id: "coordinator->planner-1", from: "coordinator", to: "planner-1", kind: "delegates", label: "brief", active: false, completed: true },
                            { id: "researcher-1->coder-1", from: "researcher-1", to: "coder-1", kind: "feeds", label: "context", active: true, completed: false },
                            { id: "planner-1->coder-1", from: "planner-1", to: "coder-1", kind: "feeds", label: "context", active: true, completed: false },
                            { id: "researcher-1->executor-1", from: "researcher-1", to: "executor-1", kind: "feeds", label: "context", active: false, completed: false },
                            { id: "planner-1->executor-1", from: "planner-1", to: "executor-1", kind: "feeds", label: "context", active: false, completed: false },
                            { id: "coder-1->verifier-1", from: "coder-1", to: "verifier-1", kind: "verifies", label: "verify", active: false, completed: false },
                            { id: "executor-1->verifier-1", from: "executor-1", to: "verifier-1", kind: "verifies", label: "verify", active: false, completed: false },
                            { id: "verifier-1->coordinator", from: "verifier-1", to: "coordinator", kind: "reports", label: "report", active: false, completed: false }
                        ]
                    }
                };
            }

            function buildWideLayerState() {
                return {
                    schemaVersion: 1,
                    swarmId: "swarm_wide_01",
                    title: "Wide Layer Test",
                    goal: "Wide Layer Test",
                    status: "running",
                    members: [],
                    board: [],
                    graph: {
                        nodes: [
                            { id: "coordinator", label: "coordinator", role: "coordinator", title: "Swarm Coordinator", icon: "hub", layer: 0, slot: 0, status: "waiting", readOnly: true },
                            { id: "researcher-1", label: "researcher-1", role: "researcher", title: "Discovery Researcher", icon: "travel_explore", layer: 1, slot: 0, status: "working", readOnly: true },
                            { id: "researcher-2", label: "researcher-2", role: "researcher", title: "Discovery Researcher", icon: "travel_explore", layer: 1, slot: 1, status: "waiting", readOnly: true },
                            { id: "planner-1", label: "planner-1", role: "planner", title: "Architecture Planner", icon: "architecture", layer: 1, slot: 2, status: "waiting", readOnly: true },
                            { id: "planner-2", label: "planner-2", role: "planner", title: "Architecture Planner", icon: "architecture", layer: 1, slot: 3, status: "waiting", readOnly: true }
                        ],
                        edges: [
                            { id: "coordinator->researcher-1", from: "coordinator", to: "researcher-1", kind: "delegates", label: "brief", active: true, completed: false },
                            { id: "coordinator->researcher-2", from: "coordinator", to: "researcher-2", kind: "delegates", label: "brief", active: false, completed: false },
                            { id: "coordinator->planner-1", from: "coordinator", to: "planner-1", kind: "delegates", label: "brief", active: false, completed: false },
                            { id: "coordinator->planner-2", from: "coordinator", to: "planner-2", kind: "delegates", label: "brief", active: false, completed: false }
                        ]
                    }
                };
            }

            function checkRoleChipsAtWidth(w) {
                pane.width = w;
                pane.activeSubTab = "members";
                wait(40);
                const sel = root.findObj(pane, "aquaSwarmRoleSelector");
                if (!sel || !sel.visible) root.fail("Role selector missing at width " + w);
                const keys = ["researcher", "planner", "coder", "executor", "verifier"];
                const rects = [];
                for (const k of keys) {
                    const chip = root.findObj(sel, "aquaSwarmRoleChip-" + k);
                    const lbl = root.findObj(sel, "aquaSwarmRoleChipLabel-" + k);
                    if (!chip || !chip.visible) root.fail("Missing role chip " + k + " at w=" + w);
                    if (!lbl) root.fail("Missing role label " + k + " at w=" + w);
                    if (Math.abs(chip.height - 26) > 0.5) root.fail("Role chip " + k + " height mismatch at w=" + w + ": " + chip.height);
                    if (lbl.truncated) root.fail("Role chip label '" + k + "' truncated at w=" + w + " (chipW=" + chip.width + ", lblW=" + lbl.width + ", imp=" + lbl.implicitWidth + ")");
                    const pt = chip.mapToItem(sel, 0, 0);
                    if (pt.x < -0.5 || pt.x + chip.width > sel.width + 0.5)
                        root.fail("Role chip " + k + " clipped horizontally at w=" + w + ": x=" + pt.x + ", cw=" + chip.width + ", selW=" + sel.width);
                    rects.push({ key: k, x: pt.x, y: pt.y, w: chip.width, h: chip.height });
                }
                // Zero pairwise overlap
                for (let i = 0; i < rects.length; ++i) {
                    for (let j = i + 1; j < rects.length; ++j) {
                        if (root.rectOverlaps(rects[i], rects[j], 0.5))
                            root.fail("Role chips overlapped at w=" + w + ": " + JSON.stringify([rects[i], rects[j]]));
                    }
                }
                // Verify symmetric alignment
                const isSingleRow = Math.abs(rects[4].y - rects[0].y) < 1.0;
                if (w >= 480 && !isSingleRow)
                    root.fail("Expected single row at wide w=" + w + ": " + JSON.stringify(rects));
                if (w <= 440 && isSingleRow)
                    root.fail("Expected 3+2 two-row layout at w=" + w + ": " + JSON.stringify(rects));
                if (isSingleRow) {
                    const y0 = rects[0].y;
                    const w0 = rects[0].w;
                    for (const r of rects) {
                        if (Math.abs(r.y - y0) > 0.5) root.fail("Expected single row at w=" + w + ": " + JSON.stringify(rects));
                        if (Math.abs(r.w - w0) > 1.0) root.fail("Expected uniform chip width at w=" + w + ": " + JSON.stringify(rects));
                    }
                    const leftM = rects[0].x;
                    const rightM = sel.width - (rects[4].x + rects[4].w);
                    if (Math.abs(leftM - rightM) > 2.5)
                        root.fail("Single role row not centered at w=" + w + ": left=" + leftM + ", right=" + rightM);
                } else {
                    // 2 symmetric centered rows (3 + 2), uniform widths down to 264px
                    const row1 = rects.slice(0, 3);
                    const row2 = rects.slice(3);
                    const r1Left = row1[0].x;
                    const r1Right = sel.width - (row1[2].x + row1[2].w);
                    if (Math.abs(r1Left - r1Right) > 2.5)
                        root.fail("Top role row not centered at w=" + w + ": left=" + r1Left + ", right=" + r1Right);
                    const r2Left = row2[0].x;
                    const r2Right = sel.width - (row2[1].x + row2[1].w);
                    if (Math.abs(r2Left - r2Right) > 2.5)
                        root.fail("Bottom role row not centered at w=" + w + ": left=" + r2Left + ", right=" + r2Right);
                    const w0 = rects[0].w;
                    for (const r of rects) {
                        if (Math.abs(r.w - w0) > 1.0)
                            root.fail("Expected uniform 3+2 chip widths at w=" + w + ": " + JSON.stringify(rects));
                    }
                }
            }

            function checkGraphGeometry(expectedIds, w, labelTag) {
                pane.width = w;
                pane.activeSubTab = "graph";
                pane.resetGraphView();
                wait(40);
                const stage = root.findObj(pane, "aquaSwarmGraphStage");
                if (!stage || !stage.visible) root.fail("Graph stage missing for " + labelTag);
                if (isNaN(pane.graphScale) || pane.graphScale <= 0) root.fail("Invalid graphScale for " + labelTag);
                const mapped = {};
                const list = [];
                for (const nid of expectedIds) {
                    const card = root.findObj(stage, "aquaSwarmGraphNode-" + nid);
                    if (!card || !card.visible) root.fail("Missing graph node " + nid + " in " + labelTag);
                    const tl = card.mapToItem(stage, 0, 0);
                    const br = card.mapToItem(stage, card.width, card.height);
                    const box = { id: nid, x: tl.x, y: tl.y, w: br.x - tl.x, h: br.y - tl.y };
                    if (isNaN(box.x) || isNaN(box.y) || box.w <= 10 || box.h <= 10)
                        root.fail("Degenerate node box " + nid + " in " + labelTag + ": " + JSON.stringify(box));
                    if (box.x < -1 || box.x + box.w > stage.width + 1 || box.y < pane.graphHudTop - 2 || box.y + box.h > stage.height + 1)
                        root.fail("Node " + nid + " out of stage/HUD bounds in " + labelTag + " (w=" + w + "): " + JSON.stringify(box) + " stage=" + stage.width + "x" + stage.height);
                    const idLbl = root.findObj(card, "aquaSwarmGraphNodeLabel-" + nid);
                    const titleLbl = root.findObj(card, "aquaSwarmGraphNodeTitle-" + nid);
                    if (idLbl && idLbl.truncated)
                        root.fail("Node ID label '" + nid + "' truncated in " + labelTag + " at w=" + w);
                    if (titleLbl && titleLbl.truncated)
                        root.fail("Node title '" + titleLbl.text + "' truncated for " + nid + " in " + labelTag + " at w=" + w);
                    mapped[nid] = box;
                    list.push(box);
                }
                for (let i = 0; i < list.length; ++i) {
                    for (let j = i + 1; j < list.length; ++j) {
                        if (root.rectOverlaps(list[i], list[j], 0.5))
                            root.fail("Graph nodes overlapped in " + labelTag + " at w=" + w + ": " + JSON.stringify([list[i], list[j]]));
                    }
                }
                return mapped;
            }

            function runChecks() {
                try {
                    tryCompare(Config, "ready", true, 5000);
                    CompSvc.AquaMind.swarmState = buildFourNodeState();
                    wait(40);

                    // 1. Board tab check
                    pane.width = 320;
                    pane.activeSubTab = "board";
                    wait(40);
                    if (!root.findObj(pane, "aquaSwarmBoardPost-1") || !root.findObj(pane, "aquaSwarmBoardPost-2"))
                        root.fail("Expected consolidated board posts #1 and #2");
                    if (root.findObj(pane, "aquaSwarmBoardPost-3"))
                        root.fail("Unexpected extra duplicate coordinator post #3");
                    snap("board-320");

                    // 2. Members tab role chip alignment across min/breakpoint/default/wide widths
                    for (const rw of [264, 294, 320, 468, 480]) {
                        checkRoleChipsAtWidth(rw);
                        if (rw === 264 || rw === 320 || rw === 480)
                            snap("members-" + rw);
                    }

                    // Clicking planner chip updates newMemberRole
                    const plannerChip = root.findObj(pane, "aquaSwarmRoleChip-planner");
                    plannerChip.clicked();
                    wait(20);
                    if (pane.newMemberRole !== "planner")
                        root.fail("Clicking planner role chip did not set newMemberRole='planner'");

                    // 3. Graph tab 4-node standard swarm at 264, 320, 480
                    const ids4 = ["coordinator", "researcher-1", "planner-1", "verifier-1"];
                    for (const gw of [264, 320, 480]) {
                        const boxes = checkGraphGeometry(ids4, gw, "four-node");
                        if (pane.graphLayout.tiers.length !== 3)
                            root.fail("Expected 3 compact occupied tiers for [0,1,3], got " + pane.graphLayout.tiers.length);
                        if (!(boxes["coordinator"].y + boxes["coordinator"].h < boxes["researcher-1"].y))
                            root.fail("Expected vertical tier order coordinator -> researcher-1 at w=" + gw);
                        if (!(boxes["researcher-1"].y + boxes["researcher-1"].h < boxes["verifier-1"].y))
                            root.fail("Expected vertical tier order researcher-1 -> verifier-1 at w=" + gw);
                        if (gw === 320) snap("graph-4node-320");
                        if (gw === 264) snap("graph-4node-264");
                    }

                    // Zoom & Fit buttons + Node selection + Inspector boundary check at 264px and 320px
                    pane.width = 320;
                    pane.resetGraphView();
                    wait(20);
                    const baseScale = pane.graphScale;
                    root.findObj(pane, "aquaSwarmGraphZoomInBtn").clicked();
                    wait(20);
                    if (!(pane.graphScale > baseScale))
                        root.fail("Zoom in button did not increase graphScale");
                    root.findObj(pane, "aquaSwarmGraphZoomOutBtn").clicked();
                    root.findObj(pane, "aquaSwarmGraphZoomOutBtn").clicked();
                    wait(20);
                    if (!(pane.graphScale < baseScale))
                        root.fail("Zoom out button did not decrease graphScale");
                    root.findObj(pane, "aquaSwarmGraphFitBtn").clicked();
                    wait(20);
                    if (Math.abs(pane.graphScale - baseScale) > 0.01)
                        root.fail("Fit button did not restore graphFitScale");

                    pane.selectedNodeId = "researcher-1";
                    for (const iw of [264, 320]) {
                        pane.width = iw;
                        wait(30);
                        const insp = root.findObj(pane, "aquaSwarmGraphInspector");
                        const retryBtn = root.findObj(pane, "aquaSwarmRetryNodeButton");
                        const msgBtn = root.findObj(pane, "aquaSwarmMessageNodeButton");
                        if (!retryBtn || !retryBtn.visible || !msgBtn || !msgBtn.visible)
                            root.fail("Retry/@Message buttons missing at w=" + iw);
                        const rpt = retryBtn.mapToItem(insp, retryBtn.width, 0);
                        const mpt = msgBtn.mapToItem(insp, msgBtn.width, 0);
                        if (rpt.x > insp.width - 1 || mpt.x > insp.width - 1)
                            root.fail("Inspector action buttons overflowed at w=" + iw + ": retryR=" + rpt.x + ", msgR=" + mpt.x + ", inspW=" + insp.width);
                    }

                    // Bounded pan (cannot drag off-screen) + drag starting on a node pans cleanly
                    pane.width = 320;
                    pane.resetGraphView();
                    wait(20);
                    const stage = root.findObj(pane, "aquaSwarmGraphStage");
                    const coordCard = root.findObj(stage, "aquaSwarmGraphNode-coordinator");
                    tc.mouseDrag(stage, 30, 80, 600, 600);
                    wait(25);
                    const tlPanned = coordCard.mapToItem(stage, 0, 0);
                    if (tlPanned.x > stage.width - 10 || tlPanned.y > stage.height - 10)
                        root.fail("Unbounded pan pushed graph off-screen: " + JSON.stringify(tlPanned));

                    pane.resetGraphView();
                    pane.userZoom = 1.6;
                    wait(25);
                    const panBefore = pane.userPanX;
                    const cCenter = coordCard.mapToItem(stage, coordCard.width * 0.5, coordCard.height * 0.5);
                    tc.mouseDrag(stage, cCenter.x, cCenter.y, 48, 24);
                    wait(25);
                    if (Math.abs(pane.userPanX - panBefore) < 10)
                        root.fail("Drag starting over a graph node card did not pan the viewport");
                    pane.resetGraphView();

                    // 4. Full 6-node 4-tier pipeline at 320px & 264px
                    CompSvc.AquaMind.swarmState = buildSixNodeState();
                    wait(40);
                    checkGraphGeometry(["coordinator", "researcher-1", "planner-1", "coder-1", "executor-1", "verifier-1"], 320, "six-node");
                    snap("graph-6node-320");
                    checkGraphGeometry(["coordinator", "researcher-1", "planner-1", "coder-1", "executor-1", "verifier-1"], 264, "six-node");

                    // 5. Wide 5-terminal return-bus graph -> usesBottomReturnBus + bounded right lane + zero clipping
                    CompSvc.AquaMind.swarmState = {
                        schemaVersion: 1,
                        swarmId: "swarm_five_term",
                        title: "Five Terminal",
                        goal: "Five Terminal",
                        status: "running",
                        members: [],
                        board: [],
                        graph: {
                            nodes: [
                                { id: "coordinator", label: "coordinator", role: "coordinator", title: "Swarm Coordinator", icon: "hub", layer: 0, slot: 0, status: "waiting", readOnly: true },
                                { id: "coder-1", label: "coder-1", role: "coder", title: "Code Implementer", icon: "code", layer: 2, slot: 0, status: "working", readOnly: false },
                                { id: "coder-2", label: "coder-2", role: "coder", title: "Code Implementer", icon: "code", layer: 2, slot: 1, status: "waiting", readOnly: false },
                                { id: "coder-3", label: "coder-3", role: "coder", title: "Code Implementer", icon: "code", layer: 2, slot: 2, status: "waiting", readOnly: false },
                                { id: "coder-4", label: "coder-4", role: "coder", title: "Code Implementer", icon: "code", layer: 2, slot: 3, status: "waiting", readOnly: false },
                                { id: "coder-5", label: "coder-5", role: "coder", title: "Code Implementer", icon: "code", layer: 2, slot: 4, status: "waiting", readOnly: false }
                            ],
                            edges: [
                                { id: "coordinator->coder-1", from: "coordinator", to: "coder-1", kind: "delegates", label: "brief", active: true, completed: false },
                                { id: "coordinator->coder-2", from: "coordinator", to: "coder-2", kind: "delegates", label: "brief", active: false, completed: false },
                                { id: "coordinator->coder-3", from: "coordinator", to: "coder-3", kind: "delegates", label: "brief", active: false, completed: false },
                                { id: "coordinator->coder-4", from: "coordinator", to: "coder-4", kind: "delegates", label: "brief", active: false, completed: false },
                                { id: "coordinator->coder-5", from: "coordinator", to: "coder-5", kind: "delegates", label: "brief", active: false, completed: false },
                                { id: "coder-1->coordinator", from: "coder-1", to: "coordinator", kind: "reports", label: "report", active: true, completed: false },
                                { id: "coder-2->coordinator", from: "coder-2", to: "coordinator", kind: "reports", label: "report", active: false, completed: false },
                                { id: "coder-3->coordinator", from: "coder-3", to: "coordinator", kind: "reports", label: "report", active: false, completed: false },
                                { id: "coder-4->coordinator", from: "coder-4", to: "coordinator", kind: "reports", label: "report", active: false, completed: false },
                                { id: "coder-5->coordinator", from: "coder-5", to: "coordinator", kind: "reports", label: "report", active: false, completed: false }
                            ]
                        }
                    };
                    wait(40);
                    checkGraphGeometry(["coordinator", "coder-1", "coder-2", "coder-3", "coder-4", "coder-5"], 320, "five-terminal");
                    if (!pane.graphLayout.usesBottomReturnBus)
                        root.fail("Multi-terminal return graph must activate bottom collector bus");
                    if (!(pane.graphLayout.returnLaneBaseX < pane.graphLayout.worldW - 10))
                        root.fail("Return lane exceeded worldW bounds");

                    // Stale selectedNodeId sync when selected worker is removed from same swarmId
                    pane.selectedNodeId = "coder-3";
                    wait(20);
                    CompSvc.AquaMind.swarmState = {
                        schemaVersion: 1,
                        swarmId: "swarm_five_term",
                        title: "Five Terminal",
                        goal: "Five Terminal",
                        status: "running",
                        members: [{ id: "coordinator", role: "coordinator", title: "Swarm Coordinator", status: "waiting" }],
                        board: [],
                        graph: {
                            nodes: [{ id: "coordinator", label: "coordinator", role: "coordinator", title: "Swarm Coordinator", icon: "hub", layer: 0, slot: 0, status: "waiting", readOnly: true }],
                            edges: []
                        }
                    };
                    wait(30);
                    const coordSyncCard = root.findObj(stage, "aquaSwarmGraphNode-coordinator");
                    if (pane.selectedNodeId !== "coordinator" || !coordSyncCard || !coordSyncCard.isSelected)
                        root.fail("Removed worker left stale selectedNodeId=" + pane.selectedNodeId);

                    // 6. Wide 4-sibling layer at 264px -> auto-fits with zero overlap
                    CompSvc.AquaMind.swarmState = buildWideLayerState();
                    wait(40);
                    checkGraphGeometry(["coordinator", "researcher-1", "researcher-2", "planner-1", "planner-2"], 264, "wide-layer");

                    // 7. Light-mode readability contract (dark ink & semantic colors on light surfaces)
                    Appearance.m3colors.darkmode = false;
                    Appearance.m3colors.m3surface = "#F7F8FC";
                    Appearance.m3colors.m3surfaceContainerLow = "#EFF1F7";
                    Appearance.m3colors.m3surfaceContainer = "#E8EBF4";
                    Appearance.m3colors.m3surfaceContainerHigh = "#DFE4F0";
                    Appearance.m3colors.m3onSurface = "#141824";
                    Appearance.m3colors.m3onSurfaceVariant = "#3C445C";
                    wait(50);
                    if (!pane.isLightSurface)
                        root.fail("Expected isLightSurface=true under light m3colors");
                    if (!(Qt.color(pane.colInk).hslLightness < 0.25))
                        root.fail("Light-mode colInk must be dark ink, got lightness=" + Qt.color(pane.colInk).hslLightness);
                    if (!(Qt.color(pane.colDone).hslLightness < 0.40))
                        root.fail("Light-mode colDone must darken for readable contrast, got lightness=" + Qt.color(pane.colDone).hslLightness);
                    if (!(Qt.color(pane.colFinding).hslLightness < 0.50))
                        root.fail("Light-mode colFinding must darken for readable contrast, got lightness=" + Qt.color(pane.colFinding).hslLightness);
                    snap("graph-light-320");

                    // Restore dark mode before final minimal-mock check
                    Appearance.m3colors.darkmode = true;
                    Appearance.m3colors.m3surface = "#06070b";
                    Appearance.m3colors.m3surfaceContainerLow = "#0B0E16";
                    Appearance.m3colors.m3surfaceContainer = "#111522";
                    Appearance.m3colors.m3surfaceContainerHigh = "#161B28";
                    Appearance.m3colors.m3onSurface = "#E3E6F0";
                    Appearance.m3colors.m3onSurfaceVariant = "#C3CAD9";
                    wait(30);

                    // 8. Idle 1-node & minimal malformed mock state -> zero NaN / errors + validEdgeCount=0
                    CompSvc.AquaMind.swarmState = {
                        status: "idle",
                        title: "Companion Swarm",
                        goal: "",
                        board: [],
                        members: [{ id: "coordinator", role: "coordinator", title: "Swarm Coordinator", status: "waiting" }],
                        graph: { nodes: [{ id: "coordinator" }], edges: [{ from: "coordinator", to: "nonexistent" }] }
                    };
                    wait(40);
                    checkGraphGeometry(["coordinator"], 264, "minimal-mock");
                    if (pane.graphLayout.validEdgeCount !== 0)
                        root.fail("Malformed edge should not count toward validEdgeCount");

                    console.log("SWARM_UI_AND_BOARD_PASS");
                } catch (e) {
                    console.error("SWARM_UI_AND_BOARD_FAIL: " + String(e));
                }
                shutdownTimer.start();
            }
        }
    }

    Timer {
        id: shutdownTimer
        interval: 30
        repeat: false
        onTriggered: Qt.quit()
    }

    Timer {
        interval: 120
        running: true
        repeat: false
        onTriggered: tc.runChecks()
    }
}
'''.replace("__DUMP_DIR__", dump_dir_js)

    with tempfile.TemporaryDirectory(prefix="comp-swarm-ui-") as td:
        tmp = Path(td)
        shell_dir = tmp / "shell"
        shell_dir.mkdir()
        for entry in ("modules", "services", "GlobalStates.qml", "qmldir", "assets", "defaults", "translations"):
            src = alis_root / entry
            if src.exists():
                (shell_dir / entry).symlink_to(src)
        opt = shell_dir / "optional" / "alis-companion"
        opt.parent.mkdir(parents=True)
        opt.symlink_to(COMP_ROOT)
        (shell_dir / "shell.qml").write_text(qml_code, encoding="utf-8")

        cfg_dir = tmp / "cfg" / "alis"
        cfg_dir.mkdir(parents=True)
        opts = json.loads((alis_root / "defaults/config.json").read_text(encoding="utf-8"))
        opts["panelFamily"] = "abyss"
        opts["abyss"]["companion"]["enabled"] = False
        opts["abyss"]["companionMind"]["aiEnabled"] = False
        (cfg_dir / "config.json").write_text(json.dumps(opts), encoding="utf-8")

        sys.path.insert(0, str(alis_root / "scripts"))
        from native_test_session import private_wayland  # noqa: E402
        with private_wayland(tmp / "wl", isolate_xdg=False) as wl_env:
            if not wl_env:
                print("SKIP: private Wayland session unavailable")
                return
            env = {k: v for k, v in os.environ.items() if k not in ("WAYLAND_DISPLAY", "DISPLAY")}
            for k in ("WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "QT_QPA_PLATFORM"):
                if k in wl_env:
                    env[k] = wl_env[k]
            env.update(
                QT_QUICK_BACKEND="software",
                QT_QUICK_CONTROLS_STYLE="Basic",
                QT_NO_XDG_DESKTOP_PORTAL="1",
                NIRI_SOCKET=str(tmp / "no-niri.sock"),
                XDG_CONFIG_HOME=str(tmp / "cfg"),
                XDG_STATE_HOME=str(tmp / "state"),
                XDG_CACHE_HOME=str(tmp / "cache"),
                XDG_DATA_HOME=str(tmp / "data"),
                ALIS_COMPANION_SOURCE=str(COMP_ROOT),
                ALIS_AQUA_HISTORY_DB=str(tmp / "history.sqlite3"),
            )
            proc = subprocess.run(
                ["dbus-run-session", "--", "qs", "--path", str(shell_dir / "shell.qml"), "--no-color", "--no-duplicate"],
                env=env,
                capture_output=True,
                text=True,
                timeout=45,
            )
        out = proc.stdout + "\n" + proc.stderr
        bad = ("SWARM_UI_AND_BOARD_FAIL", "ReferenceError:", "TypeError:", "SyntaxError:", "Binding loop", "Unable to assign")
        if proc.returncode != 0 or "SWARM_UI_AND_BOARD_PASS" not in out or any(b in out for b in bad):
            print(out[-8000:])
            raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dump-screenshots", type=Path, default=None)
    args = parser.parse_args()
    if args.dump_screenshots:
        args.dump_screenshots.mkdir(parents=True, exist_ok=True)
    test_backend_board_consolidation_legacy_migration_and_graph()
    test_qml_swarm_layout_and_graph_offscreen(dump_dir=args.dump_screenshots)
    print("PASS: Companion /swarm Graph, Role Chip alignment & Board deduplication verified across 264/320/480px")
