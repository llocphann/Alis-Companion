.pragma library

// Canonical roster metadata for all 6 Alis desktop companions.
var ORDER = ["aqua", "octo", "dolphin", "whale", "manta", "shark"]

var METADATA = {
    aqua: {
        id: "aqua",
        name: "Aqua",
        title: "Dew Sprite",
        motionBase: "aqua",
        accent: "#38bdf8",
        secondary: "#bae6fd",
        cursorAccent: "#38bdf8",
        footContactOffset: 31.5,
        turnExitClip: "pulled",
        turnEntryClip: "emerge",
        signatureTrick: "prismatic_splash",
        signatureLabel: "Prismatic Splash",
        defaultAura: "bubbles",
        unlockXp: 0,
        masteryBonus: "+2 XP when chatting",
        faceOffsetX: 0,
        faceOffsetY: 0,
        faceScale: 1.0,
        summary: "Playful sky-blue droplet sprite who cheers on coding and quick study bursts."
    },
    octo: {
        id: "octo",
        name: "Octo",
        title: "Inky Takopi",
        motionBase: "octo",
        accent: "#a855f7",
        secondary: "#fbcfe8",
        cursorAccent: "#fb7185",
        footContactOffset: 28.5,
        turnExitClip: "sink",
        turnEntryClip: "emerge",
        signatureTrick: "tentacle_drum",
        signatureLabel: "Tentacle Boogie",
        defaultAura: "biolum",
        unlockXp: 0,
        masteryBonus: "+2 XP on terminal and build flow",
        faceOffsetX: 3.8,
        faceOffsetY: -1.6,
        faceScale: 0.9,
        summary: "Cheeky chibi octopus with pastel suction pads, bouncy tentacles, and dry wit."
    },
    dolphin: {
        id: "dolphin",
        name: "Finn",
        title: "Sonar Dolphin",
        motionBase: "aqua",
        accent: "#06b6d4",
        secondary: "#a5f3fc",
        cursorAccent: "#22d3ee",
        footContactOffset: 30.0,
        turnExitClip: "leap",
        turnEntryClip: "emerge",
        signatureTrick: "sonar_flip",
        signatureLabel: "Sonic Backflip",
        defaultAura: "bubbles",
        unlockXp: 0,
        masteryBonus: "+10% Study XP",
        faceOffsetX: 0,
        faceOffsetY: 1.5,
        faceScale: 0.88,
        summary: "Acrobatic aqua dolphin who celebrates streaks with sonar rings and joyful flips."
    },
    whale: {
        id: "whale",
        name: "Moby",
        title: "Cozy Whale",
        motionBase: "aqua",
        accent: "#3b82f6",
        secondary: "#bfdbfe",
        cursorAccent: "#60a5fa",
        footContactOffset: 31.0,
        turnExitClip: "breach",
        turnEntryClip: "emerge",
        signatureTrick: "rainbow_spout",
        signatureLabel: "Rainbow Spout",
        defaultAura: "aurora",
        unlockXp: 0,
        masteryBonus: "+10% Deep Focus XP",
        faceOffsetX: 0,
        faceOffsetY: -2.0,
        faceScale: 0.9,
        summary: "Plump cozy whale with a pleated tummy, tiny spout fountain, and warm hums."
    },
    manta: {
        id: "manta",
        name: "Raya",
        title: "Starlight Manta",
        motionBase: "aqua",
        accent: "#8b5cf6",
        secondary: "#ddd6fe",
        cursorAccent: "#a78bfa",
        footContactOffset: 29.5,
        turnExitClip: "glide",
        turnEntryClip: "emerge",
        signatureTrick: "constellation_glide",
        signatureLabel: "Constellation Glide",
        defaultAura: "starlight",
        unlockXp: 0,
        masteryBonus: "+10% Planner XP",
        faceOffsetX: 0,
        faceOffsetY: -6.5,
        faceScale: 0.86,
        summary: "Serene starry-winged manta ray gliding smoothly over late-night sessions."
    },
    shark: {
        id: "shark",
        name: "Chomp",
        title: "Chibi Shark",
        motionBase: "aqua",
        accent: "#64748b",
        secondary: "#e2e8f0",
        cursorAccent: "#94a3b8",
        footContactOffset: 30.5,
        turnExitClip: "stalk",
        turnEntryClip: "emerge",
        signatureTrick: "chomp_spin",
        signatureLabel: "Chomp Whirl",
        defaultAura: "biolum",
        unlockXp: 0,
        masteryBonus: "+10% Workout XP",
        faceOffsetX: 0,
        faceOffsetY: 1.5,
        faceScale: 0.88,
        summary: "Plushie soft-hearted mini shark cheering on workouts and bold refactors."
    }
}

function ids() {
    return ORDER.slice()
}

function isValid(character) {
    return Object.prototype.hasOwnProperty.call(METADATA, String(character || "").trim().toLowerCase())
}

function normalize(character) {
    const key = String(character || "").trim().toLowerCase()
    return isValid(key) ? key : "aqua"
}

function meta(character) {
    return METADATA[normalize(character)]
}

function displayName(character) {
    return meta(character).name
}

function isMarineCustom(character) {
    const key = normalize(character)
    return key === "dolphin" || key === "whale" || key === "manta" || key === "shark"
}

function cursorAccent(character) {
    return meta(character).cursorAccent
}

function footContactOffset(character) {
    return meta(character).footContactOffset
}

function turnExitClip(character) {
    return meta(character).turnExitClip
}

function nextCharacter(current, unlockedList) {
    const key = normalize(current)
    const pool = Array.isArray(unlockedList) && unlockedList.length > 0
        ? unlockedList.map(normalize).filter((v, i, a) => a.indexOf(v) === i)
        : ORDER
    if (pool.length <= 1) return key === "octo" ? "aqua" : "octo"
    const idx = pool.indexOf(key)
    return pool[(idx >= 0 ? idx + 1 : 0) % pool.length]
}

function optionsList() {
    return ORDER.map(id => {
        const m = METADATA[id]
        return {
            displayName: m.name,
            value: id
        }
    })
}
