pragma ComponentBehavior: Bound
import QtQuick
import "AquaExpressions.js" as Expressions
import "WardrobeAnchors.js" as Anchors
import "WardrobeCatalog.js" as Catalog

// Generic step sequencer for all 17 action primitives + signature tricks.
// Every primitive begins and ends smoothly at neutral (zero snapping).
Item {
    id: root
    required property var body
    property bool motionEnabled: true
    property real motionScale: 1.0
    property real direction: 1.0

    property bool active: false
    property real progress: 0
    property string activeActionId: ""
    property string activeExpression: ""
    property string pendingEffect: ""
    property int totalDurationMs: 1000

    property var _steps: []
    property var _bounds: []
    property bool _effectFired: false
    property double _lastPlayMs: 0
    property string _lastPlayedKey: ""

    signal effectRequested(string burstKind)
    signal actionFinished(string actionId)

    // Smooth continuous pose outputs (neutral when inactive)
    readonly property var currentSample: _evaluate(active ? progress : 0)
    readonly property real tx: currentSample.tx
    readonly property real ty: currentSample.ty
    readonly property real scaleX: currentSample.scaleX
    readonly property real scaleY: currentSample.scaleY
    readonly property real rotZ: currentSample.rotZ
    readonly property real yaw: currentSample.yaw
    readonly property real pitch: currentSample.pitch
    readonly property real roll: currentSample.roll
    readonly property real energyBoost: currentSample.energyBoost

    function _neutral(): var {
        return { tx: 0, ty: 0, scaleX: 1, scaleY: 1, rotZ: 0, yaw: 0, pitch: 0, roll: 0, energyBoost: 0 }
    }

    function _easeInOut(t): real {
        const u = Math.max(0, Math.min(1, t))
        return u * u * (3 - 2 * u)
    }

    function _samplePrimitive(prim, p, amt, cnt): var {
        const out = _neutral()
        const u = Math.max(0, Math.min(1, p))
        const dir = Math.abs(direction) > 0.05 ? (direction < 0 ? -1 : 1) : 1
        const c1Env = 0.5 - 0.5 * Math.cos(u * Math.PI * 2) // zero value & zero slope at 0 and 1
        const arcEnv = Math.sin(u * Math.PI)
        const cyc = u * cnt * Math.PI * 2

        if (prim === "hop") {
            const sub = (u * cnt) % 1
            if (sub < 0.16) {
                const k = Math.sin((sub / 0.16) * Math.PI)
                out.ty = 1.5 * amt * k
                out.scaleX = 1 + 0.08 * amt * k
                out.scaleY = 1 - 0.08 * amt * k
            } else if (sub < 0.80) {
                const k = Math.sin(((sub - 0.16) / 0.64) * Math.PI)
                out.ty = -13.5 * amt * k
                out.scaleX = 1 - 0.05 * amt * k
                out.scaleY = 1 + 0.07 * amt * k
            } else {
                const k = Math.sin(((sub - 0.80) / 0.20) * Math.PI)
                out.ty = 1.2 * amt * k
                out.scaleX = 1 + 0.07 * amt * k
                out.scaleY = 1 - 0.07 * amt * k
            }
            out.energyBoost = 0.25 * arcEnv
        } else if (prim === "spin") {
            out.yaw = cnt * 360 * _easeInOut(u) * dir
            out.ty = -4.0 * amt * arcEnv
            out.scaleX = 1 - 0.04 * amt * arcEnv
            out.scaleY = 1 + 0.05 * amt * arcEnv
            out.energyBoost = 0.3 * arcEnv
        } else if (prim === "flip") {
            out.rotZ = cnt * 360 * _easeInOut(u) * dir
            out.ty = -12.0 * amt * arcEnv
            out.scaleX = 1 - 0.05 * amt * arcEnv
            out.scaleY = 1 + 0.06 * amt * arcEnv
            out.energyBoost = 0.35 * arcEnv
        } else if (prim === "twirl") {
            out.yaw = cnt * 360 * _easeInOut(u) * dir
            out.roll = 10 * amt * Math.sin(cyc) * arcEnv
            out.ty = -7.5 * amt * arcEnv
            out.energyBoost = 0.28 * arcEnv
        } else if (prim === "wiggle") {
            const w = Math.sin(cyc) * arcEnv
            out.roll = 13 * amt * w
            out.tx = 3.5 * amt * w
            out.scaleX = 1 + 0.05 * amt * Math.cos(cyc) * arcEnv
            out.scaleY = 1 - 0.04 * amt * Math.cos(cyc) * arcEnv
            out.energyBoost = 0.25 * arcEnv
        } else if (prim === "bounce") {
            const sub = (u * cnt) % 1
            const b = Math.sin(sub * Math.PI)
            out.ty = -10.5 * amt * b
            const squash = Math.max(0, 1 - b * 2.2) * arcEnv
            out.scaleX = 1 + 0.10 * amt * squash - 0.03 * amt * b
            out.scaleY = 1 - 0.10 * amt * squash + 0.04 * amt * b
            out.energyBoost = 0.22 * arcEnv
        } else if (prim === "glide") {
            const s = Math.sin(cyc) * arcEnv
            const c = Math.cos(cyc) * arcEnv
            out.tx = 11.0 * amt * s * dir
            out.ty = -6.5 * amt * arcEnv
            out.yaw = 18.0 * amt * c * dir
            out.roll = -10.0 * amt * s * dir
            out.energyBoost = 0.32 * arcEnv
        } else if (prim === "shake") {
            const f = Math.sin(u * cnt * Math.PI * 4) * arcEnv
            out.tx = 4.2 * amt * f
            out.yaw = 13.0 * amt * f
            out.roll = 6.5 * amt * Math.cos(u * cnt * Math.PI * 4) * arcEnv
            out.energyBoost = 0.35 * arcEnv
        } else if (prim === "nod") {
            const n = 0.5 - 0.5 * Math.cos(cyc)
            out.pitch = 16.0 * amt * n
            out.ty = 2.4 * amt * n
            out.scaleY = 1 - 0.05 * amt * n
            out.scaleX = 1 + 0.03 * amt * n
        } else if (prim === "sway") {
            const s = Math.sin(cyc) * arcEnv
            out.roll = 10.5 * amt * s
            out.tx = 4.2 * amt * s
            out.yaw = 8.0 * amt * s
            out.energyBoost = 0.15 * arcEnv
        } else if (prim === "stretch") {
            out.scaleY = 1 + 0.15 * amt * c1Env
            out.scaleX = 1 - 0.09 * amt * c1Env
            out.ty = -3.8 * amt * c1Env
        } else if (prim === "squash") {
            out.scaleX = 1 + 0.15 * amt * c1Env
            out.scaleY = 1 - 0.13 * amt * c1Env
            out.ty = 3.2 * amt * c1Env
        } else if (prim === "dash") {
            out.tx = 14.0 * amt * arcEnv * dir
            out.roll = 11.0 * amt * Math.sin(u * Math.PI * 2) * dir
            out.yaw = 20.0 * amt * arcEnv * dir
            out.scaleX = 1 + 0.07 * amt * Math.sin(u * Math.PI * 2)
            out.energyBoost = 0.38 * arcEnv
        } else if (prim === "float") {
            out.ty = -10.5 * amt * arcEnv + 1.8 * Math.sin(u * Math.PI * 4) * arcEnv
            out.pitch = -5.5 * amt * arcEnv
            out.roll = 4.5 * amt * Math.sin(u * Math.PI * 2) * arcEnv
            out.energyBoost = 0.18 * arcEnv
        } else if (prim === "bow") {
            out.pitch = 24.0 * amt * c1Env
            out.ty = 2.6 * amt * c1Env
            out.scaleY = 1 - 0.06 * amt * c1Env
            out.scaleX = 1 + 0.05 * amt * c1Env
        } else if (prim === "wave") {
            out.ty = -5.5 * amt * arcEnv
            out.roll = -8.0 * amt * arcEnv + 6.5 * amt * Math.sin(cyc) * arcEnv
            out.yaw = -14.0 * amt * arcEnv
            out.energyBoost = 0.34 * arcEnv
        } else if (prim === "dance") {
            const groove = Math.sin(cyc) * arcEnv
            const beat = Math.abs(Math.sin(cyc)) * arcEnv
            out.ty = -7.5 * amt * beat
            out.roll = 11.0 * amt * groove
            out.yaw = 14.0 * amt * Math.cos(cyc) * arcEnv
            out.scaleX = 1 + 0.07 * amt * Math.cos(cyc * 2) * arcEnv
            out.scaleY = 1 - 0.07 * amt * Math.cos(cyc * 2) * arcEnv
            out.energyBoost = 0.40 * arcEnv
        }
        return out
    }

    function _evaluate(t): var {
        if (!active || _steps.length === 0) return _neutral()
        const u = Math.max(0, Math.min(1, t))
        for (let i = 0; i < _steps.length; ++i) {
            const b = _bounds[i]
            if (u <= b.end || i === _steps.length - 1) {
                const span = Math.max(1e-5, b.end - b.start)
                const localP = Math.max(0, Math.min(1, (u - b.start) / span))
                const st = _steps[i]
                const amt = Math.max(0.3, Math.min(1.6, Number(st.amount ?? 1.0))) * Math.max(0.5, Math.min(1.5, motionScale))
                const cnt = Math.max(1, Math.round(Number(st.count ?? 1)))
                return _samplePrimitive(String(st.prim || "hop"), localP, amt, cnt)
            }
        }
        return _neutral()
    }

    function play(idOrVisual): bool {
        if (!motionEnabled) {
            stop()
            return false
        }
        const key = typeof idOrVisual === "string" ? String(idOrVisual).trim() : ""
        if (key === "none") return false
        const now = Date.now()
        // Prevent duplicate back-to-back trigger from simultaneous actionSeq + trickSeq + preview.triggerTrick calls
        if (active && key !== "" && key === _lastPlayedKey && (now - _lastPlayMs) < 60) {
            return true
        }
        const visual = (idOrVisual && typeof idOrVisual === "object")
            ? idOrVisual
            : Anchors.resolveCatalogVisual(Catalog, "action", key)
        if (!visual || !Array.isArray(visual.steps) || visual.steps.length === 0) {
            return false
        }

        const rawSteps = visual.steps
        let sumDur = 0
        const durations = []
        for (let i = 0; i < rawSteps.length; ++i) {
            const d = Math.max(120, Math.round(Number(rawSteps[i].duration ?? 500)))
            durations.push(d)
            sumDur += d
        }
        const scaleDur = sumDur > 4000 ? (4000 / sumDur) : 1.0
        const clampedTotal = Math.max(200, Math.min(4000, Math.round(sumDur * scaleDur)))

        const bounds = []
        let acc = 0
        for (let i = 0; i < durations.length; ++i) {
            const start = acc / sumDur
            acc += durations[i]
            bounds.push({ start: start, end: acc / sumDur })
        }

        const rawExpr = String(visual.expression || "").trim()
        const resolvedExpr = rawExpr === "" ? "" : (Expressions.names.indexOf(rawExpr) >= 0 ? rawExpr : "happy")

        seqAnim.stop()
        _steps = rawSteps
        _bounds = bounds
        totalDurationMs = clampedTotal
        activeActionId = key
        activeExpression = resolvedExpr
        pendingEffect = String(visual.effect || "").trim()
        _effectFired = false
        _lastPlayMs = now
        _lastPlayedKey = key
        progress = 0
        active = true
        seqAnim.restart()
        return true
    }

    function stop(): void {
        seqAnim.stop()
        active = false
        progress = 0
        activeActionId = ""
        activeExpression = ""
        pendingEffect = ""
        _effectFired = false
        _steps = []
        _bounds = []
    }

    onProgressChanged: {
        if (active && !_effectFired && pendingEffect !== "" && progress >= 0.14) {
            _effectFired = true
            effectRequested(pendingEffect)
        }
    }

    onMotionEnabledChanged: if (!motionEnabled) stop()

    NumberAnimation {
        id: seqAnim
        target: root
        property: "progress"
        from: 0
        to: 1
        duration: root.totalDurationMs
        easing.type: Easing.Linear
        onFinished: {
            const finishedId = root.activeActionId
            root.active = false
            root.progress = 0
            root.activeActionId = ""
            root.activeExpression = ""
            root.pendingEffect = ""
            root.actionFinished(finishedId)
        }
    }
}
