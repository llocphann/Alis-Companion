import QtQuick
import Quickshell
import Quickshell.Io
import qs.services
import "AquaExpressions.js" as Expressions
import "AquaPreferences.js" as Preferences

Item {
    id: root

    property string binaryPath: Quickshell.env("ALIS_COMPANIOND") ?? ""
    property bool useNativeDispatcher: false
    readonly property string nativeDispatchPath: AlisCompanion.packageRoot + "/scripts/native-dispatch"
    readonly property var backendCommand: binaryPath.length > 0
        ? [binaryPath]
        : useNativeDispatcher ? [nativeDispatchPath, "companion"] : []
    readonly property bool backendEnabled: backendCommand.length > 0
    property bool ready: false
    property bool requestedVisible: false
    property string personality: "balanced"
    property string appearanceFrequency: "always"
    property bool idlePaused: false
    // Four bounded retries per unstable spell (500, 1000, 2000, 4000 ms).
    // Stable initial handshakes reset the budget only after 30 seconds.
    property int restartAttempts: 0
    readonly property int maxRestartAttempts: 4
    property int outboundSeq: 0
    property double inboundSeq: 0

    property string visibility: "hidden"
    property string mood: "calm"
    property string activity: "idle"
    property string expression: "idle"
    property real energy: 0
    property real gazeX: 0
    property real gazeY: 0
    property real squash: 0
    property real stretch: 0
    property real lean: 0
    property real tip: 0
    property real ripple: 0
    property real eyeOpen: 1
    property real mouthCurve: 0.12
    property real pulse: 0
    property double travelId: 0
    property real travelTarget: 0.5

    signal stateAccepted(double sequence)

    function boundedNumber(value, fallback, minimum, maximum) {
        const number = Number(value)
        if (!Number.isFinite(number))
            return fallback
        return Math.max(minimum, Math.min(maximum, number))
    }

    function resetState() {
        root.ready = false
        root.requestedVisible = false
        root.outboundSeq = 0
        root.inboundSeq = 0
        root.visibility = "hidden"
        root.mood = "calm"
        root.activity = "idle"
        root.expression = "idle"
        root.energy = 0
        root.gazeX = 0
        root.gazeY = 0
        root.squash = 0
        root.stretch = 0
        root.lean = 0
        root.tip = 0
        root.ripple = 0
        root.eyeOpen = 1
        root.mouthCurve = 0.12
        root.pulse = 0
        root.travelId = 0
        root.travelTarget = 0.5
    }

    function scheduleRestart() {
        if (!root.backendEnabled || backendProcess.running || restartTimer.running
                || root.restartAttempts >= root.maxRestartAttempts)
            return
        restartTimer.interval = 500 * Math.pow(2, root.restartAttempts)
        root.restartAttempts += 1
        restartTimer.restart()
    }

    function sendEvent(eventName, activeValue) {
        if (!root.backendEnabled || !backendProcess.running || !root.ready)
            return false

        root.outboundSeq += 1
        const message = {
            "v": 1,
            "seq": root.outboundSeq,
            "type": "event",
            "event": eventName
        }
        if (activeValue !== undefined)
            message.active = !!activeValue

        backendProcess.write(JSON.stringify(message) + "\n")
        return true
    }

    function show() {
        root.requestedVisible = true
        if (root.ready)
            root.sendEvent("show")
    }

    function sendPreferences() {
        if (!root.backendEnabled || !backendProcess.running || !root.ready
                || !Preferences.personalities.includes(root.personality)
                || !Preferences.frequencies.includes(root.appearanceFrequency))
            return false
        root.outboundSeq += 1
        backendProcess.write(JSON.stringify({
            v: 1, seq: root.outboundSeq, type: "preferences",
            personality: root.personality, appearance_frequency: root.appearanceFrequency
        }) + "\n")
        return true
    }

    onPersonalityChanged: root.sendPreferences()
    onAppearanceFrequencyChanged: root.sendPreferences()
    onIdlePausedChanged: if (root.ready) root.sendEvent("idle_pause", root.idlePaused)

    // Called by a future local model adapter after its structured-output
    // validation. Only a finite expression vocabulary reaches the renderer.
    function sendIntent(expression, intensity, ttlMs) {
        if (!root.backendEnabled || !backendProcess.running || !root.ready
                || !Expressions.names.includes(expression)
                || typeof intensity !== "number" || !Number.isFinite(intensity)
                || intensity < 0 || intensity > 1
                || !Number.isInteger(ttlMs) || ttlMs < 250 || ttlMs > 10000)
            return false
        root.outboundSeq += 1
        backendProcess.write(JSON.stringify({
            v: 1, seq: root.outboundSeq, type: "intent",
            expression: expression, intensity: intensity, ttl_ms: ttlMs
        }) + "\n")
        return true
    }

    function hide() {
        root.requestedVisible = false
        if (root.ready)
            root.sendEvent("hide")
    }

    function acceptLine(line) {
        // A late line from a disabled/terminated child must never restore
        // readiness or make the host visible after configuration changed.
        if (!root.backendEnabled || !backendProcess.running || !line
                || line.length > 8192)
            return

        let message
        try {
            message = JSON.parse(line)
        } catch (_error) {
            return
        }

        const sequence = Number(message.seq)
        if (message.v !== 1 || message.type !== "state"
                || !Number.isFinite(sequence) || sequence <= root.inboundSeq)
            return

        const body = message.body ?? {}
        const face = message.face ?? {}
        const gaze = Array.isArray(message.gaze) ? message.gaze : [0, 0]
        const wasReady = root.ready

        root.inboundSeq = sequence
        root.visibility = ["hidden", "peeking", "present"].includes(message.visibility)
            ? message.visibility : root.visibility
        root.mood = typeof message.mood === "string" ? message.mood : root.mood
        root.activity = typeof message.activity === "string" ? message.activity : root.activity
        root.expression = Expressions.resolve(message.expression, root.mood, root.activity)
        root.energy = root.boundedNumber(message.energy, root.energy, 0, 1)
        root.gazeX = root.boundedNumber(gaze[0], root.gazeX, -1, 1)
        root.gazeY = root.boundedNumber(gaze[1], root.gazeY, -1, 1)
        root.squash = root.boundedNumber(body.squash, root.squash, -1, 1)
        root.stretch = root.boundedNumber(body.stretch, root.stretch, -1, 1)
        root.lean = root.boundedNumber(body.lean, root.lean, -1, 1)
        root.tip = root.boundedNumber(body.tip, root.tip, -1, 1)
        root.ripple = root.boundedNumber(body.ripple, root.ripple, 0, 1)
        root.eyeOpen = root.boundedNumber(face.eye, root.eyeOpen, 0.05, 1)
        root.mouthCurve = root.boundedNumber(face.mouth, root.mouthCurve, -1, 1)
        root.pulse = root.boundedNumber(message.pulse, root.pulse, 0, 1)
        root.travelTarget = root.boundedNumber(message.travel_target, root.travelTarget, 0, 1)
        if (message.visibility === "hidden") root.travelId = 0
        else if (Number.isSafeInteger(message.travel_id) && message.travel_id >= root.travelId)
            root.travelId = message.travel_id
        root.ready = true
        if (!wasReady)
            stableConnectionTimer.restart()
        root.stateAccepted(sequence)

        if (!wasReady)
            Qt.callLater(() => {
                root.sendPreferences()
                if (root.requestedVisible) root.sendEvent("show")
                if (root.idlePaused) root.sendEvent("idle_pause", true)
            })
    }

    onBackendEnabledChanged: {
        restartTimer.stop()
        stableConnectionTimer.stop()
        root.restartAttempts = 0
        if (root.backendEnabled) {
            backendProcess.running = true
        } else {
            if (backendProcess.running)
                backendProcess.running = false
            root.resetState()
        }
    }

    Component.onCompleted: {
        if (root.backendEnabled)
            backendProcess.running = true
    }

    Timer {
        id: restartTimer
        repeat: false
        interval: 500
        onTriggered: {
            if (root.backendEnabled && !backendProcess.running)
                backendProcess.running = true
        }
    }

    Timer {
        id: stableConnectionTimer
        repeat: false
        interval: 30000
        onTriggered: {
            if (root.backendEnabled && backendProcess.running && root.ready)
                root.restartAttempts = 0
        }
    }

    Process {
        id: backendProcess
        running: false
        stdinEnabled: true
        command: root.backendCommand

        stdout: SplitParser {
            onRead: line => root.acceptLine(line)
        }

        onRunningChanged: {
            if (!running) {
                root.ready = false
                root.inboundSeq = 0
                stableConnectionTimer.stop()
                root.scheduleRestart()
            }
        }

        onExited: (_exitCode, _exitStatus) => {
            root.ready = false
            root.inboundSeq = 0
            stableConnectionTimer.stop()
            root.scheduleRestart()
        }
    }
}
