#!/usr/bin/env python3
"""Silent, zero-focus Companion entrance jump-up stutter, popup auto-expansion & standalone /swarm benchmark.

Runs inside an invisible virtual Wayland session (`private_wayland`), never opening
a visible window or changing focus on the user's live desktop.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def _resolve_host_and_companion() -> tuple[Path, Path]:
    if (ROOT / "optional/alis-companion/AlisOutput.qml").is_file() and (ROOT / "scripts/native_test_session.py").is_file():
        return ROOT, ROOT / "optional/alis-companion"
    sibling_host = ROOT.parent / "Alis"
    if (sibling_host / "scripts/native_test_session.py").is_file():
        return sibling_host, ROOT
    raise SystemExit("Alis host repository required for silent Companion stutter benchmark")


def main() -> int:
    host_root, comp_root = _resolve_host_and_companion()
    if not shutil.which("qs"):
        print("SKIP: Quickshell binary unavailable")
        return 77

    sys.path.insert(0, str(host_root / "scripts"))
    sys.path.insert(0, str(comp_root / "scripts"))
    from native_test_session import private_wayland  # noqa: E402
    import aqua.swarm_store as swarm_store  # noqa: E402

    with tempfile.TemporaryDirectory(prefix="comp-jump-stutter-") as tmpdir:
        tmp = Path(tmpdir)
        if (ROOT / "optional/alis-companion/AlisOutput.qml").is_file():
            staged_host = ROOT
        else:
            val_spec = importlib.util.spec_from_file_location("comp_val", comp_root / "scripts/validate.py")
            val_mod = importlib.util.module_from_spec(val_spec)
            val_spec.loader.exec_module(val_mod)
            staged_host = val_mod.stage(host_root, tmp / "staged-host")

        fixture = runpy.run_path(str(staged_host / "scripts/aqua-manual-visual-matrix.py"))
        run_dir = tmp / "run"
        run_dir.mkdir(parents=True, exist_ok=True)
        shell, xdg = fixture["staged"](run_dir)

        # Seed standalone local /swarm state in isolated XDG_STATE_HOME
        old_xdg_state = os.environ.get("XDG_STATE_HOME")
        os.environ["XDG_STATE_HOME"] = str(xdg / "state")
        try:
            state = swarm_store.start_swarm_mission(
                "Jump Smoothness & UI Audit",
                [
                    {"role": "researcher", "task": "Measure entrance frame deltas"},
                    {"role": "coder", "task": "Wire RHI pipeline pre-warmer"},
                    {"role": "verifier", "task": "Confirm zero binding loops"},
                ],
                emit=False,
            )
            state = swarm_store.record_worker_completion(
                state,
                "researcher-1",
                {"summary": "0 stutter frames during jump-up entrance", "toolCount": 2, "elapsedMs": 95},
                emit=False,
            )
            state = swarm_store.mark_worker_working(state, "coder-1", emit=False)
        finally:
            if old_xdg_state is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = old_xdg_state

        qml = """import QtQuick
import Quickshell
import qs.services
import qs.modules.common
import "optional/alis-companion/services"
import "optional/alis-companion/modules/abyss/companion"

FloatingWindow {
    id: win
    visible: true
    color: "#0f151c"
    implicitWidth: 1280
    implicitHeight: 820

    property int step: 0
    property int ticks: 0
    property real lastMs: 0
    property var jumpDeltas: []
    property bool samplingJump: false
    property real compactW: 0
    property real compactH: 0
    property real compactContentW: 0
    property real swarmW: 0
    property real swarmH: 0
    property real restoredW: 0
    property string swarmSubTabCheck: ""
    property int midCloseSamples: 0
    property int midBothCloseSamples: 0
    property int midLeftCloseSamples: 0
    property real mascotCompactW: 0
    property real mascotSideY: 0
    property real mascotBottomInputY: 0
    property real mascotOccStart: -1
    property real mascotOccSoft: -1
    property real mascotOccDeep: -1
    property real mascotOccReveal: -1
    property var closeErrors: []

    function findNamed(item, name) {
        if (!item) return null
        if (item.objectName === name) return item
        const kids = item.data ?? item.children ?? []
        for (let i = 0; i < kids.length; ++i) {
            const m = findNamed(kids[i], name)
            if (m) return m
        }
        return null
    }

    Timer {
        interval: 25
        running: win.step === 4 || win.step === 6 || win.step === 7
        repeat: true
        onTriggered: {
            const p = Number(cloud.swarmExpandProgress)
            const lp = Number(cloud.sidebarExpandProgress)
            if (win.step === 7) {
                if (lp <= 0.05 || lp >= 0.95) return
                win.midLeftCloseSamples++
                const leftVp = win.findNamed(cloud, "aquaChatSidebarViewport")
                const leftHandle = win.findNamed(cloud, "aquaSidebarResizeHandle")
                const checkIn = win.findNamed(cloud, "aquaChatCheckInCard")
                if (!leftVp || !leftVp.visible || !leftVp.clip)
                    win.closeErrors.push("Left sidebar viewport missing clip/visible during floating close")
                if (leftVp && leftVp.width >= cloud.sidebarTargetWidth)
                    win.closeErrors.push("Left sidebar viewport width stayed full during close: " + leftVp.width)
                if (leftHandle && leftHandle.visible)
                    win.closeErrors.push("Left sidebar resize handle stayed visible mid-close")
                if (checkIn && checkIn.visible && win.compactContentW > 0 && Math.abs(checkIn.width - win.compactContentW) > 2.5)
                    win.closeErrors.push("Floating chat width snapped during Left Sidebar close: " + checkIn.width + " vs " + win.compactContentW)
                if (leftVp && checkIn && checkIn.visible) {
                    const bodyLeft = checkIn.mapToItem(cloud, 0, 0).x
                    if (leftVp.x + leftVp.width > bodyLeft + 1)
                        win.closeErrors.push("Left sidebar overlapped floating chat mid-close")
                }
                return
            }
            if (p <= 0.05 || p >= 0.95) return
            const swarm = win.findNamed(cloud, "aquaSwarmRightSidebar")
            const checkIn = win.findNamed(cloud, "aquaChatCheckInCard")
            const handle = win.findNamed(cloud, "aquaSwarmSidebarResizeHandle")
            if (win.step === 4) win.midCloseSamples++
            else if (win.step === 6) win.midBothCloseSamples++
            if (!swarm || !swarm.visible) {
                win.closeErrors.push("Swarm container hidden prematurely mid-close at p=" + p)
                return
            }
            if (!swarm.clip)
                win.closeErrors.push("Swarm container missing clip=true mid-close")
            if (swarm.enabled)
                win.closeErrors.push("Swarm container remained enabled mid-close")
            if (handle && handle.visible)
                win.closeErrors.push("Swarm resize handle stayed visible mid-close")
            if (swarm.x + swarm.width > cloud.width - 11)
                win.closeErrors.push("Swarm overflowed popup right border: " + (swarm.x + swarm.width) + " > " + (cloud.width - 11))
            if (checkIn && checkIn.visible) {
                const bodyRight = checkIn.mapToItem(cloud, 0, 0).x + checkIn.width
                if (bodyRight > swarm.x + 1)
                    win.closeErrors.push("Chat body overlapped Swarm mid-close: " + bodyRight + " > " + swarm.x)
                if (win.step === 4 && win.compactContentW > 0 && Math.abs(checkIn.width - win.compactContentW) > 2.5)
                    win.closeErrors.push("Floating chat width snapped mid-close: " + checkIn.width + " vs " + win.compactContentW)
            }
            if (win.step === 6 && cloud.swarmRightOffset <= 0)
                win.closeErrors.push("Both-sidebars floating close snapped swarmRightOffset to 0")
        }
    }

    FrameAnimation {
        running: true
        onTriggered: {
            const now = Date.now()
            if (win.lastMs > 0 && win.samplingJump) {
                win.jumpDeltas.push(now - win.lastMs)
            }
            win.lastMs = now
        }
    }

    AbyssCompanion {
        id: actor
        x: 560
        y: 620
        edge: "bottom"
        character: "aqua"
        motionEnabled: true
        effectsEnabled: true
        renderQuality: "balanced"
        reveal: 0.0
        Behavior on reveal { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
        Behavior on y { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
    }

    AquaTalkCloud {
        id: cloud
        actor: actor
        outputWidth: win.width
        outputHeight: win.height
        allowed: true
        visible: win.step >= 2
    }

    Timer {
        interval: 80
        running: true
        repeat: true
        onTriggered: {
            if (!Config.ready) return
            win.ticks++
            if (win.step === 0) {
                AquaMind.hostAvailable = true
                win.samplingJump = true
                actor.reveal = 1.0
                actor.y = 540
                win.step = 1
            } else if (win.step === 1 && win.ticks >= 6) {
                win.samplingJump = false
                AquaMind.conversationOpen = true
                cloud.swarmOpen = false
                win.step = 2
            } else if (win.step === 2 && win.ticks >= 11) {
                win.compactW = Math.round(cloud.baseCloudWidth)
                win.compactH = Math.round(cloud.baseCloudHeight)
                const ci = win.findNamed(cloud, "aquaChatCheckInCard")
                win.compactContentW = ci ? Math.round(ci.width) : 0
                cloud.swarmOpen = true
                win.step = 3
            } else if (win.step === 3 && win.ticks >= 18) {
                win.swarmW = Math.round(cloud.baseCloudWidth)
                win.swarmH = Math.round(cloud.baseCloudHeight)
                if (!cloud.editing)
                    console.error("ReferenceError: Chatbox editing unexpectedly closed when Swarm Right Sidebar opened")
                if (cloud.activeSwarmPane) {
                    cloud.activeSwarmPane.activeSubTab = "members"
                    cloud.activeSwarmPane.activeSubTab = "graph"
                    win.swarmSubTabCheck = cloud.activeSwarmPane.activeSubTab
                }
                cloud.swarmOpen = false
                win.step = 4
            } else if (win.step === 4 && cloud.swarmExpandProgress < 0.001 && win.ticks >= 25) {
                win.restoredW = Math.round(cloud.baseCloudWidth)
                cloud.sidebarOpen = true
                cloud.swarmOpen = true
                win.step = 5
            } else if (win.step === 5 && cloud.swarmExpandProgress >= 0.99 && win.ticks >= 32) {
                cloud.swarmOpen = false
                win.step = 6
            } else if (win.step === 6 && cloud.swarmExpandProgress < 0.001 && cloud.sidebarExpandProgress >= 0.99 && win.ticks >= 39) {
                cloud.sidebarOpen = false
                win.step = 7
            } else if (win.step === 7 && cloud.sidebarExpandProgress < 0.001) {
                AquaMind.conversationOpen = false
                AquaMind.showMascotRemark("Short ambient note!", "happy")
                win.step = 8
            } else if (win.step === 8) {
                win.mascotCompactW = Math.round(cloud.width)
                win.mascotSideY = Math.round(cloud.y)
                win.mascotOccStart = Number(cloud.mascotOcclusionTarget)
                NiriService.activeWindow = { app_id: "kitty", title: "zsh" }
                win.step = 85
            } else if (win.step === 85) {
                win.mascotBottomInputY = Math.round(cloud.y)
                win.mascotOccSoft = Number(cloud.mascotOcclusionTarget)
                cloud.notifyOcclusionPointer(cloud.x + 2, cloud.y + 2)
                win.step = 86
            } else if (win.step === 86) {
                win.mascotOccDeep = Number(cloud.mascotOcclusionTarget)
                cloud.actorHoveredOverride = true
                win.step = 9
            } else if (win.step === 9) {
                win.mascotOccReveal = Number(cloud.mascotOcclusionTarget)
                cloud.actorHoveredOverride = false
                NiriService.activeWindow = null
                AquaMind.dismissMascotRemark()
                console.log("COMP_SILENT_BENCH=" + JSON.stringify({
                    compactW: win.compactW,
                    compactH: win.compactH,
                    compactContentW: win.compactContentW,
                    swarmW: win.swarmW,
                    swarmH: win.swarmH,
                    restoredW: win.restoredW,
                    swarmSubTabCheck: win.swarmSubTabCheck,
                    midCloseSamples: win.midCloseSamples,
                    midBothCloseSamples: win.midBothCloseSamples,
                    midLeftCloseSamples: win.midLeftCloseSamples,
                    mascotCompactW: win.mascotCompactW,
                    mascotSideY: win.mascotSideY,
                    mascotBottomInputY: win.mascotBottomInputY,
                    mascotOccStart: win.mascotOccStart,
                    mascotOccSoft: win.mascotOccSoft,
                    mascotOccDeep: win.mascotOccDeep,
                    mascotOccReveal: win.mascotOccReveal,
                    closeErrors: win.closeErrors,
                    jumpFrames: win.jumpDeltas.length,
                    jumpDeltas: win.jumpDeltas
                }))
                Qt.quit()
            } else if (win.ticks > 110) {
                console.error("COMP_SILENT_BENCH_TIMEOUT")
                Qt.quit()
            }
        }
    }
}
"""
        (shell / "shell.qml").write_text(qml, encoding="utf-8")

        with private_wayland(tmp / "wl", isolate_xdg=False) as wl_env:
            env = fixture["private_env"](xdg, tmp / "unused.json")
            for k in ("WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "QT_QPA_PLATFORM"):
                if wl_env and k in wl_env:
                    env[k] = wl_env[k]
            env.update(
                LC_ALL="C.UTF-8",
                QT_NO_XDG_DESKTOP_PORTAL="1",
                ALIS_GGUF_ROOTS="[]",
            )
            log_file = tmp / "comp-bench.log"
            with log_file.open("wb") as lf:
                proc = subprocess.Popen(
                    ["dbus-run-session", "--", "qs", "-p", str(shell), "--no-color"],
                    env=env,
                    cwd=staged_host,
                    stdout=lf,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                try:
                    proc.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=3)

        log_txt = log_file.read_text(errors="replace")
        for bad in ("ReferenceError:", "TypeError:", "Binding loop", "COMP_SILENT_BENCH_TIMEOUT"):
            assert bad not in log_txt, f"Companion silent benchmark error ({bad}):\n{log_txt[-4000:]}"

        m = re.search(r"COMP_SILENT_BENCH=(\{.*\})", log_txt)
        assert m, f"Missing COMP_SILENT_BENCH result:\n{log_txt[-4000:]}"
        res = json.loads(m.group(1))
        assert 360 <= res["compactW"] <= 400 and 410 <= res["compactH"] <= 460, f"Unexpected compact size: {res}"
        assert res["swarmW"] >= 620 and res["swarmH"] >= 500, f"Popup did not auto-expand on Swarm tab: {res}"
        assert 360 <= res["restoredW"] <= 400, f"Popup did not shrink back on Chat tab: {res}"
        assert res["swarmSubTabCheck"] == "graph", f"AquaSwarmPane tabs did not switch cleanly: {res}"
        assert not res["closeErrors"], f"Sidebar/Swarm close phase-steal / overlap detected: {res['closeErrors']}"
        assert res["midCloseSamples"] >= 1, f"Expected mid-close frames sampled, got {res}"
        assert res["midBothCloseSamples"] >= 1, f"Expected both-sidebars mid-close frames sampled, got {res}"
        assert res["midLeftCloseSamples"] >= 1, f"Expected floating Left Sidebar mid-close frames sampled, got {res}"
        assert 200 <= res["mascotCompactW"] <= 336, f"Ambient mascot pill did not shrink-wrap cleanly: {res}"
        assert res["mascotSideY"] > 400 and res["mascotBottomInputY"] == res["mascotSideY"], (
            f"Ambient bubble did not stay anchored beside Companion without teleporting: {res}"
        )
        assert abs(res["mascotOccStart"] - 0.0) < 0.01 and abs(res["mascotOccSoft"] - 0.44) < 0.01 and abs(res["mascotOccDeep"] - 0.86) < 0.01 and abs(res["mascotOccReveal"] - 0.0) < 0.01, (
            f"Unexpected 3D occlusion transition targets: {res}"
        )
        print(
            f"COMPANION_JUMP_STUTTER_SILENT_PASS compact={res['compactW']}x{res['compactH']} "
            f"swarmExpanded={res['swarmW']}x{res['swarmH']} restored={res['restoredW']} "
            f"midClose={res['midCloseSamples']} midBothClose={res['midBothCloseSamples']} "
            f"midLeftClose={res['midLeftCloseSamples']} mascotW={res['mascotCompactW']} "
            f"occ={res['mascotOccStart']}->{res['mascotOccSoft']}->{res['mascotOccDeep']}->{res['mascotOccReveal']} "
            f"jumpFrames={res['jumpFrames']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
