.pragma library

var personalities = ["calm", "balanced", "energetic"]
var frequencies = ["always", "frequent", "occasional", "rare"]
// Preserve the persisted "quality" tier and add an explicit higher tier.
// The settings labels are Performance, Balanced and Quality respectively.
var qualities = ["performance", "quality", "detailed"]
var characters = ["aqua", "octo", "dolphin", "whale", "manta", "shark"]

function defaults() {
    return {
        enabled: false, character: "aqua", alternateCompanions: false,
        contextEnabled:false,contextFocusEnabled:false,contextAiEnabled:false,
        ambientEnabled:true,ambientFocusEnabled:false,ambientBatteryEnabled:true,ambientMediaEnabled:true,
        ambientLiveliness:"balanced",
        pocketEnabled:true,
        output: "", edge: "auto", along: 0.72, size: 1,
        interactive: true, soundEnabled: false, personality: "balanced",
        appearanceFrequency: "always", animationsEnabled: true,
        effectsEnabled: true, hideInFullscreen: false, renderQuality: "quality", autoQuality: false,
        translucency: 0.16, exploreFeatures: true
    }
}

function bounded(value, fallback, minimum, maximum) {
    return typeof value === "number" && Number.isFinite(value)
        ? Math.max(minimum, Math.min(maximum, value)) : fallback
}

function normalize(options) {
    const source = options ?? {}
    const result = defaults()
    for (const key of ["enabled", "alternateCompanions", "interactive", "soundEnabled", "animationsEnabled", "effectsEnabled", "hideInFullscreen", "exploreFeatures", "autoQuality", "contextEnabled", "contextFocusEnabled", "contextAiEnabled", "ambientEnabled", "ambientFocusEnabled", "ambientBatteryEnabled", "ambientMediaEnabled", "pocketEnabled"])
        if (typeof source[key] === "boolean") result[key] = source[key]
    const rawChar = typeof source.character === "string" ? source.character.trim().toLowerCase() : ""
    result.character = characters.indexOf(rawChar) >= 0 ? rawChar : "aqua"
    result.output = typeof source.output === "string" ? source.output.trim() : ""
    result.edge = ["auto", "top", "right", "bottom", "left"].includes(source.edge) ? source.edge : "auto"
    result.along = bounded(source.along, result.along, 0.08, 0.92)
    result.size = bounded(source.size, result.size, 0.5, 1.25)
    result.translucency = bounded(source.translucency, result.translucency, 0, 0.35)
    result.personality = personalities.includes(source.personality) ? source.personality : "balanced"
    result.ambientLiveliness = ["quiet", "balanced", "lively"].includes(source.ambientLiveliness) ? source.ambientLiveliness : "balanced"
    result.appearanceFrequency = frequencies.includes(source.appearanceFrequency) ? source.appearanceFrequency : "always"
    result.renderQuality = qualities.includes(source.renderQuality) ? source.renderQuality : "quality"
    return result
}

function motionScale(personality) {
    return personality === "calm" ? 0.55 : personality === "energetic" ? 1.35 : 1
}

function renderTier(quality, shellQuality) {
    return quality === "performance" ? 0 : quality === "detailed" ? 2 : 1
}
