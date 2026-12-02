#!/usr/bin/env python3
"""Offscreen runtime verification for Companion power-profile bubble modes."""
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile

SCRIPT_ROOT = Path(__file__).resolve().parents[1]
ALIS_ROOT = Path(os.environ.get("ALIS_ROOT") or (SCRIPT_ROOT.parent / "Alis")).resolve()
COMPANION_DIR = (SCRIPT_ROOT / "modules/abyss/companion").resolve()

QML = '''
import QtQuick
import Quickshell
import qs.modules.common
import qs.modules.abyss.looks
import "COMPANION_BODY" as Companion

ShellRoot {
    id: root
    property int phaseStep: 0
    property int bootTicks: 0
    property int waitTicks: 0
    property real savedOrbitPhase: -1
    property real savedAuraPhase: -1
    property string savedPositions: ""

    function fail(msg) {
        console.error("ALIS_COMPANION_BUBBLE_POWER_PROFILES_FAIL:" + msg)
        Qt.exit(1)
    }
    function require(cond, msg) {
        if (!cond) fail(msg)
    }
    function find(item, name) {
        if (!item) return null
        if (item.objectName === name) return item
        for (const child of item.children ?? []) {
            const match = root.find(child, name)
            if (match) return match
        }
        return null
    }
    function snapshotPositions(droplets) {
        const list = []
        for (let i = 0; i < droplets.count; ++i) {
            const d = droplets.itemAt(i)
            list.push([Math.round(d.x * 1000), Math.round(d.y * 1000), d.z])
        }
        return JSON.stringify(list)
    }

    Window {
        visible: true
        width: 320
        height: 260
        color: "#061320"

        Companion.AbyssCompanion {
            id: actor
            x: 100
            y: 80
            reveal: 1
            motionEnabled: true
            effectsEnabled: false
            bubblesEnabled: true
            renderQuality: "quality"
            powerProfile: "power-saver"
            nearbyInteraction: true
            pointerFresh: true
            quietSettled: false
        }
    }

    Timer {
        interval: 60
        running: true
        repeat: true
        onTriggered: {
            if (!Config.ready || actor.presentation < 0.999) {
                root.require(++root.bootTicks < 100, "boot/presentation timeout")
                return
            }
            const body = root.find(actor, "aquaLiquidBody")
            const droplets = root.find(body, "aquaExternalDroplets")
            root.require(body !== null && droplets !== null, "missing body/droplets")

            if (root.phaseStep === 0) {
                // 1. Power Saver + interaction: the same 3D bubbles (no flat 2D
                // mode), fewer of them, gliding with a continuous orbit angle.
                root.require(droplets.count === 4, "power-saver count expected 4, got " + droplets.count)
                root.require(body.bubble2DMode === undefined, "bubble2DMode must be gone")
                for (let i = 0; i < droplets.count; ++i) {
                    const item = droplets.itemAt(i)
                    const d3d = root.find(item, "aquaDroplet3D")
                    const fb = root.find(item, "aquaDropletFallback")
                    root.require(root.find(item, "aquaDroplet2D") === null, "no 2D droplet delegate may exist")
                    root.require((d3d !== null && d3d.visible) || (fb !== null && fb.active), "3D or software fallback must be active")
                }
                root.savedOrbitPhase = body.orbitPhase
                root.waitTicks = 0
                root.phaseStep = 1
            } else if (root.phaseStep === 1) {
                if (++root.waitTicks < 5) return
                root.require(body.orbitPhase !== root.savedOrbitPhase, "power-saver interaction must advance orbit")
                const expected = (((body.orbitPhase % 1) + 1) % 1) * Math.PI * 2
                root.require(Math.abs(body.orbitAngle - expected) < 1e-9, "orbitAngle must be continuous (unquantised)")
                // 2. Power Saver idle: orbit eases to rest (no step timer, no hard stop).
                actor.nearbyInteraction = false
                actor.pointerFresh = false
                root.waitTicks = 0
                root.phaseStep = 2
            } else if (root.phaseStep === 2) {
                if (root.waitTicks === 1)
                    root.require(body.orbitSpeed > 0.02, "orbit must decelerate smoothly, not stop instantly")
                if (++root.waitTicks < 30) return
                root.savedOrbitPhase = body.orbitPhase
                root.waitTicks = 0
                root.phaseStep = 3
            } else if (root.phaseStep === 3) {
                if (++root.waitTicks < 4) return
                root.require(body.orbitPhase === root.savedOrbitPhase, "power-saver idle must come to rest")
                // 3. Balanced idle (not settled): bubbles keep gliding smoothly.
                actor.powerProfile = "balanced"
                root.waitTicks = 0
                root.phaseStep = 4
            } else if (root.phaseStep === 4) {
                if (++root.waitTicks < 20) return
                root.require(droplets.count === 6, "balanced count expected 6, got " + droplets.count)
                root.savedOrbitPhase = body.orbitPhase
                root.savedPositions = root.snapshotPositions(droplets)
                root.waitTicks = 0
                root.phaseStep = 5
            } else if (root.phaseStep === 5) {
                if (++root.waitTicks < 5) return
                root.require(body.orbitPhase !== root.savedOrbitPhase, "balanced idle must keep orbiting")
                root.require(root.snapshotPositions(droplets) !== root.savedPositions, "balanced idle droplets must move")
                let front = 0, back = 0
                for (let i = 0; i < droplets.count; ++i) {
                    if (droplets.itemAt(i).z > 0) front++; else back++
                }
                root.require(front > 0 && back > 0, "3D orbit must have front and back depth ordering")
                // 4. Settled companion: orbit eases to rest.
                actor.quietSettled = true
                root.waitTicks = 0
                root.phaseStep = 6
            } else if (root.phaseStep === 6) {
                if (++root.waitTicks < 30) return
                root.savedOrbitPhase = body.orbitPhase
                root.waitTicks = 0
                root.phaseStep = 7
            } else if (root.phaseStep === 7) {
                if (++root.waitTicks < 4) return
                root.require(body.orbitPhase === root.savedOrbitPhase, "settled companion must rest its orbit")
                root.require(root.savedOrbitPhase > 0, "orbitPhase should retain its resting phase")
                // 5. Performance + awake: glides again.
                actor.quietSettled = false
                actor.powerProfile = "performance"
                root.waitTicks = 0
                root.phaseStep = 8
            } else if (root.phaseStep === 8) {
                if (++root.waitTicks < 20) return
                root.savedOrbitPhase = body.orbitPhase
                root.waitTicks = 0
                root.phaseStep = 9
            } else if (root.phaseStep === 9) {
                if (++root.waitTicks < 4) return
                root.require(body.orbitPhase !== root.savedOrbitPhase, "performance must orbit while awake")
                // 6. bubblesEnabled=false clears bubbles cleanly.
                actor.bubblesEnabled = false
                root.phaseStep = 10
            } else if (root.phaseStep === 10) {
                root.require(droplets.count === 0, "bubblesEnabled=false must yield 0 droplets")
                // 7. Aura animation honors idleLoopPaused unconditionally across Balanced/Performance profiles,
                //    WardrobeAura pulse ring uses fixed 68x68 geometry with GPU scale, and non-vector particles
                //    instantiate 0 vector ShapePaths.
                actor.effectsEnabled = true
                actor.powerProfile = "balanced"
                actor.quietSettled = false
                actor.nearbyInteraction = false
                actor.pointerFresh = false
                actor.equippedAura = "aur_gingerbread_firefly_mist"
                root.waitTicks = 0
                root.phaseStep = 11
            } else if (root.phaseStep === 11) {
                if (++root.waitTicks < 6) return
                root.require(body.auraActive, "pulse firefly aura must be active")
                root.require(body._auraTargetSpeed === 1.0, "balanced awake aura target speed must be 1.0, got " + body._auraTargetSpeed)
                const ring = root.find(body, "wardrobeAuraRingShape")
                root.require(ring !== null, "pulse aura ring must exist")
                root.require(ring.width === 68 && ring.height === 68, "pulse ring must use fixed 68x68 geometry, got " + ring.width + "x" + ring.height)
                root.require(ring.scale >= 0.90 && ring.scale <= 1.10, "pulse ring scale must animate within expected bounds, got " + ring.scale)
                const vLoader = root.find(body, "wardrobeAuraVectorLoader")
                root.require(vLoader !== null && !vLoader.active && vLoader.item === null, "firefly non-vector aura must load 0 vector ShapePaths")
                root.savedAuraPhase = body.auraPhase
                root.waitTicks = 0
                root.phaseStep = 12
            } else if (root.phaseStep === 12) {
                if (++root.waitTicks < 4) return
                root.require(body.auraPhase !== root.savedAuraPhase, "balanced awake aura must advance auraPhase")
                // Switch to settled in Balanced -> _auraTargetSpeed must drop to 0 and auraPhase must rest
                actor.quietSettled = true
                root.waitTicks = 0
                root.phaseStep = 13
            } else if (root.phaseStep === 13) {
                root.require(body._auraTargetSpeed === 0, "balanced quietSettled must set _auraTargetSpeed=0, got " + body._auraTargetSpeed)
                if (++root.waitTicks < 24) return
                root.savedAuraPhase = body.auraPhase
                root.waitTicks = 0
                root.phaseStep = 14
            } else if (root.phaseStep === 14) {
                if (++root.waitTicks < 4) return
                root.require(body.auraPhase === root.savedAuraPhase, "balanced quietSettled aura must come to rest")
                // Vector particle aura loads vector Loader cleanly and resumes when awake
                actor.quietSettled = false
                actor.equippedAura = "starlight"
                root.waitTicks = 0
                root.phaseStep = 15
            } else if (root.phaseStep === 15) {
                if (++root.waitTicks < 6) return
                const vLoader = root.find(body, "wardrobeAuraVectorLoader")
                root.require(vLoader !== null && vLoader.active && vLoader.item !== null, "starlight vector aura must load its vector Shape")
                root.require(body._auraTargetSpeed === 1.0, "awake starlight aura must resume speed 1.0")
                console.log("ALIS_COMPANION_BUBBLE_POWER_PROFILES_PASS")
                Qt.quit()
            }
        }
    }
}
'''

with tempfile.TemporaryDirectory(prefix="alis-companion-bubble-profiles-") as temporary:
    private = Path(temporary)
    shell = private / "shell"
    shell.mkdir()
    for name in ("modules", "services", "scripts", "defaults", "translations", "assets", "sdata", "qmldir", "optional"):
        if (ALIS_ROOT / name).exists():
            (shell / name).symlink_to(ALIS_ROOT / name)
    for source in ALIS_ROOT.glob("*.qml"):
        if source.name != "shell.qml":
            (shell / source.name).symlink_to(source)
    (shell / "shell.qml").write_text(QML.replace("COMPANION_BODY", COMPANION_DIR.as_uri()))

    config = private / "config/alis"
    config.mkdir(parents=True)
    options = json.loads((ALIS_ROOT / "defaults/config.json").read_text())
    options["abyss"]["companion"]["enabled"] = False
    options["abyss"]["companionMind"]["aiEnabled"] = False
    options["abyss"]["companionMind"]["obsidianEnabled"] = False
    (config / "config.json").write_text(json.dumps(options))

    env = dict(os.environ)
    for key in ("DISPLAY", "WAYLAND_DISPLAY", "QML_IMPORT_PATH", "QML2_IMPORT_PATH", "QS_CONFIG_NAME", "QS_CONFIG_PATH"):
        env.pop(key, None)
    for name in ("CONFIG", "DATA", "CACHE", "STATE"):
        folder = private / name.lower()
        folder.mkdir(exist_ok=True)
        env["XDG_" + name + "_HOME"] = str(folder)
    env.update(
        QT_QPA_PLATFORM="offscreen",
        QT_NO_XDG_DESKTOP_PORTAL="1",
        QT_QPA_PLATFORMTHEME="generic",
        QT_LOGGING_RULES="qml.debug=true",
        NIRI_SOCKET=str(private / "unavailable-niri.sock"),
        ALIS_GGUF_ROOTS="[]",
    )
    log = private / "run.log"
    with log.open("w") as stream:
        process = subprocess.Popen(
            ["dbus-run-session", "--", "qs", "--path", str(shell / "shell.qml"), "--no-color"],
            env=env,
            stdout=stream,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            code = process.wait(timeout=40)
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=5)
    text = log.read_text()
    assert code == 0 and "ALIS_COMPANION_BUBBLE_POWER_PROFILES_PASS" in text, text[-10000:]
    for error in ("ReferenceError:", "TypeError:", "Binding loop", "Unable to assign"):
        assert error not in text, text[-10000:]
print("ALIS_COMPANION_BUBBLE_POWER_PROFILES_PASS")
