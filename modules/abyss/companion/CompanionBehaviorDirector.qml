pragma ComponentBehavior: Bound
import QtQuick
import "AquaExpressions.js" as Expressions
import "WardrobeAnchors.js" as Anchors
import "WardrobeCatalog.js" as Catalog

// Idle behavior director: executes weighted habits (action, expression, prop,
// look_around, nap, hum) at randomized catalog intervals while idle, pausing
// during drag, travel, turn handoffs, pocket/chat interaction, and reduced motion.
Item {
    id: root
    required property var body
    property string equippedBehavior: "none"
    property bool blocked: false
    property bool powerSaver: false
    property bool motionEnabled: true
    property int minIntervalMsOverride: 0

    // Non-destructive overlay channels read by WaterDropletBody
    property string activeExpression: ""
    property string activeProp: ""
    property real lookGazeX: 0
    property real lookGazeY: 0
    property real lookYaw: 0
    property real lookPitch: 0
    property real energyOffset: 0
    property real humSway: 0
    property bool napping: false
    property bool humming: false

    property int _lastHabitIdx: -1
    property string _currentHabitKind: ""
    property int _lookStep: 0

    signal actionRequested(string actionId)
    signal effectRequested(string burstKind)

    readonly property var visual: Anchors.resolveCatalogVisual(Catalog, "behavior", equippedBehavior)
    readonly property var habits: Array.isArray(visual?.habits) ? visual.habits : []
    readonly property real baseEnergyDelta: Math.max(-0.3, Math.min(0.3, Number(visual?.energy ?? 0)))
    readonly property bool eligible: !!visual && habits.length > 0 && motionEnabled && !blocked && (body?.visible ?? true)

    onEligibleChanged: {
        if (!eligible) {
            clearActiveHabit()
            habitTimer.stop()
        } else {
            energyOffset = baseEnergyDelta
            scheduleNext()
        }
    }

    onEquippedBehaviorChanged: {
        clearActiveHabit()
        _lastHabitIdx = -1
        if (eligible) {
            energyOffset = baseEnergyDelta
            scheduleNext()
        } else {
            energyOffset = 0
            habitTimer.stop()
        }
    }

    function clearActiveHabit(): void {
        habitDurationTimer.stop()
        lookAroundTimer.stop()
        activeExpression = ""
        activeProp = ""
        lookGazeX = 0
        lookGazeY = 0
        lookYaw = 0
        lookPitch = 0
        napping = false
        humming = false
        humSway = 0
        _currentHabitKind = ""
        energyOffset = eligible ? baseEnergyDelta : 0
    }

    function scheduleNext(): void {
        if (!eligible) {
            habitTimer.stop()
            return
        }
        if (minIntervalMsOverride > 0) {
            habitTimer.interval = minIntervalMsOverride
            habitTimer.restart()
            return
        }
        const iv = Array.isArray(visual?.interval) ? visual.interval : [40, 120]
        const minSec = Math.max(20, Math.min(600, Number(iv[0] ?? 40)))
        const maxSec = Math.max(minSec, Math.min(600, Number(iv[1] ?? 120)))
        const span = maxSec - minSec
        let delayMs = (minSec + Math.random() * span) * 1000
        if (powerSaver) delayMs *= 2.4
        habitTimer.interval = Math.round(delayMs)
        habitTimer.restart()
    }

    function _pickWeightedIndex(): int {
        if (habits.length === 0) return -1
        if (habits.length === 1) return 0
        let total = 0
        for (let i = 0; i < habits.length; ++i) {
            if (powerSaver && habits[i].kind === "action") continue
            const w = Math.max(1, Math.min(5, Number(habits[i].weight ?? 1)))
            total += (i === _lastHabitIdx ? w * 0.25 : w)
        }
        if (total <= 0) return 0
        let r = Math.random() * total
        for (let i = 0; i < habits.length; ++i) {
            if (powerSaver && habits[i].kind === "action") continue
            const w = Math.max(1, Math.min(5, Number(habits[i].weight ?? 1)))
            const eff = i === _lastHabitIdx ? w * 0.25 : w
            r -= eff
            if (r <= 0) return i
        }
        return 0
    }

    function triggerNextHabit(): bool {
        if (!eligible) return false
        const idx = _pickWeightedIndex()
        return triggerHabit(idx)
    }

    function triggerHabit(index): bool {
        if (!eligible || index < 0 || index >= habits.length) return false
        clearActiveHabit()
        _lastHabitIdx = index
        const h = habits[index]
        const kind = String(h.kind || "expression")
        const ref = String(h.ref || "").trim()
        _currentHabitKind = kind

        if (kind === "action") {
            if (ref !== "") actionRequested(ref)
            habitDurationTimer.interval = 4200
            habitDurationTimer.restart()
        } else if (kind === "expression") {
            activeExpression = Expressions.names.indexOf(ref) >= 0 ? ref : "happy"
            habitDurationTimer.interval = 3200
            habitDurationTimer.restart()
        } else if (kind === "prop") {
            if (["book", "coffee", "thought", "headphones", "folder", "terminal", "magnifying_glass", "sparkle", "umbrella", "moon", "palette"].includes(ref)) {
                activeProp = ref
            } else {
                activeProp = "sparkle"
            }
            habitDurationTimer.interval = powerSaver ? 5000 : 7500
            habitDurationTimer.restart()
        } else if (kind === "look_around") {
            _lookStep = 0
            _advanceLook()
            lookAroundTimer.restart()
        } else if (kind === "nap") {
            napping = true
            activeExpression = "sleepy"
            energyOffset = Math.max(-0.3, baseEnergyDelta - 0.22)
            habitDurationTimer.interval = powerSaver ? 6000 : 7500
            habitDurationTimer.restart()
        } else if (kind === "hum") {
            humming = true
            activeExpression = "happy"
            if (body?.effectsEnabled && !powerSaver) {
                effectRequested("notes")
            }
            habitDurationTimer.interval = 4200
            habitDurationTimer.restart()
        }
        return true
    }

    function _advanceLook(): void {
        if (!eligible || _currentHabitKind !== "look_around") {
            clearActiveHabit()
            return
        }
        if (_lookStep === 0) {
            lookGazeX = -0.65; lookGazeY = -0.15; lookYaw = -28; lookPitch = -4
        } else if (_lookStep === 1) {
            lookGazeX = 0.65; lookGazeY = -0.10; lookYaw = 24; lookPitch = 4
        } else if (_lookStep === 2) {
            lookGazeX = 0.0; lookGazeY = -0.45; lookYaw = -15; lookPitch = -10
        } else {
            clearActiveHabit()
            scheduleNext()
            return
        }
        _lookStep += 1
    }

    NumberAnimation on humSway {
        running: root.humming && root.motionEnabled
        from: 0; to: 1; duration: 900; loops: Animation.Infinite
        onRunningChanged: if (!running) root.humSway = 0
    }

    Timer {
        id: habitTimer
        repeat: false
        onTriggered: {
            if (!root.triggerNextHabit() && root.eligible)
                root.scheduleNext()
        }
    }

    Timer {
        id: habitDurationTimer
        repeat: false
        onTriggered: {
            root.clearActiveHabit()
            root.scheduleNext()
        }
    }

    Timer {
        id: lookAroundTimer
        interval: 950
        repeat: true
        onTriggered: root._advanceLook()
    }

    Component.onDestruction: clearActiveHabit()
}
