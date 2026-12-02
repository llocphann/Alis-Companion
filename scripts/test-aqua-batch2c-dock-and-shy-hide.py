#!/usr/bin/env python3
"""Silent verification for Batch 2C Companion behaviors:
1) Companion standing on Dock rides shrinking Dock down and stays at the exact same X when a window opens.
2) Repeated Companion clicks deterministically trigger the dedicated monotonic 'shyHide' retreat with zero jump/hop/appear/handoff.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ALIS_ROOT = Path(os.environ.get("ALIS_ROOT", str(ROOT.parent / "Alis"))).resolve()

JS_CURVE_CHECK = r'''
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const folder = process.argv[1];
function load(name, imports = {}) {
    const c = vm.createContext(imports);
    vm.runInContext(
        fs.readFileSync(folder + '/' + name, 'utf8').replace(/^\.(?:pragma|import).*\n/gm, ''),
        c
    );
    return c;
}
const aqua = load('AquaMotionData.js');
const octo = load('OctoMotionData.js');
const cast = load('CompanionCast.js');
const motion = load('CompanionMotion.js', { Aqua: aqua, Octo: octo, Cast: cast });

assert.equal(Object.keys(aqua.clips).length, 30, 'AquaMotionData must keep exactly 30 authored clips');
assert.equal(Object.keys(octo.clips).length, 30, 'OctoMotionData must keep exactly 30 authored clips');

for (const ch of ['aqua', 'octo', 'dolphin', 'whale', 'manta', 'shark']) {
    const lib = motion.forCharacter(ch);
    assert.ok(lib.clips.shyHide, `shyHide clip must be registered for ${ch}`);
    assert.ok(lib.clips.shyHide.duration >= 1000 && lib.clips.shyHide.duration <= 1500, `shyHide duration reasonable for ${ch}`);
    let prevNormal = -1;
    for (let i = 0; i <= 100; ++i) {
        const t = i / 100;
        const n = lib.sample('shyHide', 'normal', t);
        const r = lib.sample('shyHide', 'roll', t);
        const p = lib.sample('shyHide', 'pitch', t);
        const y = lib.sample('shyHide', 'yaw', t);
        const sx = lib.sample('shyHide', 'scaleX', t);
        const sy = lib.sample('shyHide', 'scaleY', t);
        const eo = lib.sample('shyHide', 'eyeOpen', t);
        assert.ok([n, r, p, y, sx, sy, eo].every(Number.isFinite), `finite shyHide channels for ${ch} @ ${t}`);
        assert.ok(n >= 0, `shyHide normal must be non-negative (no upward jump) for ${ch} @ ${t}: ${n}`);
        assert.ok(n >= prevNormal - 1e-9, `shyHide normal must be monotonically non-decreasing for ${ch} @ ${t}: ${n} < ${prevNormal}`);
        prevNormal = n;
        assert.ok(Math.abs(r) <= 20, `shyHide roll bounded for ${ch}: ${r}`);
        assert.ok(Math.abs(p) <= 30, `shyHide pitch bounded for ${ch}: ${p}`);
        assert.ok(sx >= 0.6 && sx <= 1.15, `shyHide scaleX bounded for ${ch}: ${sx}`);
        assert.ok(sy >= 0.6 && sy <= 1.15, `shyHide scaleY bounded for ${ch}: ${sy}`);
    }
    assert.ok(lib.sample('shyHide', 'normal', 1.0) >= 1.0, `shyHide pushes body fully beneath rim for ${ch}`);
    assert.equal(lib.sample('shyHide', 'eyeOpen', 1.0), 0, `shyHide closes eyes at end for ${ch}`);
    if (ch === 'octo') {
        for (let k = 0; k < 4; ++k) {
            const c = lib.sample('shyHide', `tentacle${k}Curl`, 0.5);
            const l = lib.sample('shyHide', `tentacle${k}Lift`, 0.5);
            assert.ok(Number.isFinite(c) && Number.isFinite(l), `octo shyHide tentacle ${k} fallback valid`);
        }
    }
}
console.log('SHY_HIDE_CURVE_CHECK_PASS cast=6');
'''

QML_HARNESS = r'''//@ pragma ShellId alis-companion-batch2c-test
import QtQuick
import QtTest
import Quickshell
import "modules/abyss/companion"
import "modules/abyss/companion/AquaScene.js" as Scene

ShellRoot {
    id: shellRoot

    Window {
        id: root
        visible: true
        width: 1920
        height: 1080
        color: "#051521"
        property int checks: 0
        property int handoffCount: 0
        property int pettedCount: 0
        property bool desktopHasApps: false
        property bool dockRequestOpen: true
        property var dockGeometry: ({ edge: "bottom", progress: 1, surface: { x: 748, y: 998, width: 424, height: 82 } })
        property bool useContour: true

        function check(cond, msg) {
            root.checks++
            if (!cond) throw new Error(msg)
        }

        function named(item, name) {
            if (!item) return null
            if (item.objectName === name) return item
            const kids = item.data ?? item.children ?? []
            for (let i = 0; i < kids.length; ++i) {
                const m = named(kids[i], name)
                if (m) return m
            }
            return null
        }

        readonly property bool companionOnDock:
            presence.placement?.key === "dock" || presence.placement?.support?.key === "dock"
        readonly property bool dockExcludedForScene:
            root.desktopHasApps && root.dockRequestOpen && !root.companionOnDock

        readonly property var scene: {
            const base = {
                width: 1920, height: 1080, hostWidth: 112, hostHeight: 98, scale: 1,
                insets: { top: 10, right: 10, bottom: 10, left: 10 },
                rimRadius: 14, perimeterRadius: 28, connectionDepth: 18,
                excludeKeys: root.dockExcludedForScene ? ["dock"] : []
            }
            if (root.useContour) {
                base.moduleSurfaces = [
                    { edge: "bottom", cornerWrapArm: true, kind: "cava", surface: { x: -50, y: 1032, width: 220, height: 98 }, radius: 18, depth: 48, along: 0, span: 170 }
                ]
                base.detachedModules = []
            }
            const participants = {}
            if (root.dockGeometry !== undefined) {
                participants.dock = {
                    surfaceSettled: root.dockGeometry !== null && (root.dockGeometry.progress ?? 0) >= 0.99,
                    geometry: root.dockGeometry,
                    restingRecord: { edge: "bottom", surface: { x: 748, y: 998, width: 424, height: 82 } }
                }
            }
            return Scene.fromParticipants(base, participants, [])
        }

        property bool motionOn: true
        property bool allowPresence: true
        property real wantedReveal: 1

        AquaPresence {
            id: presence
            scene: root.scene
            actor: actor
            permitted: root.allowPresence
            requestedReveal: root.wantedReveal
            motionEnabled: root.motionOn
            homeEdge: "bottom"
            homeAlong: 0.85
            onStopRequested: actor.stopTravel()
            onResetRequested: (x, y, edge) => actor.resetTo(x, y, edge)
            onHandoffRequested: root.handoffCount++
        }

        AbyssCompanion {
            id: actor
            width: 112; height: 98
            managedPlacement: true
            upright: true
            connectedWater: true
            effectsEnabled: false
            character: "aqua"
            interactive: !presence.retreating
            reveal: presence.renderedReveal
            edge: presence.emergenceEdge
            emergenceEdge: presence.emergenceEdge
            standingAngle: presence.standingAngle
            surfaceSupported: presence.grounded
            motionEnabled: root.motionOn
            appearClip: presence.appearClip
            hideClip: presence.hideClip
            travelEnabled: presence.traveling
            travelMode: presence.mode
            travelDuration: presence.duration
            travelArc: presence.arc
            travelNormalX: presence.normalX
            travelNormalY: presence.normalY
            targetX: presence.targetX
            targetY: presence.targetY
            travelDirection: presence.directionX / Math.max(1, Math.hypot(presence.directionX, presence.directionY))
            travelDirectionY: presence.directionY / Math.max(1, Math.hypot(presence.directionX, presence.directionY))
            onTravelCompleted: presence.arrived()
            onPetted: root.pettedCount++
            onActivated: {
                if (presence.retreating || presence.hiddenUntil > Date.now())
                    return
                presence.registerDirectClick()
            }
        }

        TestCase {
            id: tc
            when: false
            optional: true

            function placeAt(pt) {
                root.motionOn = false
                presence.hiddenUntil = 0
                presence.directClickCount = 0
                presence.lastDirectClickMs = 0
                presence.appear(pt)
                presence.peekIntro = false
                presence.peekOnly = false
                presence.renderedReveal = 1
                wait(30)
                root.motionOn = true
                wait(30)
            }

            function run() {
                try {
                    const droplet = root.named(actor, "aquaLiquidBody")
                    root.check(droplet !== null, "WaterDropletBody must exist inside AbyssCompanion")

                    // ── PART 2: Standing on Dock -> Window appears -> Dock slides down -> Companion stays at exact same X ──
                    for (const contourMode of [false, true]) {
                        root.useContour = contourMode
                        root.desktopHasApps = false
                        root.dockRequestOpen = true
                        root.dockGeometry = { edge: "bottom", progress: 1, surface: { x: 748, y: 998, width: 424, height: 82 } }
                        wait(40)

                        const dockStartPt = Scene.annotate(root.scene, { x: 904, y: 998 - 98 - 2 }, "bottom", "surface", "dock")
                        root.check(dockStartPt.qualified && dockStartPt.grounded && dockStartPt.key === "dock",
                            "Setup (contour=" + contourMode + "): Companion starts standing on Dock")
                        placeAt(dockStartPt)
                        root.check(root.companionOnDock === true && actor.visible && actor.presentation >= 0.99,
                            "Companion standing on Dock must be fully visible (onDock=" + root.companionOnDock + " vis=" + actor.visible + " pres=" + actor.presentation + ")")

                        // Window appears! Dock begins auto-hiding (placementRequest.open -> false, desktopHasApps -> true)
                        root.desktopHasApps = true
                        root.dockRequestOpen = false
                        wait(20)
                        root.check(root.dockExcludedForScene === false,
                            "While standing on closing Dock, _dockExcludedForScene must stay false")

                        // Step-by-step Dock vertical shrink
                        const shrinkSteps = [
                            { edge: "bottom", progress: 0.7, surface: { x: 748, y: 1022, width: 424, height: 58 } },
                            { edge: "bottom", progress: 0.35, surface: { x: 748, y: 1051, width: 424, height: 29 } },
                            { edge: "bottom", progress: 0.0, surface: { x: 748, y: 1080, width: 424, height: 0 } },
                            null
                        ]
                        let prevY = actor.y
                        for (let i = 0; i < shrinkSteps.length; ++i) {
                            root.dockGeometry = shrinkSteps[i]
                            wait(35)
                            root.check(actor.visible && actor.presentation >= 0.99 && !presence.retreating,
                                "Step " + i + " (contour=" + contourMode + "): Companion must NEVER disappear/reappear while riding closing Dock")
                            root.check(Math.abs(presence.targetX - 904) <= (contourMode ? 12 : 1.0),
                                "Step " + i + " (contour=" + contourMode + "): Companion must stay at same Dock X (got " + presence.targetX + ")")
                            root.check(actor.y >= prevY - 0.5,
                                "Step " + i + ": Companion must descend monotonically with Dock")
                            if (i < 2) {
                                root.check(actor.gesture !== "balance",
                                    "Step " + i + ": Calm vertical Dock descent must not trigger balance wobble")
                            }
                            prevY = actor.y
                        }
                        root.check(presence.placement.key === "bottom" && presence.grounded,
                            "After Dock hides (contour=" + contourMode + "), Companion must remain standing on bottom rim at same X, got key=" + presence.placement.key)
                        root.check(root.companionOnDock === false, "After landing on bottom rim, _companionOnDock becomes false")

                        // Now hover-reveal Dock while Window is still open and Companion is NOT on Dock -> Dock excludes & moves Companion cleanly aside!
                        root.dockRequestOpen = true
                        root.dockGeometry = { edge: "bottom", progress: 1, surface: { x: 748, y: 998, width: 424, height: 82 } }
                        wait(40)
                        root.check(root.dockExcludedForScene === true,
                            "Hover-revealing Dock while Window open and Companion on rim must exclude Dock")
                        root.check(presence.placement.key === "bottom" && Scene.clearAt(root.scene, presence.placement),
                            "Hover-revealing Dock must move Companion cleanly beside Dock without overlapping inside it")
                    }

                    // ── PART 2b: Left vertical Dock shrinking calmly -> zero balance wobble + exact same Y on left rim ──
                    root.useContour = false
                    root.desktopHasApps = false
                    root.dockRequestOpen = true
                    root.dockGeometry = { edge: "left", progress: 1, surface: { x: 0, y: 328, width: 86, height: 424 } }
                    wait(40)
                    const leftDockStart = Scene.annotate(root.scene, { x: 88, y: 491 }, "left", "surface", "dock")
                    root.check(leftDockStart.qualified && leftDockStart.grounded && leftDockStart.key === "dock",
                        "Setup: Companion starts standing on left Dock")
                    placeAt(leftDockStart)
                    root.desktopHasApps = true
                    root.dockRequestOpen = false
                    for (const step of [
                        { edge: "left", progress: 0.6, surface: { x: 0, y: 328, width: 55, height: 424 } },
                        { edge: "left", progress: 0.01, surface: { x: 0, y: 328, width: 10.74, height: 424 } },
                        null
                    ]) {
                        root.dockGeometry = step
                        wait(35)
                        root.check(actor.visible && actor.presentation >= 0.99 && !presence.retreating,
                            "Left Dock shrink must keep Companion visible without disappearing")
                        root.check(Math.abs(presence.targetY - 491) <= 1.0,
                            "Left Dock shrink must preserve exact Y (got " + presence.targetY + ")")
                        root.check(actor.gesture !== "balance",
                            "Calm horizontal left Dock descent must not trigger balance wobble")
                    }
                    root.check(presence.placement.key === "left" && Math.abs(presence.targetX - 10) <= 0.5,
                        "After left Dock hides, Companion must settle flush on left rim (x=" + presence.targetX + ")")

                    // ── PART 3: Repeated Companion Clicks -> Dedicated 'shyHide' Animation (zero jump/hop/appear/handoff) ──
                    root.useContour = false
                    root.desktopHasApps = false
                    root.dockRequestOpen = false
                    root.dockGeometry = null
                    wait(30)

                    // Verify AbyssCompanion.containsScenePoint covers the full clickable droplet across all 4 edges (incl. floorAlignment/sideAlignment offsets)
                    for (const edge of ["bottom", "top", "left", "right"]) {
                        placeAt(Scene.edgePoint(root.scene, edge, 0.5))
                        wait(240)
                        for (const localPt of [
                            droplet.mapToItem(null, 38, 86),
                            droplet.mapToItem(null, 38, 6),
                            droplet.mapToItem(null, 6, 46),
                            droplet.mapToItem(null, 70, 46)
                        ]) {
                            root.check(actor.containsScenePoint(localPt),
                                "containsScenePoint must cover full clickable droplet on " + edge + " edge")
                        }
                    }

                    for (const ch of ["aqua", "octo", "dolphin", "shark"]) {
                        actor.character = ch
                        for (const edge of ["bottom", "top", "left", "right"]) {
                            const pt = Scene.edgePoint(root.scene, edge, 0.4)
                            placeAt(pt)
                            root.handoffCount = 0
                            const petsBefore = root.pettedCount

                            // Clicks 1..4 keep Companion present (never hide early)
                            for (let click = 1; click <= 4; ++click) {
                                droplet.reactToTap(38, 46)
                                wait(20)
                                root.check(presence.visitActive && !presence.retreating,
                                    ch + "/" + edge + " click " + click + " must not hide early")
                            }
                            root.check(root.pettedCount === petsBefore + 4, "Clicks 1..4 record normal pets")
                            const petsBeforeFifth = root.pettedCount

                            // 5th click triggers shyHide deterministically!
                            droplet.reactToTap(38, 46)
                            root.check(presence.retreating === true && presence.hideClip === "shyHide",
                                ch + "/" + edge + " click 5 must trigger shyHide retreat immediately")
                            root.check(presence.hiddenUntil > Date.now() + 15000,
                                ch + "/" + edge + " click 5 must set 20-35s hiddenUntil cooldown")
                            root.check(actor.leaving === true && droplet.leaving === true && actor.activeHideClip === "shyHide",
                                ch + "/" + edge + " actor & droplet must enter leaving=true with shyHide")
                            root.check(root.pettedCount === petsBeforeFifth,
                                ch + "/" + edge + " click 5 must NOT trigger petted/hearts/hop bounce")
                            root.check(droplet.reactionPhase === 1 && droplet.reactionLift === 0,
                                ch + "/" + edge + " click 5 must stop reactionBounce immediately (zero hop!)")
                            root.check(root.handoffCount === 0,
                                ch + "/" + edge + " shyHide must NOT trigger species handoff")

                            // Sample animation frames throughout shyHide: monotonic normal >= 0 (ZERO upward jump!)
                            let prevNormal = -1
                            let sampled = 0
                            for (let f = 0; f < 30; ++f) {
                                wait(50)
                                if (actor.presentation > 0.01 && actor.presentation < 0.99) {
                                    sampled++
                                    root.check(actor.motionAction === "shyHide",
                                        ch + "/" + edge + " frame " + f + " motionAction must be shyHide, got " + actor.motionAction)
                                    root.check(actor.emergenceNormal >= 0,
                                        ch + "/" + edge + " shyHide emergenceNormal must stay >= 0 (no jump), got " + actor.emergenceNormal)
                                    root.check(actor.emergenceNormal >= prevNormal - 0.001,
                                        ch + "/" + edge + " shyHide emergenceNormal must advance monotonically")
                                    prevNormal = actor.emergenceNormal
                                    root.check(Math.abs(droplet.modelPitch) <= 30 && Math.abs(droplet.modelRoll) <= 20,
                                        ch + "/" + edge + " shyHide angles must stay bounded")
                                    root.check(droplet.poseScaleX >= 0.6 && droplet.poseScaleY >= 0.6,
                                        ch + "/" + edge + " shyHide scale must stay >= 0.6")
                                    root.check(droplet.reactionLift === 0,
                                        ch + "/" + edge + " shyHide must keep reactionLift === 0 (zero hop)")
                                }
                                if (actor.presentation <= 0.001)
                                    break
                            }
                            tryVerify(() => !actor.visible && actor.presentation <= 0.001, 1500)
                            root.check(sampled >= 3, ch + "/" + edge + " shyHide must play across multiple visible frames, got " + sampled)
                            root.check(!presence.visitActive && !actor.visible && root.handoffCount === 0,
                                ch + "/" + edge + " shyHide must end completely hidden with zero handoff")

                            // Extra click while hidden must NOT wake/appear Companion!
                            actor.activated()
                            wait(30)
                            root.check(!presence.visitActive && !actor.visible,
                                ch + "/" + edge + " clicking while hidden must not trigger appear()")
                        }
                    }

                    // ── PART 3b: Rapid click 2 cancels returningForChat near takeoff edge & mid-flight airborne 5th click hides via nearestWater with shyHide ──
                    actor.character = "aqua"
                    const leftPt = Scene.edgePoint(root.scene, "left", 0.5)
                    placeAt(leftPt)
                    root.check(presence.fastReturnNearHome() === true && presence.returningForChat === true,
                        "Setup: fastReturnNearHome starts chat flight from far edge")
                    wait(110)
                    presence.registerDirectClick() // click 1
                    presence.registerDirectClick() // click 2 -> cancels returningForChat and returns to left edge instead of falling to bottom floor!
                    root.check(presence.returningForChat === false,
                        "Click 2 must cancel returningForChat so rapid clicks stay reachable")
                    root.check(presence.destination.edge === "left",
                        "Click 2 mid-air cancel near left edge must return to left edge, got " + presence.destination.edge)

                    // Mid-flight airborne 5-click (while placement still holds stale grounded takeoff!) -> MUST glide to nearestWater, NEVER hide in mid-air!
                    root.handoffCount = 0
                    placeAt(leftPt)
                    presence.fastReturnNearHome()
                    wait(320)
                    const midFlightPos = presence.position()
                    root.check(Scene.supportAt(root.scene, midFlightPos, presence.emergenceEdge) === null,
                        "Setup: mid-flight Companion is genuinely airborne off any rim")
                    for (let c = 1; c <= 4; ++c)
                        root.check(presence.registerDirectClick() === false, "Mid-flight click " + c + " counts up")
                    root.check(presence.registerDirectClick() === true, "Mid-flight click 5 triggers hideForAWhile('shyHide')")
                    root.check(presence.pendingHideClip === "shyHide" && presence.retreating === true && presence.traveling === true,
                        "Mid-flight click 5 must glide to nearestWater with pendingHideClip='shyHide' instead of ducking into mid-air")
                    tryVerify(() => !presence.traveling && presence.hideClip === "shyHide", 3000)
                    root.check(root.handoffCount === 0 && presence.hideClip === "shyHide" && presence.pendingHideClip === "" && presence.placement.grounded,
                        "Mid-flight click 5 arrival must land on water rim, suppress handoff, and play shyHide")
                    tryVerify(() => !actor.visible && actor.presentation <= 0.001, 2000)

                    // Airborne drop 5-click -> glides to nearestWater, suppresses handoff, uses shyHide!
                    root.handoffCount = 0
                    const airPt = Scene.annotate(root.scene, { x: 900, y: 400 }, "bottom", "drop", "drop")
                    placeAt(airPt)
                    root.check(!presence.placement.grounded, "Setup: airborne placement is not grounded")
                    for (let c = 1; c <= 4; ++c)
                        root.check(presence.registerDirectClick() === false, "Airborne click " + c + " counts up")
                    root.check(presence.registerDirectClick() === true, "Airborne click 5 triggers hideForAWhile('shyHide')")
                    root.check(presence.pendingHideClip === "shyHide" && presence.retreating === true,
                        "Airborne click 5 queues pendingHideClip='shyHide' toward nearestWater")
                    tryVerify(() => !presence.traveling && presence.hideClip === "shyHide", 2500)
                    root.check(root.handoffCount === 0 && presence.hideClip === "shyHide" && presence.pendingHideClip === "",
                        "Airborne click 5 arrival must suppress handoff and play shyHide")
                    tryVerify(() => !actor.visible && actor.presentation <= 0.001, 2000)

                    console.info("COMPANION_BATCH2C_DOCK_AND_SHY_HIDE_PASS", "checks=" + root.checks)
                } catch (err) {
                    console.error("COMPANION_BATCH2C_DOCK_AND_SHY_HIDE_FAIL", err.message, err.stack)
                }
                Qt.quit()
            }
        }

        Timer {
            interval: 100
            running: true
            repeat: false
            onTriggered: tc.run()
        }
    }
}
'''


def check_source_contracts() -> None:
    out_qml = (ROOT / "AlisOutput.qml").read_text(encoding="utf-8")
    for token in (
        "readonly property bool _companionOnDock:",
        "Boolean(root._dockParticipant?.placementRequest?.open)",
        "!root._companionOnDock",
        "function _pointInsideCompanion(scenePt): bool",
        "companion.containsScenePoint(scenePt)",
        "if (!root._pointInsideCompanion(point.scenePosition))",
        "if (companionPresence.registerDirectClick())",
        "companionPresence.directClickCount >= 2",
    ):
        assert token in out_qml, f"AlisOutput.qml missing contract: {token}"
    assert "_dockRestingForScene" not in out_qml, "AlisOutput.qml should not retain dead _dockRestingForScene"

    droplet_qml = (ROOT / "modules/abyss/companion/WaterDropletBody.qml").read_text(encoding="utf-8")
    for token in (
        "property bool leaving: false",
        "if (!root.enabled || root.leaving)",
        "onLeavingChanged:",
        "motionEnabled && !root.leaving && !actionPlayer.active",
    ):
        assert token in droplet_qml, f"WaterDropletBody.qml missing contract: {token}"

    print("COMPANION_BATCH2C_SOURCE_CONTRACTS_PASS")


def run_js_curve_check() -> None:
    res = subprocess.run(
        ["node", "-e", JS_CURVE_CHECK, str(ROOT / "modules/abyss/companion")],
        capture_output=True,
        text=True,
        timeout=20,
    )
    if res.returncode != 0 or "SHY_HIDE_CURVE_CHECK_PASS" not in res.stdout:
        print(res.stdout)
        print(res.stderr)
        sys.exit(1)
    print(res.stdout.strip())


def run_qml_runtime_check() -> None:
    qs = shutil.which("qs")
    if not qs:
        print("SKIP: qs unavailable")
        return

    with tempfile.TemporaryDirectory(prefix="alis-comp-batch2c-") as tmp:
        stage = Path(tmp)
        for entry in ("services", "GlobalStates.qml", "qmldir", "defaults", "translations", "assets", "scripts"):
            if (ALIS_ROOT / entry).exists():
                (stage / entry).symlink_to(ALIS_ROOT / entry)
        (stage / "modules").mkdir()
        for child in (ALIS_ROOT / "modules").iterdir():
            if child.name == "abyss":
                continue
            (stage / "modules" / child.name).symlink_to(child)
        (stage / "modules/abyss").mkdir()
        for child in (ALIS_ROOT / "modules/abyss").iterdir():
            if child.name == "companion":
                continue
            (stage / "modules/abyss" / child.name).symlink_to(child)
        (stage / "modules/abyss/companion").symlink_to(ROOT / "modules/abyss/companion")
        (stage / "shell.qml").write_text(QML_HARNESS, encoding="utf-8")

        env = os.environ.copy()
        env.pop("WAYLAND_DISPLAY", None)
        env.pop("DISPLAY", None)
        env.pop("NIRI_SOCKET", None)
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["QT_QUICK_BACKEND"] = "software"
        env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
        env["QT_QPA_PLATFORMTHEME"] = "generic"
        env["QT_NO_XDG_DESKTOP_PORTAL"] = "1"
        env["XDG_CONFIG_HOME"] = str(stage / "config")
        env["XDG_STATE_HOME"] = str(stage / "state")
        env["XDG_CACHE_HOME"] = str(stage / "cache")
        env["XDG_DATA_HOME"] = "/nonexistent"
        env["XDG_DATA_DIRS"] = "/nonexistent"
        (stage / "config/alis").mkdir(parents=True, exist_ok=True)
        (stage / "config/alis/config.json").write_text(
            (ALIS_ROOT / "defaults/config.json").read_text(encoding="utf-8"), encoding="utf-8"
        )

        res = subprocess.run(
            [qs, "-p", str(stage / "shell.qml"), "--no-color"],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        out = (res.stdout or "") + "\n" + (res.stderr or "")
        if (
            res.returncode != 0
            or "COMPANION_BATCH2C_DOCK_AND_SHY_HIDE_PASS" not in out
            or re.search(
                r"COMPANION_BATCH2C_DOCK_AND_SHY_HIDE_FAIL|ReferenceError:|TypeError:|Binding loop|Unable to assign",
                out,
            )
        ):
            print(out)
            sys.exit(1)
        for line in out.splitlines():
            if "COMPANION_BATCH2C_DOCK_AND_SHY_HIDE_PASS" in line:
                print(line.strip())


if __name__ == "__main__":
    check_source_contracts()
    run_js_curve_check()
    run_qml_runtime_check()
