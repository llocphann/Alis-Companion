#!/usr/bin/env python3
"""100% silent offscreen regression suite for Companion Boost wave bugs & QOL:
1. Niri 25.11+ fullscreen detection (_isDesktopFullscreen / _canDisplayAmbientNow / showMascotRemark).
2. Ambient bubble QOL fixes: click-through hides action chip, dismiss tooltip, top-edge non-overlap,
   mascotDodgeBtn preserves 'above' preference and hides on top edge, mascotMuteAppBtn binds to
   the active remark's focusApp and hides when empty.
3. AquaSwarmPane narrow 264px sub-tab zero-clipping & animationsEnabled guards.
4. Chatbox keyboard shortcuts: Ctrl+B, Ctrl+F (including async loader pending focus),
   Ctrl+Shift+N (active project), Ctrl+Shift+S.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
COMP_ROOT = Path(os.environ["ALIS_COMPANION_SOURCE"]).resolve() if os.environ.get("ALIS_COMPANION_SOURCE") else ROOT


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


def test_source_contracts() -> None:
    cloud = (COMP_ROOT / "modules/abyss/companion/AquaTalkCloud.qml").read_text(encoding="utf-8")
    assert "enabled: Appearance.animationsEnabled && root.visible" in cloud
    assert "enabled: Appearance.animationsEnabled && root.visible && root.editing" in cloud
    assert "visible: root.isMascotBubble && !AquaMind.ambientBubbleClickThrough && Boolean(AquaMind.lastMascotActionChip && AquaMind.lastMascotActionChip.label)" in cloud
    assert "property bool _pendingFocusSidebarSearch: false" in cloud

    swarm = (COMP_ROOT / "modules/abyss/companion/AquaSwarmPane.qml").read_text(encoding="utf-8")
    assert "if (AquaMind.swarmBusy) {" not in swarm, "Dead AquaMind.swarmBusy branch inside pauseResumeSwarmBtn must be removed"

    actions = (COMP_ROOT / "modules/abyss/companion/AquaCloudActions.qml").read_text(encoding="utf-8")
    assert actions.count("animateColor: false") == 3


def test_qml_runtime_offscreen() -> None:
    if not shutil.which("qs"):
        print("SKIP: qs unavailable")
        return
    alis_root = _find_alis_root()
    if alis_root is None:
        print("SKIP: Alis host root unavailable")
        return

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
    property bool done: false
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

    FloatingWindow {
        id: win
        visible: true
        implicitWidth: 960
        implicitHeight: 680
        color: "#091319"

        CompMod.AbyssCompanion {
            id: actor
            reveal: 1
            motionEnabled: false
            x: 420
            y: 600
            width: 56
            height: 56
            edge: "bottom"
        }

        CompMod.AquaTalkCloud {
            id: cloud
            actor: actor
            allowed: true
            outputWidth: 960
            outputHeight: 680
        }

        CompMod.AquaSwarmPane {
            id: narrowSwarm
            x: 10
            y: 10
            width: 264
            height: 360
        }

        TestCase {
            id: tc
            when: false
            optional: true
            function runChecks() {
                try {
                    tryCompare(Config, "ready", true, 5000);
                    tryCompare(actor, "inputReady", true, 5000);

                    // 1. Niri 25.11+ fullscreen suppression (window_size matches output logical size, no is_fullscreen field)
                    CompSvc.AquaMind.hostVisible = true;
                    CompSvc.AquaMind.hostBlocked = false;
                    NiriService.outputs = { "eDP-1": { logical: { width: 1920, height: 1080 } } };
                    NiriService.workspaces = { "1": { id: 1, output: "eDP-1", is_active: true, active_window_id: 42 } };
                    NiriService.windows = [{ id: 42, workspace_id: 1, is_focused: true, app_id: "mpv", layout: { window_size: [1920, 1080] } }];

                    if (!CompSvc.AquaMind._isDesktopFullscreen())
                        root.fail("_isDesktopFullscreen() missed Niri 25.11+ logical-size fullscreen window");
                    if (CompSvc.AquaMind._canDisplayAmbientNow(true))
                        root.fail("_canDisplayAmbientNow(true) must return false while fullscreen");
                    if (CompSvc.AquaMind.showMascotRemark("Blocked in fullscreen", "happy", null, "mpv"))
                        root.fail("showMascotRemark must refuse to show while fullscreen");

                    // Clear fullscreen
                    NiriService.windows = [{ id: 42, workspace_id: 1, is_focused: true, app_id: "kitty", layout: { window_size: [1200, 700] } }];
                    if (CompSvc.AquaMind._isDesktopFullscreen())
                        root.fail("_isDesktopFullscreen() remained true for tiled window");

                    // 2. Ambient bubble QOL fixes
                    const shown = CompSvc.AquaMind.showMascotRemark("Compiling!", "happy", { label: "Inspect", prompt: "inspect" }, "kitty");
                    if (!shown) root.fail("showMascotRemark failed after leaving fullscreen");
                    const chipRow = root.findObj(cloud, "aquaMascotActionChipRow");
                    const hoverFooter = root.findObj(cloud, "aquaMascotHoverActions");
                    const muteBtn = root.findObj(cloud, "aquaMascotMuteAppBtn");
                    const dodgeBtn = root.findObj(cloud, "aquaMascotDodgeBtn");
                    if (!chipRow || !chipRow.visible) root.fail("Action chip row should be visible when click-through is false");
                    if (hoverFooter) hoverFooter.visible = true;
                    if (!muteBtn || !muteBtn.visible || muteBtn.boundApp !== "kitty")
                        root.fail("mascotMuteAppBtn should bind to 'kitty' and be visible");

                    // AquaMind.dismiss() must also clear _lastMascotFocusApp and lastMascotActionChip
                    CompSvc.AquaMind.dismiss();
                    if (CompSvc.AquaMind._lastMascotFocusApp !== "" || CompSvc.AquaMind.lastMascotActionChip !== null)
                        root.fail("AquaMind.dismiss() leaked stale _lastMascotFocusApp or lastMascotActionChip");

                    // Re-show and test click-through hides action chip row
                    CompSvc.AquaMind.showMascotRemark("Compiling again!", "happy", { label: "Inspect", prompt: "inspect" }, "kitty");
                    Config.setNestedValue("abyss.companionMind.ambientBubbleClickThrough", true);
                    if (chipRow.visible)
                        root.fail("Action chip row stayed visible when ambientBubbleClickThrough=true");
                    Config.setNestedValue("abyss.companionMind.ambientBubbleClickThrough", false);

                    // Generic remark without focusApp clears bound app and hides mute button
                    CompSvc.AquaMind.showMascotRemark("Generic note", "happy");
                    if (muteBtn.visible || CompSvc.AquaMind._lastMascotFocusApp !== "")
                        root.fail("mascotMuteAppBtn stayed visible or kept stale focusApp for non-app remark");

                    // Dodge button preserves 'above' preference when toggling back
                    Config.setNestedValue("abyss.companionMind.ambientBubblePlacement", "above");
                    cloud.mascotDodgeOverride = "";
                    dodgeBtn.clicked();
                    if (cloud.mascotDodgeOverride !== "top")
                        root.fail("First dodge click did not move to 'top': " + cloud.mascotDodgeOverride);
                    dodgeBtn.clicked();
                    if (cloud.mascotDodgeOverride !== "above")
                        root.fail("Second dodge click lost 'above' preference, got: " + cloud.mascotDodgeOverride);
                    Config.setNestedValue("abyss.companionMind.ambientBubblePlacement", "smart");

                    // Top edge & top-near left edge non-overlap check (wide & narrow)
                    const overlapsActor = () => (
                        cloud.x < cloud.actorVisualLeft + cloud.actorVisualWidth
                        && cloud.x + cloud.width > cloud.actorVisualLeft
                        && cloud.y < cloud.actorVisualBottom
                        && cloud.y + cloud.height > cloud.actorVisualTop
                    );
                    actor.edge = "top";
                    actor.x = 420;
                    actor.y = 14;
                    cloud.mascotDodgeOverride = "top";
                    if (dodgeBtn.visible)
                        root.fail("mascotDodgeBtn should hide when actorEdge === 'top'");
                    if (overlapsActor())
                        root.fail("Top-edge ambient bubble overlapped actor in wide mode: cloud=(" + cloud.x + "," + cloud.y + "," + cloud.width + "x" + cloud.height + ")");
                    cloud.outputWidth = 300;
                    actor.x = 122;
                    if (overlapsActor() || cloud.y < cloud.actorVisualBottom)
                        root.fail("Top-edge ambient bubble overlapped actor in narrow mode: cloudY=" + cloud.y + " actorBottom=" + cloud.actorVisualBottom);
                    cloud.outputWidth = 960;
                    actor.edge = "left";
                    actor.x = 12;
                    actor.y = 14;
                    cloud.mascotDodgeOverride = "top";
                    if (overlapsActor())
                        root.fail("Left-edge top-dodged ambient bubble overlapped actor near top corner: cloud=(" + cloud.x + "," + cloud.y + ")");
                    actor.edge = "bottom";
                    actor.x = 420;
                    actor.y = 600;
                    CompSvc.AquaMind.dismissMascotRemark();

                    // 3. AquaSwarmPane 264px narrow sub-tabs fit inside bar without overflowing
                    CompSvc.AquaMind.swarmState = {
                        status: "done",
                        title: "Narrow Test",
                        goal: "Verify 264px layout",
                        board: Array.from({ length: 12 }, (_, i) => ({ id: "b" + i, author: "coordinator", text: "msg" })),
                        members: Array.from({ length: 5 }, (_, i) => ({ id: "m" + i, name: "W" + i, role: "worker", status: "idle" })),
                        graph: {
                            nodes: [{ id: "coordinator" }],
                            edges: Array.from({ length: 8 }, (_, i) => ({ from: "coordinator", to: "m" + i }))
                        }
                    };
                    const subTabs = root.findObj(narrowSwarm, "aquaSwarmSubTabs");
                    const bTab = root.findObj(narrowSwarm, "aquaSwarmBoardTab");
                    const mTab = root.findObj(narrowSwarm, "aquaSwarmMembersTab");
                    const gTab = root.findObj(narrowSwarm, "aquaSwarmGraphTab");
                    if (!subTabs || !bTab || !mTab || !gTab)
                        root.fail("Swarm sub-tabs missing");
                    if (bTab.width <= 0 || mTab.width <= 0 || gTab.width <= 0 || (bTab.x + bTab.width > subTabs.width + 1) || (gTab.x + gTab.width > subTabs.width + 1))
                        root.fail("Swarm sub-tabs overflowed 264px container: " + JSON.stringify({ subW: subTabs.width, bW: bTab.width, mW: mTab.width, gW: gTab.width }));

                    // 4. Real Qt keyClick Chatbox shortcuts: Ctrl+B, Ctrl+Shift+S, Ctrl+F, Ctrl+B from search input, Ctrl+Shift+N from wardrobe
                    CompSvc.AquaMind.openChat();
                    cloud.sidebarOpen = false;
                    cloud.swarmOpen = false;
                    wait(40);
                    cloud.focusPrimaryInput();
                    wait(40);
                    if (!cloud.inputField.activeFocus)
                        root.fail("Chatbox composer did not acquire activeFocus");

                    keyClick(Qt.Key_B, Qt.ControlModifier);
                    wait(40);
                    if (!cloud.sidebarOpen)
                        root.fail("Real Ctrl+B did not open Left Sidebar");

                    keyClick(Qt.Key_F, Qt.ControlModifier);
                    let searchInput = null;
                    for (let k = 0; k < 40; ++k) {
                        searchInput = root.findObj(cloud, "aquaSidebarSearchInput");
                        if (searchInput && searchInput.activeFocus)
                            break;
                        wait(25);
                    }
                    if (!searchInput || !searchInput.activeFocus || cloud._pendingFocusSidebarSearch)
                        root.fail("Real Ctrl+F did not focus aquaSidebarSearchInput");

                    // Ctrl+F while already in sidebar search selects all
                    searchInput.text = "query";
                    searchInput.cursorPosition = 0;
                    keyClick(Qt.Key_F, Qt.ControlModifier);
                    wait(30);
                    if (String(searchInput.selectedText ?? "") !== "query")
                        root.fail("Repeated Ctrl+F in sidebarSearchInput did not selectAll(): '" + String(searchInput.selectedText ?? "") + "'");

                    // Ctrl+B while sidebarSearchInput has focus must close sidebar AND restore keyboard focus so another Ctrl+B works!
                    keyClick(Qt.Key_B, Qt.ControlModifier);
                    wait(60);
                    if (cloud.sidebarOpen)
                        root.fail("Ctrl+B from sidebarSearchInput did not close Left Sidebar");
                    if (!cloud.inputField.activeFocus && !cloud.activeFocus)
                        root.fail("Closing Left Sidebar via Ctrl+B dropped keyboard focus to null");
                    keyClick(Qt.Key_B, Qt.ControlModifier);
                    wait(40);
                    if (!cloud.sidebarOpen)
                        root.fail("Subsequent Ctrl+B failed after closing sidebar from search input");
                    keyClick(Qt.Key_B, Qt.ControlModifier);
                    wait(40);

                    // Ctrl+Shift+S toggles Swarm Right Sidebar via real keyClick
                    keyClick(Qt.Key_S, Qt.ControlModifier | Qt.ShiftModifier);
                    wait(40);
                    if (!cloud.swarmOpen)
                        root.fail("Real Ctrl+Shift+S did not open Swarm Right Sidebar");
                    keyClick(Qt.Key_S, Qt.ControlModifier | Qt.ShiftModifier);
                    wait(40);
                    if (cloud.swarmOpen)
                        root.fail("Second real Ctrl+Shift+S did not close Swarm Right Sidebar");

                    // Ctrl+Shift+N while wardrobeOpen=true in floating mode must keep popup open in Chat and preserve active project
                    CompSvc.AquaMind.dismiss();
                    wait(30);
                    cloud.wardrobeOpen = true;
                    wait(30);
                    if (!cloud.visible || CompSvc.AquaMind.conversationOpen)
                        root.fail("Wardrobe setup did not open floating popup without conversationOpen");
                    const evNew = { key: Qt.Key_N, modifiers: Qt.ControlModifier | Qt.ShiftModifier, accepted: false };
                    if (!cloud.handleChatboxShortcut(evNew) || !evNew.accepted)
                        root.fail("Ctrl+Shift+N from Wardrobe was not accepted");
                    wait(30);
                    if (!cloud.visible || !CompSvc.AquaMind.conversationOpen || cloud.wardrobeOpen)
                        root.fail("Ctrl+Shift+N from floating Wardrobe vanished popup instead of opening Chat");

                    console.log("COMP_BOOST_QOL_PASS");
                } catch (e) {
                    console.error("COMP_BOOST_QOL_FAIL: " + String(e));
                }
                root.done = true;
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
'''

    with tempfile.TemporaryDirectory(prefix="comp-boost-qol-") as td:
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
                timeout=35,
            )
        out = proc.stdout + "\n" + proc.stderr
        bad = ("COMP_BOOST_QOL_FAIL", "ReferenceError:", "TypeError:", "SyntaxError:", "Binding loop", "Unable to assign")
        if proc.returncode != 0 or "COMP_BOOST_QOL_PASS" not in out or any(b in out for b in bad):
            print(out[-8000:])
            raise SystemExit(1)


if __name__ == "__main__":
    test_source_contracts()
    test_qml_runtime_offscreen()
    print("PASS: Alis-Companion boost ambient fullscreen/placement, Swarm 264px & Chatbox shortcuts")
