.pragma library
.import "AquaMotionData.js" as Aqua
.import "OctoMotionData.js" as Octo
.import "CompanionCast.js" as Cast

// Preserve the public aqua IPC/config/history namespace while naming the cast.
// The base curves are authored by Blender, with species turn arcs layered on top.
// Positive `normal` pushes into the water; negative `normal` rises into the air.
var SPECIES_TURN_CLIPS = {
    leap: {
        duration: 2800,
        tracks: {
            eyeOpen: [[0.0, 1.0], [0.10, 0.45], [0.36, 1.0], [0.76, 0.25], [1.0, 0.0]],
            normal: [[0.0, 0.0], [0.10, 0.08], [0.36, -0.78], [0.50, -0.82], [0.74, 0.0], [1.0, 1.20]],
            roll: [[0.0, 0.0], [0.24, -14.0], [0.54, 18.0], [0.82, 6.0], [1.0, 0.0]],
            pitch: [[0.0, 0.0], [0.28, -16.0], [0.68, 22.0], [1.0, 12.0]],
            scaleX: [[0.0, 1.0], [0.10, 1.08], [0.36, 0.92], [0.74, 0.95], [1.0, 1.0]],
            scaleY: [[0.0, 1.0], [0.10, 0.91], [0.36, 1.12], [0.74, 1.06], [1.0, 1.0]]
        }
    },
    breach: {
        duration: 3000,
        tracks: {
            eyeOpen: [[0.0, 1.0], [0.14, 0.35], [0.42, 1.0], [0.80, 0.2], [1.0, 0.0]],
            normal: [[0.0, 0.0], [0.12, 0.08], [0.40, -0.64], [0.58, -0.45], [0.78, 0.10], [1.0, 1.20]],
            roll: [[0.0, 0.0], [0.34, 12.0], [0.68, -12.0], [1.0, 0.0]],
            pitch: [[0.0, 0.0], [0.32, -12.0], [0.75, 16.0], [1.0, 8.0]],
            scaleX: [[0.0, 1.0], [0.12, 1.10], [0.42, 0.93], [0.78, 1.04], [1.0, 1.0]],
            scaleY: [[0.0, 1.0], [0.12, 0.90], [0.42, 1.09], [0.78, 0.96], [1.0, 1.0]]
        }
    },
    glide: {
        duration: 2900,
        tracks: {
            eyeOpen: [[0.0, 1.0], [0.35, 0.6], [0.75, 0.25], [1.0, 0.0]],
            normal: [[0.0, 0.0], [0.24, -0.38], [0.52, -0.32], [0.78, 0.22], [1.0, 1.18]],
            yaw: [[0.0, 0.0], [0.28, 24.0], [0.65, -20.0], [1.0, 0.0]],
            roll: [[0.0, 0.0], [0.28, -14.0], [0.65, 11.0], [1.0, 0.0]],
            scaleX: [[0.0, 1.0], [0.45, 1.05], [1.0, 1.0]],
            scaleY: [[0.0, 1.0], [0.45, 0.95], [1.0, 1.0]]
        }
    },
    stalk: {
        duration: 2900,
        tracks: {
            eyeOpen: [[0.0, 1.0], [0.22, 0.45], [0.55, 0.85], [0.85, 0.15], [1.0, 0.0]],
            normal: [[0.0, 0.0], [0.22, 0.40], [0.52, 0.34], [0.76, 0.56], [1.0, 1.22]],
            yaw: [[0.0, 0.0], [0.28, -22.0], [0.62, 22.0], [1.0, 0.0]],
            roll: [[0.0, 0.0], [0.28, -8.0], [0.62, 8.0], [1.0, 0.0]],
            scaleX: [[0.0, 1.0], [0.40, 1.04], [1.0, 1.0]],
            scaleY: [[0.0, 1.0], [0.40, 0.96], [1.0, 1.0]]
        }
    },
    shyHide: {
        duration: 1200,
        tracks: {
            eyeOpen: [[0.0, 1.0], [0.16, 0.55], [0.38, 0.25], [0.72, 0.08], [1.0, 0.0]],
            normal: [[0.0, 0.0], [0.18, 0.08], [0.42, 0.24], [0.74, 0.72], [1.0, 1.18]],
            yaw: [[0.0, 0.0], [0.16, -16.0], [0.34, 15.0], [0.52, -10.0], [0.78, -4.0], [1.0, 0.0]],
            roll: [[0.0, 0.0], [0.18, -9.0], [0.38, 8.0], [0.62, -5.0], [1.0, 0.0]],
            pitch: [[0.0, 0.0], [0.20, 10.0], [0.48, 16.0], [0.80, 14.0], [1.0, 8.0]],
            scaleX: [[0.0, 1.0], [0.18, 1.08], [0.42, 1.04], [0.76, 0.94], [1.0, 0.88]],
            scaleY: [[0.0, 1.0], [0.18, 0.88], [0.42, 0.90], [0.76, 0.96], [1.0, 0.92]]
        }
    }
}

function retired(action) {
    return ["fall", "faceplant", "buttplant", "fallVanish", "ice", "roll"].includes(action)
}
// Old travel requests still reach their destination using a stable gait.
// A roll requested as a gesture/paired clip remains retired above.
function travelMode(mode) { return mode === "roll" ? "run" : mode }
function sampleTrackKeys(keys, phase) {
    if (!keys || !keys.length) return null
    const t = Math.max(0, Math.min(1, Number(phase) || 0))
    for (let i = 1; i < keys.length; ++i) {
        const a = keys[i - 1], b = keys[i]
        if (t <= b[0]) return a[1] + (b[1] - a[1]) * (t - a[0]) / Math.max(1e-6, b[0] - a[0])
    }
    return keys[keys.length - 1][1]
}
function runtimeLibrary(authored) {
    const clips = {}
    for (const action of Object.keys(authored.clips))
        if (!retired(action)) clips[action] = authored.clips[action]
    for (const extra of Object.keys(SPECIES_TURN_CLIPS))
        if (!clips[extra]) clips[extra] = SPECIES_TURN_CLIPS[extra]
    return {
        clips: clips,
        // Keep the archived Blender curves intact. Direct/legacy requests for
        // a retired action sample neutral channels, never a tipping pose.
        sample: function(action, channel, phase) {
            const clean = retired(action) ? "" : action
            if (clean && SPECIES_TURN_CLIPS[clean]) {
                const track = SPECIES_TURN_CLIPS[clean].tracks[channel]
                if (track) return sampleTrackKeys(track, phase)
                return authored.sample("dive", channel, phase)
            }
            return authored.sample(clean, channel, phase)
        }
    }
}
var aquaRuntime = null
var octoRuntime = null
function forCharacter(character) {
    const base = Cast.meta(character).motionBase
    if (base === "octo") {
        if (!octoRuntime) octoRuntime = runtimeLibrary(Octo)
        return octoRuntime
    }
    if (!aquaRuntime) aquaRuntime = runtimeLibrary(Aqua)
    return aquaRuntime
}
function other(character) { return Cast.nextCharacter(character) }
function name(character) { return Cast.displayName(character) }
