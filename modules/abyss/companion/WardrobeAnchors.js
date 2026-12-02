.pragma library
.import "CompanionCast.js" as Cast

// Per-species 3D attachment anchors (model pixel units relative to center 38, 46.14)
// plus legacy id/template/action fallbacks so renderers remain backwards compatible
// with pre-WardrobeCatalog ids and direct template/burst/trick previews.

var ANCHORS = {
    aqua: {
        crown: { x: 0, y: 27.5, z: 3, scale: 0.84, tilt: 0 },
        brow: { x: 0, y: 21.5, z: 8, width: 34, scale: 0.86 },
        halo: { x: 0, y: 40.0, z: 0, scale: 0.90 },
        ear: { x: 24, y: 3, z: 4, scale: 0.94 },
        clip: { x: -13.5, y: 18.0, z: 14, rot: -26 },
        neck: { x: 0, y: -20.5, z: 20, width: 47, scale: 0.94 },
        belly: { x: 0, y: -21.5, z: 18, width: 50, height: 14, scale: 0.92 },
        back: { x: 0, y: -6, z: -18, width: 66, scale: 0.96 },
        auraY: 46.0,
        auraRx: 40,
        auraRy: 30
    },
    octo: {
        crown: { x: 0, y: 36.2, z: 2, scale: 0.92, tilt: 0 },
        brow: { x: 0, y: 28.5, z: 12, width: 44, scale: 0.94 },
        halo: { x: 0, y: 44.5, z: 0, scale: 0.94 },
        ear: { x: 25.5, y: 10, z: 4, scale: 0.96 },
        clip: { x: -16.0, y: 30.0, z: 16, rot: -22 },
        neck: { x: 0, y: -17.5, z: 19, width: 43, scale: 0.88 },
        belly: { x: 0, y: -22.5, z: 16, width: 45, height: 14, scale: 0.86 },
        back: { x: 0, y: 2, z: -18, width: 64, scale: 0.94 },
        auraY: 43.0,
        auraRx: 39,
        auraRy: 30
    },
    dolphin: {
        crown: { x: -3.2, y: 26.2, z: 12, scale: 0.88, tilt: -5 },
        brow: { x: -1.5, y: 21.0, z: 15, width: 42, scale: 0.90 },
        halo: { x: 0, y: 39.5, z: 0, scale: 0.92 },
        ear: { x: 24.5, y: 1, z: 4, scale: 0.92 },
        clip: { x: -15.0, y: 22.0, z: 16, rot: -22 },
        neck: { x: 0, y: -18.5, z: 20, width: 45, scale: 0.92 },
        belly: { x: 0, y: -22.5, z: 18, width: 49, height: 15, scale: 0.94 },
        back: { x: 0, y: -2, z: -18, width: 64, scale: 0.94 },
        auraY: 46.0,
        auraRx: 41,
        auraRy: 30
    },
    whale: {
        crown: { x: 0, y: 25.2, z: 4, scale: 0.96, tilt: 0 },
        brow: { x: 0, y: 18.8, z: 14, width: 50, scale: 1.00 },
        halo: { x: 0, y: 36.5, z: 0, scale: 0.96 },
        ear: { x: 28.0, y: -1, z: 4, scale: 1.00 },
        clip: { x: -18.0, y: 20.0, z: 18, rot: -20 },
        neck: { x: 0, y: -18.2, z: 22, width: 52, scale: 1.06 },
        belly: { x: 0, y: -23.0, z: 20, width: 56, height: 15, scale: 1.08 },
        back: { x: 0, y: -3, z: -18, width: 68, scale: 1.02 },
        auraY: 47.0,
        auraRx: 43,
        auraRy: 30
    },
    manta: {
        crown: { x: 0, y: 18.2, z: 6, scale: 0.78, tilt: 0 },
        brow: { x: 0, y: 13.5, z: 14, width: 35, scale: 0.80 },
        halo: { x: 0, y: 30.5, z: 0, scale: 0.84 },
        ear: { x: 21.0, y: 1, z: 4, scale: 0.84 },
        clip: { x: -12.0, y: 16.0, z: 14, rot: -20 },
        neck: { x: 0, y: -11.0, z: 18, width: 32, scale: 0.72 },
        belly: { x: 0, y: -15.0, z: 16, width: 34, height: 12, scale: 0.68 },
        back: { x: 0, y: -2, z: -16, width: 58, scale: 0.86 },
        auraY: 47.0,
        auraRx: 44,
        auraRy: 28
    },
    shark: {
        crown: { x: -3.2, y: 25.8, z: 12, scale: 0.90, tilt: -5 },
        brow: { x: -1.5, y: 20.5, z: 15, width: 43, scale: 0.92 },
        halo: { x: 0, y: 42.0, z: 0, scale: 0.92 },
        ear: { x: 25.0, y: 1, z: 4, scale: 0.94 },
        clip: { x: -16.0, y: 21.0, z: 17, rot: -22 },
        neck: { x: 0, y: -20.5, z: 20, width: 47, scale: 0.94 },
        belly: { x: 0, y: -22.5, z: 18, width: 51, height: 15, scale: 0.94 },
        back: { x: 0, y: -2, z: -18, width: 66, scale: 0.96 },
        auraY: 46.0,
        auraRx: 42,
        auraRy: 30
    }
}

var FACE_TEMPLATES = ["glasses", "sunglasses", "monocle", "goggles", "star_glasses", "mask"]

var SOLID_CROWN_HAT_TEMPLATES = [
    "beanie", "cap", "crown", "party_hat", "witch_hat", "santa_hat",
    "straw_hat", "pirate_hat", "beret", "top_hat", "grad_cap", "captain_hat"
]

var LEGACY_ACCESSORY_VISUALS = {
    star_clip: { template: "hairclip", colors: ["#fde047", "#fef08a", "#ca8a04"], pattern: "solid", sparkle: true, scale: 1.0 },
    headband: { template: "headband", colors: ["#14b8a6", "#ccfbf1", "#0f766e"], pattern: "solid", sparkle: false, scale: 1.0 },
    sunglasses: { template: "sunglasses", colors: ["#141c33", "#f8fafc", "#38bdf8"], pattern: "gradient", sparkle: false, scale: 1.0 },
    grad_cap: { template: "grad_cap", colors: ["#1e293b", "#334155", "#facc15"], pattern: "solid", sparkle: false, scale: 1.0 },
    bubble_crown: { template: "crown", colors: ["#fef08a", "#f59e0b", "#a5f3fc"], pattern: "gradient", sparkle: true, scale: 1.0 },
    captain_hat: { template: "captain_hat", colors: ["#f8fafc", "#1e3a8a", "#facc15"], pattern: "solid", sparkle: false, scale: 1.0 }
}

var LEGACY_AURA_VISUALS = {
    bubbles: { particle: "bubble", motion: "orbit", count: 6, colors: ["#bae6fd", "#ffffff", "#38bdf8"], speed: 0.9, size: 1.0, glow: 0.4 },
    biolum: { particle: "firefly", motion: "pulse", count: 8, colors: ["#2dd4bf", "#a78bfa", "#ccfbf1"], speed: 0.95, size: 0.95, glow: 0.85 },
    starlight: { particle: "star", motion: "orbit", count: 6, colors: ["#fef08a", "#e9d5ff", "#ffffff"], speed: 1.0, size: 1.0, glow: 0.65 },
    aurora: { particle: "sparkle", motion: "halo_ring", count: 8, colors: ["#67e8f9", "#c4b5fd", "#fbcfe8"], speed: 0.9, size: 1.0, glow: 0.8 }
}

var LEGACY_EFFECT_VISUALS = {
    heart: { burst: "hearts", ring: false, count: 8, colors: ["#fb7185", "#fda4af", "#fff1f2"], duration: 1050, gravity: -0.6 },
    hearts: { burst: "hearts", ring: false, count: 8, colors: ["#fb7185", "#fda4af", "#fff1f2"], duration: 1050, gravity: -0.6 },
    confetti: { burst: "confetti", ring: true, count: 14, colors: ["#fde047", "#38bdf8", "#fb7185"], duration: 1100, gravity: 0.55 },
    levelup: { burst: "stars", ring: true, count: 16, colors: ["#fde047", "#38bdf8", "#a78bfa"], duration: 1450, gravity: -0.15 }
}

var LEGACY_ACTION_VISUALS = {
    prismatic_splash: {
        steps: [
            { prim: "squash", amount: 0.9, duration: 220, count: 1 },
            { prim: "hop", amount: 1.2, duration: 560, count: 1 },
            { prim: "twirl", amount: 1.0, duration: 720, count: 1 }
        ],
        expression: "excited",
        effect: "bubbles"
    },
    tentacle_drum: {
        steps: [
            { prim: "dance", amount: 1.15, duration: 920, count: 2 },
            { prim: "wiggle", amount: 1.1, duration: 540, count: 2 }
        ],
        expression: "happy",
        effect: "notes"
    },
    sonar_flip: {
        steps: [
            { prim: "squash", amount: 0.85, duration: 180, count: 1 },
            { prim: "flip", amount: 1.15, duration: 860, count: 1 },
            { prim: "bounce", amount: 0.8, duration: 360, count: 1 }
        ],
        expression: "excited",
        effect: "ripples"
    },
    rainbow_spout: {
        steps: [
            { prim: "stretch", amount: 1.15, duration: 420, count: 1 },
            { prim: "bounce", amount: 1.1, duration: 760, count: 2 }
        ],
        expression: "happy",
        effect: "rainbow"
    },
    constellation_glide: {
        steps: [
            { prim: "float", amount: 1.1, duration: 460, count: 1 },
            { prim: "glide", amount: 1.2, duration: 960, count: 1 }
        ],
        expression: "happy",
        effect: "stars"
    },
    chomp_spin: {
        steps: [
            { prim: "dash", amount: 1.0, duration: 420, count: 1 },
            { prim: "spin", amount: 1.15, duration: 820, count: 1 }
        ],
        expression: "excited",
        effect: "sparkles"
    }
}

var VALID_ACCESSORY_TEMPLATES = [
    "hairclip", "headband", "beanie", "cap", "crown", "tiara", "flower_crown",
    "bow", "party_hat", "witch_hat", "santa_hat", "straw_hat", "pirate_hat",
    "beret", "top_hat", "grad_cap", "captain_hat", "halo", "horns", "bunny_ears",
    "cat_ears", "antenna", "leaf_sprout", "glasses", "sunglasses", "monocle",
    "goggles", "star_glasses", "headphones", "mask"
]

var VALID_CLOTHES_TEMPLATES = [
    "scarf", "bowtie", "necktie", "cape", "bandana", "necklace", "pearl_necklace",
    "lei", "vest", "sweater", "hoodie", "raincoat", "life_ring", "kimono_sash",
    "ao_dai_collar", "sailor_collar", "tutu", "overalls", "apron", "jersey",
    "medal", "bell_collar", "ribbon", "armor", "wings"
]

var VALID_EFFECT_BURSTS = [
    "hearts", "stars", "confetti", "bubbles", "sparkles", "petals",
    "snow", "fireworks", "ripples", "notes", "rainbow", "lightning"
]

function anchorFor(character) {
    return ANCHORS[Cast.normalize(character)] || ANCHORS.aqua
}

function isFaceAccessory(template) {
    return FACE_TEMPLATES.indexOf(String(template || "")) >= 0
}

function coversBlowhole(template) {
    return SOLID_CROWN_HAT_TEMPLATES.indexOf(String(template || "")) >= 0
}

function normalizeColors(colors, defaults) {
    var list = Array.isArray(colors) ? colors : []
    var def = defaults || ["#38bdf8", "#bae6fd", "#fef08a"]
    return [
        String(list[0] || def[0] || "#38bdf8"),
        String(list[1] || def[1] || list[0] || "#bae6fd"),
        String(list[2] || def[2] || list[1] || "#fef08a")
    ]
}

function projectPoint(body, pt) {
    if (!body || typeof body.project !== "function") {
        return { x: 38 + pt.x, y: 46.14 - pt.y, z: pt.z || 0 }
    }
    var p = body.project(pt.x, pt.y, pt.z || 0)
    return { x: 38 + p.x, y: 46.14 - p.y, z: p.z }
}

function resolveCatalogVisual(catalog, category, id) {
    var key = String(id || "").trim()
    if (!key || key === "none") return null
    if (catalog && typeof catalog.byId === "function") {
        var entry = catalog.byId(key)
        if (!entry && catalog.legacyMap && catalog.legacyMap[key]) {
            entry = catalog.byId(catalog.legacyMap[key])
        }
        if (entry && entry.visual && (!category || entry.category === category)) {
            return entry.visual
        }
    }
    if (category === "accessory") {
        if (LEGACY_ACCESSORY_VISUALS[key]) return LEGACY_ACCESSORY_VISUALS[key]
        if (VALID_ACCESSORY_TEMPLATES.indexOf(key) >= 0) {
            return { template: key, colors: ["#38bdf8", "#bae6fd", "#fef08a"], pattern: "solid", sparkle: false, scale: 1.0 }
        }
    }
    if (category === "clothes") {
        if (VALID_CLOTHES_TEMPLATES.indexOf(key) >= 0) {
            return { template: key, colors: ["#38bdf8", "#f8fafc", "#facc15"], pattern: "solid", sparkle: false }
        }
    }
    if (category === "aura") {
        if (LEGACY_AURA_VISUALS[key]) return LEGACY_AURA_VISUALS[key]
    }
    if (category === "effect") {
        if (LEGACY_EFFECT_VISUALS[key]) return LEGACY_EFFECT_VISUALS[key]
        if (VALID_EFFECT_BURSTS.indexOf(key) >= 0) {
            return { burst: key, ring: key === "ripples" || key === "fireworks" || key === "rainbow", count: 12, colors: ["#fde047", "#38bdf8", "#f472b6"], duration: 1100, gravity: 0.15 }
        }
    }
    if (category === "action") {
        if (LEGACY_ACTION_VISUALS[key]) return LEGACY_ACTION_VISUALS[key]
        var lower = key.toLowerCase()
        if (Cast.isValid(lower)) {
            var sig = Cast.meta(lower).signatureTrick
            if (LEGACY_ACTION_VISUALS[sig]) return LEGACY_ACTION_VISUALS[sig]
        }
    }
    return null
}
