#!/usr/bin/env python3
"""Deterministic Wardrobe Catalog source of truth for Alis Companion.

Produces 100 items in each of the 6 categories (600 items total):
  accessory, clothes, aura, effect, action, behavior
across 6 rarity tiers (common .. mythic) and 10 seasonal windows
(all, spring, summer, autumn, winter, lunar_new_year, valentine,
mid_autumn, halloween, christmas), while preserving all legacy
accessory, aura, and CompanionCast signatureTrick IDs.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
from pathlib import Path
from typing import Any

TIERS: list[dict[str, Any]] = [
    {
        "id": "common",
        "label": "Common",
        "rank": 1,
        "color": "#9ca3af",
        "perkIcon": "style",
        "tagline": "Classic Skin Variants",
        "perks": ["Clean skin & silhouette variant", "Curated color & pattern finish"],
        "minLevel": 1,
        "priceMin": 10,
        "priceMax": 20,
    },
    {
        "id": "uncommon",
        "label": "Uncommon",
        "rank": 2,
        "color": "#34d399",
        "perkIcon": "flare",
        "tagline": "Shimmer & Hover Glint",
        "perks": ["Luminous shimmer finish", "Hover & tap specular pulse"],
        "minLevel": 3,
        "priceMin": 25,
        "priceMax": 40,
    },
    {
        "id": "rare",
        "label": "Rare",
        "rank": 3,
        "color": "#38bdf8",
        "perkIcon": "auto_fix_high",
        "tagline": "Living Motion & Motes",
        "perks": ["Living sway & secondary physics", "Floating essence motes", "Harmonic aura halo"],
        "minLevel": 6,
        "priceMin": 50,
        "priceMax": 80,
    },
    {
        "id": "epic",
        "label": "Epic",
        "rank": 4,
        "color": "#a78bfa",
        "perkIcon": "bolt",
        "tagline": "Tap Burst & Resonance",
        "perks": ["Themed tap micro-burst", "AI thinking-state resonance", "Dual-layer orbital filaments"],
        "minLevel": 10,
        "priceMin": 100,
        "priceMax": 150,
    },
    {
        "id": "legendary",
        "label": "Legendary",
        "rank": 5,
        "color": "#fbbf24",
        "perkIcon": "workspace_premium",
        "tagline": "Theme Infusion & Voice",
        "perks": ["Body chromatic rim infusion", "Rotating ornate filigree crest", "Equip flourish & bespoke remarks"],
        "minLevel": 15,
        "priceMin": 200,
        "priceMax": 300,
    },
    {
        "id": "mythic",
        "label": "Mythic",
        "rank": 6,
        "color": "#f472b6",
        "perkIcon": "diamond",
        "tagline": "Arcana Ultimate Form",
        "perks": ["Multi-ring astral sigil & runes", "Living prismatic color shift", "Multi-wave ultimate shockwave", "Exclusive Mythic persona voice"],
        "minLevel": 20,
        "priceMin": 400,
        "priceMax": 600,
    },
]

TIER_BY_ID: dict[str, dict[str, Any]] = {t["id"]: t for t in TIERS}

CATEGORIES: list[dict[str, Any]] = [
    {"id": "accessory", "label": "Accessories", "icon": "face_retouching_natural"},
    {"id": "clothes", "label": "Clothes", "icon": "checkroom"},
    {"id": "aura", "label": "Auras", "icon": "blur_on"},
    {"id": "effect", "label": "Effects", "icon": "auto_awesome"},
    {"id": "action", "label": "Actions", "icon": "sports_gymnastics"},
    {"id": "behavior", "label": "Behaviors", "icon": "psychology"},
]

SEASONS: list[dict[str, Any]] = [
    {"id": "all", "label": "Always", "icon": "all_inclusive", "color": "#94a3b8", "windows": []},
    {
        "id": "spring",
        "label": "Spring",
        "icon": "local_florist",
        "color": "#f472b6",
        "windows": [{"startMonth": 3, "startDay": 1, "endMonth": 5, "endDay": 31}],
    },
    {
        "id": "summer",
        "label": "Summer",
        "icon": "wb_sunny",
        "color": "#facc15",
        "windows": [{"startMonth": 6, "startDay": 1, "endMonth": 8, "endDay": 31}],
    },
    {
        "id": "autumn",
        "label": "Autumn",
        "icon": "eco",
        "color": "#fb923c",
        "windows": [{"startMonth": 9, "startDay": 1, "endMonth": 11, "endDay": 30}],
    },
    {
        "id": "winter",
        "label": "Winter",
        "icon": "ac_unit",
        "color": "#60a5fa",
        "windows": [{"startMonth": 12, "startDay": 1, "endMonth": 2, "endDay": 29}],
    },
    {
        "id": "lunar_new_year",
        "label": "Tết",
        "icon": "celebration",
        "color": "#ef4444",
        "windows": [{"startMonth": 1, "startDay": 10, "endMonth": 2, "endDay": 28}],
    },
    {
        "id": "valentine",
        "label": "Valentine",
        "icon": "favorite",
        "color": "#fb7185",
        "windows": [{"startMonth": 2, "startDay": 1, "endMonth": 2, "endDay": 20}],
    },
    {
        "id": "mid_autumn",
        "label": "Trung thu",
        "icon": "bedtime",
        "color": "#fbbf24",
        "windows": [{"startMonth": 9, "startDay": 1, "endMonth": 10, "endDay": 10}],
    },
    {
        "id": "halloween",
        "label": "Halloween",
        "icon": "dark_mode",
        "color": "#a855f7",
        "windows": [{"startMonth": 10, "startDay": 1, "endMonth": 11, "endDay": 5}],
    },
    {
        "id": "christmas",
        "label": "Christmas",
        "icon": "park",
        "color": "#22c55e",
        "windows": [{"startMonth": 12, "startDay": 1, "endMonth": 1, "endDay": 6}],
    },
]

SEASON_BY_ID: dict[str, dict[str, Any]] = {s["id"]: s for s in SEASONS}

# Enum constraints mirrored from wardrobe_contract.md
ACCESSORY_TEMPLATES = (
    "hairclip", "headband", "beanie", "cap", "crown", "tiara", "flower_crown",
    "bow", "party_hat", "witch_hat", "santa_hat", "straw_hat", "pirate_hat",
    "beret", "top_hat", "grad_cap", "captain_hat", "halo", "horns",
    "bunny_ears", "cat_ears", "antenna", "leaf_sprout", "glasses", "sunglasses",
    "monocle", "goggles", "star_glasses", "headphones", "mask",
)

CLOTHES_TEMPLATES = (
    "scarf", "bowtie", "necktie", "cape", "bandana", "necklace", "pearl_necklace",
    "lei", "vest", "sweater", "hoodie", "raincoat", "life_ring", "kimono_sash",
    "ao_dai_collar", "sailor_collar", "tutu", "overalls", "apron", "jersey",
    "medal", "bell_collar", "ribbon", "armor", "wings",
)

PATTERNS = ("solid", "stripes", "dots", "stars", "plaid", "gradient")

AURA_PARTICLES = (
    "bubble", "star", "sparkle", "petal", "sakura", "leaf", "maple", "snowflake",
    "heart", "note", "firefly", "ember", "raindrop", "lantern", "confetti",
    "moon", "sun", "cloud", "diamond", "coin", "ghost", "pumpkin", "candy", "clover",
)

AURA_MOTIONS = ("orbit", "rise", "fall", "spiral", "pulse", "halo_ring", "drift", "twinkle")

EFFECT_BURSTS = (
    "hearts", "stars", "confetti", "bubbles", "sparkles", "petals",
    "snow", "fireworks", "ripples", "notes", "rainbow", "lightning",
)

ACTION_PRIMS = (
    "hop", "spin", "flip", "wiggle", "twirl", "bounce", "glide", "shake",
    "nod", "sway", "stretch", "squash", "dash", "float", "bow", "wave", "dance",
)

AQUA_EXPRESSIONS = (
    "idle", "happy", "excited", "thinking", "working", "surprised", "sleepy", "alert",
)

AMBIENT_PROPS = (
    "book", "coffee", "thought", "headphones", "folder", "terminal",
    "magnifying_glass", "sparkle", "umbrella", "moon", "palette",
)

BEHAVIOR_KINDS = ("action", "expression", "prop", "look_around", "nap", "hum")

LEGACY_ACCESSORY_IDS = ("star_clip", "headband", "sunglasses", "grad_cap", "bubble_crown", "captain_hat")
LEGACY_AURA_IDS = ("bubbles", "starlight", "biolum", "aurora")
LEGACY_TRICK_IDS = (
    "prismatic_splash", "tentacle_drum", "sonar_flip",
    "rainbow_spout", "constellation_glide", "chomp_spin",
)

# 100 slots per category: exact distribution across 6 tiers and 10 seasons.
# Tiers: 24 common, 22 uncommon, 20 rare, 16 epic, 11 legendary, 7 mythic = 100.
_TIER_SEQUENCE: tuple[str, ...] = (
    ("common",) * 24
    + ("uncommon",) * 22
    + ("rare",) * 20
    + ("epic",) * 16
    + ("legendary",) * 11
    + ("mythic",) * 7
)

# Seasons per category (sum = 100): 37 year-round + 7 for each of 9 seasons.
_SEASON_SEQUENCE: tuple[str, ...] = (
    ("all",) * 37
    + ("spring",) * 7
    + ("summer",) * 7
    + ("autumn",) * 7
    + ("winter",) * 7
    + ("lunar_new_year",) * 7
    + ("valentine",) * 7
    + ("mid_autumn",) * 7
    + ("halloween",) * 7
    + ("christmas",) * 7
)

_SEASON_PALETTES: dict[str, tuple[tuple[str, str, str], ...]] = {
    "all": (
        ("#38bdf8", "#bae6fd", "#f0f9ff"),
        ("#14b8a6", "#99f6e4", "#fef08a"),
        ("#818cf8", "#ddd6fe", "#f472b6"),
        ("#0ea5e9", "#7dd3fc", "#fde047"),
        ("#2dd4bf", "#a7f3d0", "#ffffff"),
        ("#6366f1", "#c7d2fe", "#38bdf8"),
    ),
    "spring": (
        ("#f9a8d4", "#fbcfe8", "#fef08a"),
        ("#86efac", "#f472b6", "#fff1f2"),
        ("#fda4af", "#bbf7d0", "#fde047"),
        ("#f472b6", "#e9d5ff", "#a7f3d0"),
    ),
    "summer": (
        ("#38bdf8", "#fde047", "#fb923c"),
        ("#06b6d4", "#fef08a", "#ffffff"),
        ("#fb7185", "#facc15", "#22d3ee"),
        ("#0ea5e9", "#67e8f9", "#fef9c3"),
    ),
    "autumn": (
        ("#fb923c", "#f59e0b", "#fef3c7"),
        ("#ea580c", "#fbbf24", "#78350f"),
        ("#d97706", "#fca5a5", "#fef08a"),
        ("#b45309", "#fdba74", "#fde68a"),
    ),
    "winter": (
        ("#93c5fd", "#e0f2fe", "#ffffff"),
        ("#60a5fa", "#c7d2fe", "#f8fafc"),
        ("#38bdf8", "#cbd5e1", "#e2e8f0"),
        ("#818cf8", "#dbeafe", "#ffffff"),
    ),
    "lunar_new_year": (
        ("#ef4444", "#facc15", "#fef08a"),
        ("#dc2626", "#fbbf24", "#fde047"),
        ("#f43f5e", "#fde047", "#f97316"),
        ("#b91c1c", "#facc15", "#fffbeb"),
    ),
    "valentine": (
        ("#fb7185", "#fbcfe8", "#fff1f2"),
        ("#f43f5e", "#fda4af", "#fef08a"),
        ("#ec4899", "#f9a8d4", "#ffffff"),
        ("#e11d48", "#fecdd3", "#fde047"),
    ),
    "mid_autumn": (
        ("#f59e0b", "#fef08a", "#7c3aed"),
        ("#fbbf24", "#fde68a", "#312e81"),
        ("#fb923c", "#fef3c7", "#6366f1"),
        ("#eab308", "#fcd34d", "#4f46e5"),
    ),
    "halloween": (
        ("#a855f7", "#fb923c", "#fde047"),
        ("#7e22ce", "#f97316", "#22d3ee"),
        ("#9333ea", "#c084fc", "#facc15"),
        ("#6b21a8", "#fb7185", "#fef08a"),
    ),
    "christmas": (
        ("#ef4444", "#22c55e", "#ffffff"),
        ("#16a34a", "#facc15", "#f8fafc"),
        ("#dc2626", "#bbf7d0", "#fde047"),
        ("#15803d", "#fca5a5", "#ffffff"),
    ),
}

_SEASON_THEME_WORDS: dict[str, tuple[tuple[str, str], ...]] = {
    "all": (
        ("Tidal", "ocean-kissed"),
        ("Coral", "reef-bright"),
        ("Lagoon", "shimmering"),
        ("Abyssal", "deep-sea"),
        ("Pearlescent", "iridescent"),
        ("Breezy", "coastal"),
        ("Starlit", "celestial"),
        ("Cobalt", "crisp marine"),
        ("Prism", "rainbow-glinting"),
        ("Misty", "seafoam-soft"),
        ("Zephyr", "current-riding"),
        ("Nautilus", "spiral-forged"),
        ("Sapphire", "clear-water"),
        ("Moonwave", "tide-lifted"),
        ("Driftwood", "harbor-cozy"),
        ("Velvet", "plush ocean"),
        ("Luminous", "glow-dappled"),
        ("Crystal", "glass-pure"),
        ("Siren", "melodic"),
        ("Anchor", "steady-seafaring"),
        ("Cloudburst", "misty-sky"),
        ("Dewdrop", "morning-fresh"),
        ("Cascade", "flowing"),
        ("Astral", "star-woven"),
        ("Ripple", "gentle-wave"),
        ("Harbor", "warm-dock"),
        ("Opal", "gem-toned"),
        ("Mariner", "voyage-ready"),
        ("Comet", "streak-bright"),
        ("Horizon", "open-sea"),
        ("Bubblegum", "pastel-pop"),
        ("Midnight", "velvet-deep"),
        ("Twilight", "dusk-tinted"),
        ("Glimmer", "softly sparkling"),
        ("Nimbus", "sky-drifting"),
        ("Tidepool", "shore-found"),
        ("Crystalline", "prism-clear"),
    ),
    "spring": (
        ("Sakura Petal", "cherry-blossom"),
        ("Cherry Dew", "springtime"),
        ("Clover", "meadow-fresh"),
        ("Wisteria", "lilac-blooming"),
        ("Spring Sprout", "new-leaf"),
        ("Blossom Breeze", "petal-swept"),
        ("Matcha Bloom", "garden-bright"),
    ),
    "summer": (
        ("Sunburst", "sun-soaked"),
        ("Mango Tide", "tropical"),
        ("Pineapple", "beach-party"),
        ("Surfcrest", "wave-riding"),
        ("Hibiscus", "island-warm"),
        ("Citrus Fizz", "sunny-bright"),
        ("Seashell", "sandbar-gleaming"),
    ),
    "autumn": (
        ("Maple Leaf", "amber-fall"),
        ("Pumpkin Spice", "cozy-autumn"),
        ("Acorn", "woodland-warm"),
        ("Cinnamon", "harvest-spiced"),
        ("Golden Ginkgo", "crisp-leaf"),
        ("Chestnut", "fireside-cozy"),
        ("Amber Dusk", "equinox-warm"),
    ),
    "winter": (
        ("Frostbite", "icy-crisp"),
        ("Snowflake", "powder-soft"),
        ("Glacier", "polar-clear"),
        ("Icicle", "winter-glazed"),
        ("Arctic Mint", "frost-chilled"),
        ("Polar Star", "solstice-bright"),
        ("Snowdrift", "flurry-wrapped"),
    ),
    "lunar_new_year": (
        ("Tết Lucky Red", "prosperity-blessed"),
        ("Apricot Mai", "southern Tết"),
        ("Peach Blossom", "northern Tết"),
        ("Lì Xì Gold", "lucky-envelope"),
        ("Lion Dance", "drum-celebrating"),
        ("Bánh Chưng", "festive-hearth"),
        ("Jade Dragon", "auspicious-new-year"),
    ),
    "valentine": (
        ("Rose Quartz", "sweetheart"),
        ("Cupid Heart", "love-struck"),
        ("Strawberry Cream", "berry-sweet"),
        ("Love Letter", "ribbon-sealed"),
        ("Velvet Rose", "romantic"),
        ("Candy Heart", "sugar-blush"),
        ("Blush Macaron", "confection-soft"),
    ),
    "mid_autumn": (
        ("Mooncake Lantern", "Trung thu"),
        ("Jade Rabbit", "moon-palace"),
        ("Star Lantern", "đèn ông sao"),
        ("Carp Lantern", "festival-glowing"),
        ("Full Moon", "golden-harvest"),
        ("Osmanthus", "honey-scented"),
        ("Lotus Candle", "pond-floating"),
    ),
    "halloween": (
        ("Jack-o'-Lantern", "spooky-sweet"),
        ("Midnight Witch", "spellbound"),
        ("Moonlit Bat", "haunted-night"),
        ("Phantom Boo", "playful-ghost"),
        ("Pumpkin Patch", "candlelit"),
        ("Cauldron Brew", "witchy-fizzy"),
        ("Candy Corn", "trick-or-treat"),
    ),
    "christmas": (
        ("Candy Cane", "peppermint"),
        ("Snowglobe", "holly-jolly"),
        ("Gingerbread", "hearth-baked"),
        ("Jingle Bell", "sleigh-bell"),
        ("Mistletoe", "evergreen"),
        ("North Pole", "star-topped"),
        ("Peppermint Cocoa", "fireside-sweet"),
    ),
}

_TIER_EPITHET: dict[str, str] = {
    "common": "Everyday",
    "uncommon": "Artisan",
    "rare": "Enchanted",
    "epic": "Celestial",
    "legendary": "Sovereign",
    "mythic": "Mythic",
}


def _slug(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return cleaned or "item"


def _tier_level(tier_id: str, idx: int) -> int:
    t = TIER_BY_ID[tier_id]
    span_map = {
        "common": (1, 2),
        "uncommon": (3, 5),
        "rare": (6, 9),
        "epic": (10, 14),
        "legendary": (15, 19),
        "mythic": (20, 26),
    }
    lo, hi = span_map[tier_id]
    lo = max(lo, int(t["minLevel"]))
    return lo + (idx % (hi - lo + 1))


def _tier_price(tier_id: str, idx: int) -> int:
    t = TIER_BY_ID[tier_id]
    lo, hi = int(t["priceMin"]), int(t["priceMax"])
    step = 1 if (hi - lo) <= 10 else 5
    choices = list(range(lo, hi + 1, step))
    return choices[idx % len(choices)]


def _pick_palette(season: str, idx: int) -> list[str]:
    palettes = _SEASON_PALETTES[season]
    return list(palettes[idx % len(palettes)])


def _season_label_for_slot(season: str, slot_idx: int) -> tuple[str, str]:
    words = _SEASON_THEME_WORDS[season]
    return words[slot_idx % len(words)]


def _assign_slots(category_seed: int) -> list[tuple[str, str]]:
    """Pair each of 100 slots with (tier, season) so every tier & season is represented well."""
    tiers = list(_TIER_SEQUENCE)
    # Deterministic interleaving of seasons across tiers so seasonal items span common..mythic.
    seasons = list(_SEASON_SEQUENCE)
    # Deterministic permutation of seasons using prime stride + category offset.
    n = len(seasons)
    stride = 29 + (category_seed * 4)
    # Ensure gcd(stride, 100) == 1 (odd and not multiple of 5).
    if stride % 2 == 0:
        stride += 1
    if stride % 5 == 0:
        stride += 2
    permuted_seasons = [seasons[(i * stride + category_seed * 7) % n] for i in range(n)]
    return [(tiers[i], permuted_seasons[i]) for i in range(n)]


# ---------------------------------------------------------------- Curated Category Builders

def _build_accessories() -> list[dict[str, Any]]:
    # Preserve exact 6 legacy accessories first in slots 0..5.
    legacy_specs: list[dict[str, Any]] = [
        {
            "id": "star_clip",
            "category": "accessory",
            "legacyId": "star_clip",
            "name": "Star Hairclip",
            "desc": "Pastel gold star clip for daily companions.",
            "tier": "common",
            "season": "all",
            "level": 1,
            "price": 10,
            "icon": "star",
            "visual": {
                "template": "hairclip",
                "colors": ["#fde047", "#ca8a04", "#fef9c3"],
                "pattern": "solid",
                "sparkle": False,
                "scale": 1.0,
            },
        },
        {
            "id": "headband",
            "category": "accessory",
            "legacyId": "headband",
            "name": "Focus Headband",
            "desc": "Sporty teal-and-cream studio focus band.",
            "tier": "common",
            "season": "all",
            "level": 1,
            "price": 12,
            "icon": "fitness_center",
            "visual": {
                "template": "headband",
                "colors": ["#14b8a6", "#ccfbf1", "#0f766e"],
                "pattern": "stripes",
                "sparkle": False,
                "scale": 1.0,
            },
        },
        {
            "id": "sunglasses",
            "category": "accessory",
            "legacyId": "sunglasses",
            "name": "Cool Shades",
            "desc": "Sleek ocean shades for sunny deep-work sprints.",
            "tier": "uncommon",
            "season": "all",
            "level": 3,
            "price": 25,
            "icon": "visibility",
            "visual": {
                "template": "sunglasses",
                "colors": ["#1e293b", "#f8fafc", "#38bdf8"],
                "pattern": "gradient",
                "sparkle": False,
                "scale": 1.0,
            },
        },
        {
            "id": "grad_cap",
            "category": "accessory",
            "legacyId": "grad_cap",
            "name": "Scholar Cap",
            "desc": "Flashcard scholar mortarboard with golden tassel.",
            "tier": "uncommon",
            "season": "all",
            "level": 3,
            "price": 30,
            "icon": "school",
            "visual": {
                "template": "grad_cap",
                "colors": ["#1e293b", "#334155", "#facc15"],
                "pattern": "solid",
                "sparkle": True,
                "scale": 1.0,
            },
        },
        {
            "id": "bubble_crown",
            "category": "accessory",
            "legacyId": "bubble_crown",
            "name": "Bubble Crown",
            "desc": "Pearlescent aqua crown with three luminous pearls.",
            "tier": "rare",
            "season": "all",
            "level": 6,
            "price": 50,
            "icon": "workspace_premium",
            "visual": {
                "template": "crown",
                "colors": ["#fef08a", "#f59e0b", "#a5f3fc"],
                "pattern": "dots",
                "sparkle": True,
                "scale": 1.05,
            },
        },
        {
            "id": "captain_hat",
            "category": "accessory",
            "legacyId": "captain_hat",
            "name": "Ocean Captain",
            "desc": "Crisp white-and-gold fleet captain cap.",
            "tier": "rare",
            "season": "all",
            "level": 6,
            "price": 60,
            "icon": "sailing",
            "visual": {
                "template": "captain_hat",
                "colors": ["#f8fafc", "#1e3a8a", "#facc15"],
                "pattern": "stripes",
                "sparkle": True,
                "scale": 1.05,
            },
        },
    ]

    # Curated template noun + icon pairs covering all 30 ACCESSORY_TEMPLATES.
    template_nouns: list[tuple[str, str, str]] = [
        ("flower_crown", "Crown", "local_florist"),
        ("crown", "Regalia Crown", "workspace_premium"),
        ("tiara", "Tiara", "auto_awesome"),
        ("hairclip", "Hairclip", "star"),
        ("headband", "Headband", "fitness_center"),
        ("beanie", "Beanie", "ac_unit"),
        ("cap", "Visor Cap", "wb_sunny"),
        ("bow", "Ribbon Bow", "celebration"),
        ("party_hat", "Party Cone", "celebration"),
        ("witch_hat", "Witch Hat", "dark_mode"),
        ("santa_hat", "Festive Cap", "park"),
        ("straw_hat", "Sun Straw Hat", "wb_sunny"),
        ("pirate_hat", "Corsair Tricorn", "sailing"),
        ("beret", "Artist Beret", "palette"),
        ("top_hat", "Top Hat", "grade"),
        ("grad_cap", "Scholar Cap", "school"),
        ("captain_hat", "Captain Cap", "sailing"),
        ("halo", "Halo", "flare"),
        ("horns", "Imp Horns", "bolt"),
        ("bunny_ears", "Bunny Ears", "cruelty_free"),
        ("cat_ears", "Cat Ears", "pets"),
        ("antenna", "Jelly Antenna", "auto_awesome"),
        ("leaf_sprout", "Leaf Sprout", "eco"),
        ("glasses", "Round Specs", "visibility"),
        ("sunglasses", "Shades", "wb_sunny"),
        ("monocle", "Monocle", "visibility"),
        ("goggles", "Diver Goggles", "scuba_diving"),
        ("star_glasses", "Star Shades", "stars"),
        ("headphones", "Studio Cans", "headphones"),
        ("mask", "Masquerade Mask", "theater_comedy"),
    ]
    # Keep icon strictly safe Material Symbols
    icon_safe = {
        "scuba_diving": "visibility",
        "theater_comedy": "auto_awesome",
    }

    # Explicit signature seasonal items guaranteed to appear cleanly.
    pinned_seasonal: list[dict[str, Any]] = [
        {
            "name": "Sakura Petal Crown",
            "desc": "Soft pink cherry-blossom wreath that glows with spring petals.",
            "tier": "rare",
            "season": "spring",
            "template": "flower_crown",
            "icon": "local_florist",
            "pattern": "dots",
            "sparkle": True,
        },
        {
            "name": "Tết Peach Blossom Hairclip",
            "desc": "Auspicious crimson-and-gold peach blossom clip for Lunar New Year.",
            "tier": "uncommon",
            "season": "lunar_new_year",
            "template": "hairclip",
            "icon": "celebration",
            "pattern": "stars",
            "sparkle": True,
        },
        {
            "name": "Trung Thu Star Crown",
            "desc": "Lantern-lit five-point star headpiece crafted for moon-gazing nights.",
            "tier": "epic",
            "season": "mid_autumn",
            "template": "crown",
            "icon": "bedtime",
            "pattern": "stars",
            "sparkle": True,
        },
        {
            "name": "Midnight Witch Hat",
            "desc": "Velvet violet witch hat trimmed with a glowing pumpkin buckle.",
            "tier": "epic",
            "season": "halloween",
            "template": "witch_hat",
            "icon": "dark_mode",
            "pattern": "stars",
            "sparkle": True,
        },
        {
            "name": "Peppermint Santa Hat",
            "desc": "Fluffy evergreen-and-crimson holiday cap dusted with frost.",
            "tier": "rare",
            "season": "christmas",
            "template": "santa_hat",
            "icon": "park",
            "pattern": "stripes",
            "sparkle": True,
        },
        {
            "name": "Rose Quartz Bunny Ears",
            "desc": "Pastel heart-tipped bunny ears wrapped in satin Valentine ribbons.",
            "tier": "uncommon",
            "season": "valentine",
            "template": "bunny_ears",
            "icon": "favorite",
            "pattern": "dots",
            "sparkle": True,
        },
        {
            "name": "Sunburst Straw Hat",
            "desc": "Breezy woven beach hat banded with sunny ocean ribbon.",
            "tier": "common",
            "season": "summer",
            "template": "straw_hat",
            "icon": "wb_sunny",
            "pattern": "stripes",
            "sparkle": False,
        },
        {
            "name": "Maple Sprout Beret",
            "desc": "Warm amber felt beret pinned with a golden autumn maple sprout.",
            "tier": "uncommon",
            "season": "autumn",
            "template": "beret",
            "icon": "eco",
            "pattern": "plaid",
            "sparkle": False,
        },
        {
            "name": "Glacier Halo",
            "desc": "Translucent frost-crystal ring hovering cleanly above the crown.",
            "tier": "mythic",
            "season": "winter",
            "template": "halo",
            "icon": "ac_unit",
            "pattern": "gradient",
            "sparkle": True,
        },
    ]

    slots = _assign_slots(0)
    # Remove 6 legacy slots (6 common/uncommon/rare all slots) and 9 pinned slots.
    remaining_slots = list(slots)
    for spec in legacy_specs:
        for i, (t, s) in enumerate(remaining_slots):
            if t == spec["tier"] and s == spec["season"]:
                remaining_slots.pop(i)
                break
        else:
            remaining_slots.pop(0)

    items: list[dict[str, Any]] = list(legacy_specs)
    used_names = {x["name"] for x in items}
    used_ids = {x["id"] for x in items}

    # Place pinned seasonal items into matching (tier, season) slots.
    for p_idx, p in enumerate(pinned_seasonal):
        match_i = next(
            (i for i, (t, s) in enumerate(remaining_slots) if t == p["tier"] and s == p["season"]),
            next((i for i, (_t, s) in enumerate(remaining_slots) if s == p["season"]), 0),
        )
        t_id, s_id = remaining_slots.pop(match_i)
        pal = _pick_palette(s_id, p_idx)
        item_id = f"acc_{_slug(p['name'])}"
        used_names.add(p["name"])
        used_ids.add(item_id)
        items.append({
            "id": item_id,
            "category": "accessory",
            "name": p["name"],
            "desc": p["desc"],
            "tier": t_id,
            "season": s_id,
            "level": _tier_level(t_id, p_idx + 1),
            "price": _tier_price(t_id, p_idx + 2),
            "icon": p["icon"],
            "visual": {
                "template": p["template"],
                "colors": pal,
                "pattern": p["pattern"],
                "sparkle": False if t_id == "common" else p["sparkle"],
                "scale": round(0.95 + (p_idx % 3) * 0.05, 2),
            },
        })

    # Fill remaining 85 accessory items ensuring every template in ACCESSORY_TEMPLATES appears.
    season_counters: dict[str, int] = {}
    for idx, (tier_id, season_id) in enumerate(remaining_slots):
        s_cnt = season_counters.get(season_id, 0)
        season_counters[season_id] = s_cnt + 1
        tmpl, noun, raw_icon = template_nouns[(idx + 7) % len(template_nouns)]
        icon = icon_safe.get(raw_icon, raw_icon)
        theme_word, theme_adj = _season_label_for_slot(season_id, s_cnt)
        # Disambiguate cleanly if needed while keeping names charming.
        candidate = f"{theme_word} {noun}"
        if candidate in used_names:
            candidate = f"{_TIER_EPITHET[tier_id]} {theme_word} {noun}"
        suffix_num = 2
        base_cand = candidate
        while candidate in used_names:
            candidate = f"{base_cand} {['II', 'III', 'IV', 'V'][suffix_num - 2]}"
            suffix_num += 1
        item_id = f"acc_{_slug(candidate)}"
        while item_id in used_ids:
            item_id = f"{item_id}_{idx}"
        used_names.add(candidate)
        used_ids.add(item_id)
        pattern = PATTERNS[(idx + s_cnt) % len(PATTERNS)]
        sparkle = tier_id in ("uncommon", "rare", "epic", "legendary", "mythic")
        items.append({
            "id": item_id,
            "category": "accessory",
            "name": candidate,
            "desc": f"{theme_adj.capitalize()} {noun.lower()} crafted with a {pattern} finish.",
            "tier": tier_id,
            "season": season_id,
            "level": _tier_level(tier_id, idx),
            "price": _tier_price(tier_id, idx),
            "icon": icon,
            "visual": {
                "template": tmpl,
                "colors": _pick_palette(season_id, idx),
                "pattern": pattern,
                "sparkle": sparkle,
                "scale": round(0.9 + ((idx % 5) * 0.05), 2),
            },
        })
    return items


def _build_clothes() -> list[dict[str, Any]]:
    template_nouns: list[tuple[str, str, str]] = [
        ("scarf", "Scarf", "checkroom"),
        ("bowtie", "Bowtie", "celebration"),
        ("necktie", "Necktie", "work"),
        ("cape", "Mantle Cape", "shield"),
        ("bandana", "Bandana", "flag"),
        ("necklace", "Pendant", "diamond"),
        ("pearl_necklace", "Pearl Strand", "bubble_chart"),
        ("lei", "Blossom Lei", "local_florist"),
        ("vest", "Vest", "checkroom"),
        ("sweater", "Knit Sweater", "ac_unit"),
        ("hoodie", "Cozy Hoodie", "checkroom"),
        ("raincoat", "Raincoat", "umbrella"),
        ("life_ring", "Floatie Ring", "waves"),
        ("kimono_sash", "Obi Sash", "auto_awesome"),
        ("ao_dai_collar", "Áo Dài Collar", "celebration"),
        ("sailor_collar", "Sailor Collar", "sailing"),
        ("tutu", "Frill Tutu", "auto_awesome"),
        ("overalls", "Overalls", "build"),
        ("apron", "Studio Apron", "local_cafe"),
        ("jersey", "Team Jersey", "sports_gymnastics"),
        ("medal", "Honor Medal", "military_tech"),
        ("bell_collar", "Bell Collar", "notifications"),
        ("ribbon", "Silk Ribbon", "redeem"),
        ("armor", "Shell Armor", "shield"),
        ("wings", "Fin Wings", "flutter_dash"),
    ]

    pinned: list[dict[str, Any]] = [
        {
            "name": "Tết Lucky Red Scarf",
            "desc": "Festive scarlet-and-gold scarf embroidered with lucky Tết knots.",
            "tier": "uncommon",
            "season": "lunar_new_year",
            "template": "scarf",
            "icon": "celebration",
            "pattern": "stars",
            "sparkle": True,
        },
        {
            "name": "Imperial Áo Dài Collar",
            "desc": "Elegant crimson silk collar styled after traditional Vietnamese áo dài.",
            "tier": "epic",
            "season": "lunar_new_year",
            "template": "ao_dai_collar",
            "icon": "auto_awesome",
            "pattern": "gradient",
            "sparkle": True,
        },
        {
            "name": "Moonlit Silk Kimono Sash",
            "desc": "Golden harvest sash woven for serene Trung thu lantern walks.",
            "tier": "rare",
            "season": "mid_autumn",
            "template": "kimono_sash",
            "icon": "bedtime",
            "pattern": "stars",
            "sparkle": True,
        },
        {
            "name": "Phantom Velvet Cape",
            "desc": "Sweeping twilight cape trimmed with pumpkin-orange stitching.",
            "tier": "legendary",
            "season": "halloween",
            "template": "cape",
            "icon": "dark_mode",
            "pattern": "gradient",
            "sparkle": True,
        },
        {
            "name": "Holly Bell Collar",
            "desc": "Festive winter ribbon collar with a softly chiming golden sleigh bell.",
            "tier": "uncommon",
            "season": "christmas",
            "template": "bell_collar",
            "icon": "park",
            "pattern": "stripes",
            "sparkle": True,
        },
        {
            "name": "Sweetheart Pearl Necklace",
            "desc": "Rosy freshwater pearls clasped with a shimmering Valentine heart.",
            "tier": "rare",
            "season": "valentine",
            "template": "pearl_necklace",
            "icon": "favorite",
            "pattern": "dots",
            "sparkle": True,
        },
        {
            "name": "Sakura Blossom Lei",
            "desc": "Fresh spring garland woven from soft cherry-blossom petals.",
            "tier": "common",
            "season": "spring",
            "template": "lei",
            "icon": "local_florist",
            "pattern": "dots",
            "sparkle": False,
        },
        {
            "name": "Sunlit Sailor Collar",
            "desc": "Breezy cerulean sailor collar built for sunny coastal voyages.",
            "tier": "common",
            "season": "summer",
            "template": "sailor_collar",
            "icon": "sailing",
            "pattern": "stripes",
            "sparkle": False,
        },
        {
            "name": "Aurora Fin Wings",
            "desc": "Translucent mythic prism wings shimmering like deep-sea northern lights.",
            "tier": "mythic",
            "season": "all",
            "template": "wings",
            "icon": "flutter_dash",
            "pattern": "gradient",
            "sparkle": True,
        },
    ]

    slots = _assign_slots(1)
    remaining_slots = list(slots)
    items: list[dict[str, Any]] = []
    used_names: set[str] = set()
    used_ids: set[str] = set()

    for p_idx, p in enumerate(pinned):
        match_i = next(
            (i for i, (t, s) in enumerate(remaining_slots) if t == p["tier"] and s == p["season"]),
            next((i for i, (_t, s) in enumerate(remaining_slots) if s == p["season"]), 0),
        )
        t_id, s_id = remaining_slots.pop(match_i)
        item_id = f"clo_{_slug(p['name'])}"
        used_names.add(p["name"])
        used_ids.add(item_id)
        items.append({
            "id": item_id,
            "category": "clothes",
            "name": p["name"],
            "desc": p["desc"],
            "tier": t_id,
            "season": s_id,
            "level": _tier_level(t_id, p_idx),
            "price": _tier_price(t_id, p_idx + 1),
            "icon": p["icon"],
            "visual": {
                "template": p["template"],
                "colors": _pick_palette(s_id, p_idx),
                "pattern": p["pattern"],
                "sparkle": False if t_id == "common" else p["sparkle"],
            },
        })

    season_counters: dict[str, int] = {}
    for idx, (tier_id, season_id) in enumerate(remaining_slots):
        s_cnt = season_counters.get(season_id, 0)
        season_counters[season_id] = s_cnt + 1
        tmpl, noun, icon = template_nouns[idx % len(template_nouns)]
        theme_word, theme_adj = _season_label_for_slot(season_id, s_cnt)
        candidate = f"{theme_word} {noun}"
        if candidate in used_names:
            candidate = f"{_TIER_EPITHET[tier_id]} {theme_word} {noun}"
        suffix_num = 2
        base_cand = candidate
        while candidate in used_names:
            candidate = f"{base_cand} {['II', 'III', 'IV', 'V'][suffix_num - 2]}"
            suffix_num += 1
        item_id = f"clo_{_slug(candidate)}"
        while item_id in used_ids:
            item_id = f"{item_id}_{idx}"
        used_names.add(candidate)
        used_ids.add(item_id)
        pattern = PATTERNS[(idx + 2) % len(PATTERNS)]
        sparkle = tier_id in ("uncommon", "rare", "epic", "legendary", "mythic")
        items.append({
            "id": item_id,
            "category": "clothes",
            "name": candidate,
            "desc": f"{theme_adj.capitalize()} {noun.lower()} tailored with {pattern} accents.",
            "tier": tier_id,
            "season": season_id,
            "level": _tier_level(tier_id, idx),
            "price": _tier_price(tier_id, idx),
            "icon": icon,
            "visual": {
                "template": tmpl,
                "colors": _pick_palette(season_id, idx),
                "pattern": pattern,
                "sparkle": sparkle,
            },
        })
    return items


def _build_auras() -> list[dict[str, Any]]:
    legacy_specs: list[dict[str, Any]] = [
        {
            "id": "bubbles",
            "category": "aura",
            "legacyId": "bubbles",
            "name": "Sea Bubbles",
            "desc": "Gentle translucent ocean micro-bubbles rising around you.",
            "tier": "common",
            "season": "all",
            "level": 1,
            "price": 10,
            "icon": "bubble_chart",
            "visual": {
                "particle": "bubble",
                "motion": "rise",
                "count": 8,
                "colors": ["#bae6fd", "#e0f2fe", "#ffffff"],
                "speed": 0.9,
                "size": 1.0,
                "glow": 0.35,
            },
        },
        {
            "id": "starlight",
            "category": "aura",
            "legacyId": "starlight",
            "name": "Starlight Halo",
            "desc": "Four-point pastel starlight sparkles in gentle orbit.",
            "tier": "common",
            "season": "all",
            "level": 1,
            "price": 14,
            "icon": "auto_awesome",
            "visual": {
                "particle": "star",
                "motion": "orbit",
                "count": 6,
                "colors": ["#fef08a", "#e9d5ff", "#ffffff"],
                "speed": 0.85,
                "size": 1.0,
                "glow": 0.55,
            },
        },
        {
            "id": "biolum",
            "category": "aura",
            "legacyId": "biolum",
            "name": "Biolum Glow",
            "desc": "Deep-sea cyan and lilac bioluminescent reef ring.",
            "tier": "uncommon",
            "season": "all",
            "level": 3,
            "price": 35,
            "icon": "flare",
            "visual": {
                "particle": "firefly",
                "motion": "halo_ring",
                "count": 10,
                "colors": ["#2dd4bf", "#a78bfa", "#67e8f9"],
                "speed": 1.0,
                "size": 1.05,
                "glow": 0.8,
            },
        },
        {
            "id": "aurora",
            "category": "aura",
            "legacyId": "aurora",
            "name": "Prism Aurora",
            "desc": "Iridescent aurora prism halo celebrating steady mastery.",
            "tier": "rare",
            "season": "all",
            "level": 6,
            "price": 60,
            "icon": "palette",
            "visual": {
                "particle": "diamond",
                "motion": "spiral",
                "count": 12,
                "colors": ["#38bdf8", "#a78bfa", "#f472b6"],
                "speed": 1.15,
                "size": 1.15,
                "glow": 0.9,
            },
        },
    ]

    pinned: list[dict[str, Any]] = [
        {
            "name": "Mooncake Lantern Aura",
            "desc": "Warm Trung thu lanterns swaying gently beside a golden crescent moon.",
            "tier": "epic",
            "season": "mid_autumn",
            "particle": "lantern",
            "motion": "drift",
            "icon": "bedtime",
        },
        {
            "name": "Sakura Flurry Halo",
            "desc": "Weightless pink sakura blossoms swirling around in a spring breeze.",
            "tier": "rare",
            "season": "spring",
            "particle": "sakura",
            "motion": "spiral",
            "icon": "local_florist",
        },
        {
            "name": "Tết Lucky Coin Orbit",
            "desc": "Spinning golden lucky coins and crimson embers ringing in Lunar New Year.",
            "tier": "legendary",
            "season": "lunar_new_year",
            "particle": "coin",
            "motion": "orbit",
            "icon": "celebration",
        },
        {
            "name": "Spooky Pumpkin Waltz",
            "desc": "Playful mini pumpkins and glowing ghosts orbiting on Halloween night.",
            "tier": "rare",
            "season": "halloween",
            "particle": "pumpkin",
            "motion": "orbit",
            "icon": "dark_mode",
        },
        {
            "name": "Snowfall Candy Drift",
            "desc": "Sweet peppermint candies and frosty flakes drifting smoothly downward.",
            "tier": "uncommon",
            "season": "christmas",
            "particle": "candy",
            "motion": "fall",
            "icon": "park",
        },
        {
            "name": "Heartstring Twinkle",
            "desc": "Tender floating hearts pulsing in rhythm with every smile.",
            "tier": "common",
            "season": "valentine",
            "particle": "heart",
            "motion": "pulse",
            "icon": "favorite",
        },
    ]

    particle_meta: list[tuple[str, str, str]] = [
        ("bubble", "Bubble Ring", "bubble_chart"),
        ("star", "Starlight Orbit", "star"),
        ("sparkle", "Sparkle Veil", "auto_awesome"),
        ("petal", "Petal Drift", "local_florist"),
        ("sakura", "Sakura Swirl", "local_florist"),
        ("leaf", "Leaf Breeze", "eco"),
        ("maple", "Maple Cascade", "eco"),
        ("snowflake", "Snowflake Flurry", "ac_unit"),
        ("heart", "Heart Halo", "favorite"),
        ("note", "Melody Ring", "music_note"),
        ("firefly", "Firefly Mist", "flare"),
        ("ember", "Ember Glow", "wb_sunny"),
        ("raindrop", "Raindrop Veil", "water_drop"),
        ("lantern", "Lantern Float", "celebration"),
        ("confetti", "Confetti Aura", "celebration"),
        ("moon", "Crescent Orbit", "bedtime"),
        ("sun", "Sunbeam Ring", "wb_sunny"),
        ("cloud", "Cloudlet Halo", "cloud"),
        ("diamond", "Prism Gem Ring", "diamond"),
        ("coin", "Lucky Coin Orbit", "stars"),
        ("ghost", "Friendly Phantom", "dark_mode"),
        ("pumpkin", "Pumpkin Lanterns", "dark_mode"),
        ("candy", "Sugar Spark", "cake"),
        ("clover", "Clover Charm", "eco"),
    ]

    slots = _assign_slots(2)
    remaining_slots = list(slots)
    for spec in legacy_specs:
        for i, (t, s) in enumerate(remaining_slots):
            if t == spec["tier"] and s == spec["season"]:
                remaining_slots.pop(i)
                break
        else:
            remaining_slots.pop(0)

    items: list[dict[str, Any]] = list(legacy_specs)
    used_names = {x["name"] for x in items}
    used_ids = {x["id"] for x in items}

    for p_idx, p in enumerate(pinned):
        match_i = next(
            (i for i, (t, s) in enumerate(remaining_slots) if t == p["tier"] and s == p["season"]),
            next((i for i, (_t, s) in enumerate(remaining_slots) if s == p["season"]), 0),
        )
        t_id, s_id = remaining_slots.pop(match_i)
        item_id = f"aur_{_slug(p['name'])}"
        used_names.add(p["name"])
        used_ids.add(item_id)
        items.append({
            "id": item_id,
            "category": "aura",
            "name": p["name"],
            "desc": p["desc"],
            "tier": t_id,
            "season": s_id,
            "level": _tier_level(t_id, p_idx),
            "price": _tier_price(t_id, p_idx),
            "icon": p["icon"],
            "visual": {
                "particle": p["particle"],
                "motion": p["motion"],
                "count": 6 + (p_idx % 6),
                "colors": _pick_palette(s_id, p_idx),
                "speed": round(0.75 + (p_idx % 4) * 0.15, 2),
                "size": round(0.9 + (p_idx % 3) * 0.12, 2),
                "glow": round(0.45 + (p_idx % 4) * 0.15, 2),
            },
        })

    season_counters: dict[str, int] = {}
    for idx, (tier_id, season_id) in enumerate(remaining_slots):
        s_cnt = season_counters.get(season_id, 0)
        season_counters[season_id] = s_cnt + 1
        part, noun, icon = particle_meta[idx % len(particle_meta)]
        motion = AURA_MOTIONS[(idx + s_cnt) % len(AURA_MOTIONS)]
        theme_word, theme_adj = _season_label_for_slot(season_id, s_cnt)
        candidate = f"{theme_word} {noun}"
        if candidate in used_names:
            candidate = f"{_TIER_EPITHET[tier_id]} {theme_word} {noun}"
        suffix_num = 2
        base_cand = candidate
        while candidate in used_names:
            candidate = f"{base_cand} {['II', 'III', 'IV', 'V'][suffix_num - 2]}"
            suffix_num += 1
        item_id = f"aur_{_slug(candidate)}"
        while item_id in used_ids:
            item_id = f"{item_id}_{idx}"
        used_names.add(candidate)
        used_ids.add(item_id)
        tier_boost = {"common": 0, "uncommon": 1, "rare": 2, "epic": 4, "legendary": 6, "mythic": 8}[tier_id]
        items.append({
            "id": item_id,
            "category": "aura",
            "name": candidate,
            "desc": f"{theme_adj.capitalize()} {part} aura moving in a smooth {motion.replace('_', ' ')} pattern.",
            "tier": tier_id,
            "season": season_id,
            "level": _tier_level(tier_id, idx),
            "price": _tier_price(tier_id, idx),
            "icon": icon,
            "visual": {
                "particle": part,
                "motion": motion,
                "count": min(14, 4 + tier_boost + (idx % 3)),
                "colors": _pick_palette(season_id, idx)[: (2 if idx % 3 == 0 else 3)],
                "speed": round(0.55 + ((idx % 10) * 0.1), 2),
                "size": round(0.75 + ((idx % 6) * 0.1), 2),
                "glow": round(min(1.0, 0.25 + tier_boost * 0.08 + (idx % 3) * 0.06), 2),
            },
        })
    return items


def _build_effects() -> list[dict[str, Any]]:
    burst_meta: list[tuple[str, str, str]] = [
        ("hearts", "Heart Pop", "favorite"),
        ("stars", "Starburst", "star"),
        ("confetti", "Confetti Pop", "celebration"),
        ("bubbles", "Bubble Burst", "bubble_chart"),
        ("sparkles", "Sparkle Bloom", "auto_awesome"),
        ("petals", "Petal Shower", "local_florist"),
        ("snow", "Frost Flurry", "ac_unit"),
        ("fireworks", "Firework Bloom", "celebration"),
        ("ripples", "Aqua Ripples", "waves"),
        ("notes", "Chord Burst", "music_note"),
        ("rainbow", "Prism Arc", "palette"),
        ("lightning", "Volt Spark", "bolt"),
    ]

    pinned: list[dict[str, Any]] = [
        {
            "name": "Tết Firecracker Bloom",
            "desc": "Brilliant scarlet-and-gold fireworks popping cheerfully on every tap.",
            "tier": "epic",
            "season": "lunar_new_year",
            "burst": "fireworks",
            "icon": "celebration",
            "gravity": -0.35,
        },
        {
            "name": "Sakura Wind Burst",
            "desc": "Swirling cherry blossoms fluttering out on tap and milestone celebrations.",
            "tier": "rare",
            "season": "spring",
            "burst": "petals",
            "icon": "local_florist",
            "gravity": 0.25,
        },
        {
            "name": "Trung Thu Moonlit Ripples",
            "desc": "Golden pond ripples and lantern sparks expanding outward.",
            "tier": "rare",
            "season": "mid_autumn",
            "burst": "ripples",
            "icon": "bedtime",
            "gravity": 0.0,
        },
        {
            "name": "Witching Hour Lightning",
            "desc": "Playful violet arcs and golden stars crackling around your companion.",
            "tier": "epic",
            "season": "halloween",
            "burst": "lightning",
            "icon": "bolt",
            "gravity": -0.1,
        },
        {
            "name": "Christmas Eve Snowburst",
            "desc": "Crisp holiday snow and emerald sparkles fluttering gently to rest.",
            "tier": "uncommon",
            "season": "christmas",
            "burst": "snow",
            "icon": "park",
            "gravity": 0.4,
        },
        {
            "name": "Cupid Double Heartbeat",
            "desc": "Warm blush hearts blooming upward with a soft concentric ring.",
            "tier": "common",
            "season": "valentine",
            "burst": "hearts",
            "icon": "favorite",
            "gravity": -0.5,
        },
        {
            "name": "Celestial Prism Supernova",
            "desc": "Full-spectrum mythic rainbow ring and cascading prism stars.",
            "tier": "mythic",
            "season": "all",
            "burst": "rainbow",
            "icon": "auto_awesome",
            "gravity": -0.25,
        },
    ]

    slots = _assign_slots(3)
    remaining_slots = list(slots)
    items: list[dict[str, Any]] = []
    used_names: set[str] = set()
    used_ids: set[str] = set()

    for p_idx, p in enumerate(pinned):
        match_i = next(
            (i for i, (t, s) in enumerate(remaining_slots) if t == p["tier"] and s == p["season"]),
            next((i for i, (_t, s) in enumerate(remaining_slots) if s == p["season"]), 0),
        )
        t_id, s_id = remaining_slots.pop(match_i)
        item_id = f"eff_{_slug(p['name'])}"
        used_names.add(p["name"])
        used_ids.add(item_id)
        items.append({
            "id": item_id,
            "category": "effect",
            "name": p["name"],
            "desc": p["desc"],
            "tier": t_id,
            "season": s_id,
            "level": _tier_level(t_id, p_idx),
            "price": _tier_price(t_id, p_idx),
            "icon": p["icon"],
            "visual": {
                "burst": p["burst"],
                "ring": True,
                "count": 14 + (p_idx % 8),
                "colors": _pick_palette(s_id, p_idx),
                "duration": 950 + (p_idx % 4) * 140,
                "gravity": p["gravity"],
            },
        })

    season_counters: dict[str, int] = {}
    for idx, (tier_id, season_id) in enumerate(remaining_slots):
        s_cnt = season_counters.get(season_id, 0)
        season_counters[season_id] = s_cnt + 1
        burst, noun, icon = burst_meta[idx % len(burst_meta)]
        theme_word, theme_adj = _season_label_for_slot(season_id, s_cnt)
        candidate = f"{theme_word} {noun}"
        if candidate in used_names:
            candidate = f"{_TIER_EPITHET[tier_id]} {theme_word} {noun}"
        suffix_num = 2
        base_cand = candidate
        while candidate in used_names:
            candidate = f"{base_cand} {['II', 'III', 'IV', 'V'][suffix_num - 2]}"
            suffix_num += 1
        item_id = f"eff_{_slug(candidate)}"
        while item_id in used_ids:
            item_id = f"{item_id}_{idx}"
        used_names.add(candidate)
        used_ids.add(item_id)
        tier_count = {"common": 8, "uncommon": 11, "rare": 14, "epic": 18, "legendary": 21, "mythic": 24}[tier_id]
        items.append({
            "id": item_id,
            "category": "effect",
            "name": candidate,
            "desc": f"{theme_adj.capitalize()} {burst} burst effect played on tap and reward milestones.",
            "tier": tier_id,
            "season": season_id,
            "level": _tier_level(tier_id, idx),
            "price": _tier_price(tier_id, idx),
            "icon": icon,
            "visual": {
                "burst": burst,
                "ring": (idx % 2 == 0) or tier_id in ("epic", "legendary", "mythic"),
                "count": min(24, max(6, tier_count - (idx % 3))),
                "colors": _pick_palette(season_id, idx),
                "duration": 750 + (idx % 6) * 150,
                "gravity": round(-0.8 + ((idx % 9) * 0.2), 2),
            },
        })
    return items


def _build_actions() -> list[dict[str, Any]]:
    # Preserve all 6 CompanionCast signatureTrick IDs as canonical action items.
    legacy_specs: list[dict[str, Any]] = [
        {
            "id": "prismatic_splash",
            "category": "action",
            "legacyId": "prismatic_splash",
            "name": "Prismatic Splash",
            "desc": "Aqua's signature joyful leap with a shimmering rainbow droplet splash.",
            "tier": "common",
            "season": "all",
            "level": 1,
            "price": 10,
            "icon": "water_drop",
            "visual": {
                "steps": [
                    {"prim": "squash", "amount": 0.8, "duration": 260, "count": 1},
                    {"prim": "hop", "amount": 1.25, "duration": 520, "count": 2},
                    {"prim": "twirl", "amount": 1.1, "duration": 620, "count": 1},
                ],
                "expression": "excited",
                "effect": "bubbles",
            },
        },
        {
            "id": "tentacle_drum",
            "category": "action",
            "legacyId": "tentacle_drum",
            "name": "Tentacle Boogie",
            "desc": "Octo's signature rhythmic tentacle groove and bouncy beat.",
            "tier": "common",
            "season": "all",
            "level": 1,
            "price": 10,
            "icon": "music_note",
            "visual": {
                "steps": [
                    {"prim": "wiggle", "amount": 1.2, "duration": 640, "count": 2},
                    {"prim": "dance", "amount": 1.1, "duration": 900, "count": 2},
                    {"prim": "bounce", "amount": 0.9, "duration": 420, "count": 1},
                ],
                "expression": "happy",
                "effect": "notes",
            },
        },
        {
            "id": "sonar_flip",
            "category": "action",
            "legacyId": "sonar_flip",
            "name": "Sonic Backflip",
            "desc": "Finn's acrobatic dolphin backflip trailing bright sonar ripples.",
            "tier": "common",
            "season": "all",
            "level": 1,
            "price": 12,
            "icon": "sports_gymnastics",
            "visual": {
                "steps": [
                    {"prim": "dash", "amount": 1.0, "duration": 360, "count": 1},
                    {"prim": "flip", "amount": 1.4, "duration": 820, "count": 1},
                    {"prim": "float", "amount": 0.9, "duration": 420, "count": 1},
                ],
                "expression": "excited",
                "effect": "ripples",
            },
        },
        {
            "id": "rainbow_spout",
            "category": "action",
            "legacyId": "rainbow_spout",
            "name": "Rainbow Spout",
            "desc": "Moby's cozy whale breach sending a joyful prism spray overhead.",
            "tier": "common",
            "season": "all",
            "level": 1,
            "price": 12,
            "icon": "waves",
            "visual": {
                "steps": [
                    {"prim": "stretch", "amount": 1.15, "duration": 460, "count": 1},
                    {"prim": "bounce", "amount": 1.2, "duration": 680, "count": 2},
                    {"prim": "nod", "amount": 0.85, "duration": 400, "count": 1},
                ],
                "expression": "happy",
                "effect": "rainbow",
            },
        },
        {
            "id": "constellation_glide",
            "category": "action",
            "legacyId": "constellation_glide",
            "name": "Constellation Glide",
            "desc": "Raya's serene manta glide tracing sparkling starlight arcs.",
            "tier": "common",
            "season": "all",
            "level": 1,
            "price": 14,
            "icon": "auto_awesome",
            "visual": {
                "steps": [
                    {"prim": "float", "amount": 1.1, "duration": 600, "count": 1},
                    {"prim": "glide", "amount": 1.3, "duration": 980, "count": 2},
                    {"prim": "sway", "amount": 0.9, "duration": 520, "count": 1},
                ],
                "expression": "happy",
                "effect": "stars",
            },
        },
        {
            "id": "chomp_spin",
            "category": "action",
            "legacyId": "chomp_spin",
            "name": "Chomp Whirl",
            "desc": "Chomp's playful mini-shark whirl ending in a proud fin wave.",
            "tier": "common",
            "season": "all",
            "level": 1,
            "price": 14,
            "icon": "bolt",
            "visual": {
                "steps": [
                    {"prim": "spin", "amount": 1.35, "duration": 780, "count": 2},
                    {"prim": "dash", "amount": 1.0, "duration": 380, "count": 1},
                    {"prim": "wave", "amount": 1.0, "duration": 460, "count": 1},
                ],
                "expression": "excited",
                "effect": "sparkles",
            },
        },
    ]

    prim_moves: list[tuple[str, str, str, str]] = [
        ("hop", "Hop", "sports_gymnastics", "happy"),
        ("spin", "Spin", "refresh", "excited"),
        ("flip", "Backflip", "sports_gymnastics", "excited"),
        ("wiggle", "Wiggle", "waves", "happy"),
        ("twirl", "Pirouette", "auto_awesome", "happy"),
        ("bounce", "Bounce", "arrow_upward", "excited"),
        ("glide", "Glide", "explore", "idle"),
        ("shake", "Shimmy", "bolt", "surprised"),
        ("nod", "Cheer Nod", "mood", "happy"),
        ("sway", "Sway", "music_note", "idle"),
        ("stretch", "Big Stretch", "self_improvement", "sleepy"),
        ("squash", "Squish Pop", "bubble_chart", "happy"),
        ("dash", "Zip Dash", "rocket_launch", "alert"),
        ("float", "Cloud Float", "cloud", "idle"),
        ("bow", "Gentle Bow", "volunteer_activism", "happy"),
        ("wave", "Fin Wave", "sentiment_very_satisfied", "happy"),
        ("dance", "Waltz", "music_note", "excited"),
    ]

    pinned: list[dict[str, Any]] = [
        {
            "name": "Tết Lion Dance Leap",
            "desc": "Energetic drum-beat hop and twin twirl celebrating Lunar New Year.",
            "tier": "epic",
            "season": "lunar_new_year",
            "icon": "celebration",
            "steps": [
                {"prim": "squash", "amount": 0.85, "duration": 280, "count": 1},
                {"prim": "hop", "amount": 1.35, "duration": 720, "count": 2},
                {"prim": "dance", "amount": 1.25, "duration": 1100, "count": 2},
                {"prim": "bow", "amount": 1.0, "duration": 520, "count": 1},
            ],
            "expression": "excited",
            "effect": "fireworks",
        },
        {
            "name": "Lantern Procession Glide",
            "desc": "Graceful Trung thu figure-eight glide glowing beneath the full moon.",
            "tier": "rare",
            "season": "mid_autumn",
            "icon": "bedtime",
            "steps": [
                {"prim": "float", "amount": 1.0, "duration": 700, "count": 1},
                {"prim": "glide", "amount": 1.2, "duration": 1100, "count": 2},
                {"prim": "twirl", "amount": 0.9, "duration": 680, "count": 1},
            ],
            "expression": "happy",
            "effect": "sparkles",
        },
        {
            "name": "Sakura Pirouette",
            "desc": "Springtime spin releasing a flurry of cherry-blossom petals.",
            "tier": "rare",
            "season": "spring",
            "icon": "local_florist",
            "steps": [
                {"prim": "sway", "amount": 0.85, "duration": 520, "count": 1},
                {"prim": "twirl", "amount": 1.3, "duration": 960, "count": 2},
                {"prim": "bow", "amount": 0.9, "duration": 460, "count": 1},
            ],
            "expression": "happy",
            "effect": "petals",
        },
        {
            "name": "Phantom Boo Dash",
            "desc": "Cheeky Halloween float followed by a playful surprise pop.",
            "tier": "uncommon",
            "season": "halloween",
            "icon": "dark_mode",
            "steps": [
                {"prim": "float", "amount": 1.15, "duration": 620, "count": 1},
                {"prim": "dash", "amount": 1.2, "duration": 440, "count": 1},
                {"prim": "wiggle", "amount": 1.0, "duration": 520, "count": 2},
            ],
            "expression": "surprised",
            "effect": "stars",
        },
        {
            "name": "Sleigh Bell Jig",
            "desc": "Merry Christmas bounce and rhythmic side-to-side holiday dance.",
            "tier": "uncommon",
            "season": "christmas",
            "icon": "park",
            "steps": [
                {"prim": "hop", "amount": 1.0, "duration": 480, "count": 2},
                {"prim": "dance", "amount": 1.15, "duration": 1000, "count": 2},
            ],
            "expression": "excited",
            "effect": "snow",
        },
        {
            "name": "Cupid Bow & Flutter",
            "desc": "Sweet Valentine curtsy bow with floating hearts and happy wiggles.",
            "tier": "common",
            "season": "valentine",
            "icon": "favorite",
            "steps": [
                {"prim": "bow", "amount": 1.0, "duration": 540, "count": 1},
                {"prim": "wiggle", "amount": 0.9, "duration": 520, "count": 2},
            ],
            "expression": "happy",
            "effect": "hearts",
        },
    ]

    slots = _assign_slots(4)
    remaining_slots = list(slots)
    for spec in legacy_specs:
        for i, (t, s) in enumerate(remaining_slots):
            if t == spec["tier"] and s == spec["season"]:
                remaining_slots.pop(i)
                break
        else:
            remaining_slots.pop(0)

    items: list[dict[str, Any]] = list(legacy_specs)
    used_names = {x["name"] for x in items}
    used_ids = {x["id"] for x in items}

    for p_idx, p in enumerate(pinned):
        match_i = next(
            (i for i, (t, s) in enumerate(remaining_slots) if t == p["tier"] and s == p["season"]),
            next((i for i, (_t, s) in enumerate(remaining_slots) if s == p["season"]), 0),
        )
        t_id, s_id = remaining_slots.pop(match_i)
        item_id = f"act_{_slug(p['name'])}"
        used_names.add(p["name"])
        used_ids.add(item_id)
        items.append({
            "id": item_id,
            "category": "action",
            "name": p["name"],
            "desc": p["desc"],
            "tier": t_id,
            "season": s_id,
            "level": _tier_level(t_id, p_idx),
            "price": _tier_price(t_id, p_idx),
            "icon": p["icon"],
            "visual": {
                "steps": p["steps"],
                "expression": p["expression"],
                "effect": p["effect"],
            },
        })

    season_counters: dict[str, int] = {}
    for idx, (tier_id, season_id) in enumerate(remaining_slots):
        s_cnt = season_counters.get(season_id, 0)
        season_counters[season_id] = s_cnt + 1
        prim1, noun, icon, expr = prim_moves[idx % len(prim_moves)]
        prim2 = ACTION_PRIMS[(idx + 5) % len(ACTION_PRIMS)]
        prim3 = ACTION_PRIMS[(idx + 11) % len(ACTION_PRIMS)]
        theme_word, theme_adj = _season_label_for_slot(season_id, s_cnt)
        candidate = f"{theme_word} {noun}"
        if candidate in used_names:
            candidate = f"{_TIER_EPITHET[tier_id]} {theme_word} {noun}"
        suffix_num = 2
        base_cand = candidate
        while candidate in used_names:
            candidate = f"{base_cand} {['II', 'III', 'IV', 'V'][suffix_num - 2]}"
            suffix_num += 1
        item_id = f"act_{_slug(candidate)}"
        while item_id in used_ids:
            item_id = f"{item_id}_{idx}"
        used_names.add(candidate)
        used_ids.add(item_id)

        step_count = 2 if tier_id in ("common", "uncommon") else 3
        amt1 = round(0.7 + ((idx % 6) * 0.12), 2)
        amt2 = round(0.65 + (((idx + 3) % 6) * 0.12), 2)
        steps = [
            {"prim": prim1, "amount": min(1.5, amt1), "duration": 540 + (idx % 4) * 120, "count": 1 + (idx % 2)},
            {"prim": prim2, "amount": min(1.5, amt2), "duration": 620 + (idx % 3) * 140, "count": 1},
        ]
        if step_count == 3:
            steps.append({"prim": prim3, "amount": 0.95, "duration": 560, "count": 1})
        burst = EFFECT_BURSTS[(idx + s_cnt) % len(EFFECT_BURSTS)] if (tier_id != "common" or idx % 2 == 0) else ""
        items.append({
            "id": item_id,
            "category": "action",
            "name": candidate,
            "desc": f"{theme_adj.capitalize()} choreographed routine linking {prim1} and {prim2}.",
            "tier": tier_id,
            "season": season_id,
            "level": _tier_level(tier_id, idx),
            "price": _tier_price(tier_id, idx),
            "icon": icon,
            "visual": {
                "steps": steps,
                "expression": expr,
                "effect": burst,
            },
        })
    return items


def _build_behaviors(actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    actions_by_season: dict[str, list[str]] = {}
    all_action_ids: list[str] = []
    for act in actions:
        all_action_ids.append(act["id"])
        actions_by_season.setdefault(act["season"], []).append(act["id"])

    def _pick_action(season_id: str, idx: int) -> str:
        pool = actions_by_season.get(season_id) or all_action_ids
        return pool[idx % len(pool)]

    routine_archetypes: list[tuple[str, str, str, float, list[int]]] = [
        ("Study Companion", "menu_book", "focused", 0.05, [35, 90]),
        ("Cozy Tea Time", "coffee", "cozy", -0.05, [45, 120]),
        ("Daydream Drift", "cloud", "serene", -0.15, [60, 150]),
        ("Peppy Cheer", "auto_awesome", "playful", 0.22, [25, 75]),
        ("Stargazer Watch", "bedtime", "calm", -0.1, [50, 140]),
        ("Code Buddy", "terminal", "focused", 0.1, [30, 85]),
        ("Sketchbook Muse", "palette", "curious", 0.08, [40, 110]),
        ("Music Sway", "headphones", "happy", 0.18, [25, 70]),
        ("Naptime Snuggle", "bedtime", "sleepy", -0.25, [90, 240]),
        ("Explorer Patrol", "explore", "curious", 0.15, [30, 80]),
    ]

    pinned: list[dict[str, Any]] = [
        {
            "name": "Tết Fortune Host",
            "desc": "Greets your desktop with cheerful bows, fireworks, and lucky Lunar New Year energy.",
            "tier": "epic",
            "season": "lunar_new_year",
            "icon": "celebration",
            "mood": "festive",
            "energy": 0.24,
            "interval": [30, 85],
            "prop": "sparkle",
            "expression": "excited",
        },
        {
            "name": "Trung Thu Moonwatcher",
            "desc": "Floats beside a soft crescent moon prop and glides dreamily between tasks.",
            "tier": "rare",
            "season": "mid_autumn",
            "icon": "bedtime",
            "mood": "serene",
            "energy": -0.05,
            "interval": [40, 120],
            "prop": "moon",
            "expression": "happy",
        },
        {
            "name": "Sakura Cafe Muse",
            "desc": "Sips cozy coffee beneath drifting spring thoughts and gentle humming.",
            "tier": "uncommon",
            "season": "spring",
            "icon": "local_florist",
            "mood": "cozy",
            "energy": 0.05,
            "interval": [35, 100],
            "prop": "coffee",
            "expression": "happy",
        },
        {
            "name": "Midnight Trickster",
            "desc": "Peeks playfully around the screen with alert sparks and sudden dashes.",
            "tier": "rare",
            "season": "halloween",
            "icon": "dark_mode",
            "mood": "playful",
            "energy": 0.2,
            "interval": [25, 70],
            "prop": "magnifying_glass",
            "expression": "surprised",
        },
        {
            "name": "Fireside Cocoa Nap",
            "desc": "Settles into cozy winter humming, warm mugs, and peaceful micro-naps.",
            "tier": "common",
            "season": "christmas",
            "icon": "park",
            "mood": "sleepy",
            "energy": -0.2,
            "interval": [60, 180],
            "prop": "coffee",
            "expression": "sleepy",
        },
        {
            "name": "Sweetheart Serenade",
            "desc": "Sways softly with headphones and affectionate happy expressions.",
            "tier": "uncommon",
            "season": "valentine",
            "icon": "favorite",
            "mood": "happy",
            "energy": 0.12,
            "interval": [30, 90],
            "prop": "headphones",
            "expression": "happy",
        },
    ]

    slots = _assign_slots(5)
    remaining_slots = list(slots)
    items: list[dict[str, Any]] = []
    used_names: set[str] = set()
    used_ids: set[str] = set()

    for p_idx, p in enumerate(pinned):
        match_i = next(
            (i for i, (t, s) in enumerate(remaining_slots) if t == p["tier"] and s == p["season"]),
            next((i for i, (_t, s) in enumerate(remaining_slots) if s == p["season"]), 0),
        )
        t_id, s_id = remaining_slots.pop(match_i)
        item_id = f"beh_{_slug(p['name'])}"
        used_names.add(p["name"])
        used_ids.add(item_id)
        items.append({
            "id": item_id,
            "category": "behavior",
            "name": p["name"],
            "desc": p["desc"],
            "tier": t_id,
            "season": s_id,
            "level": _tier_level(t_id, p_idx),
            "price": _tier_price(t_id, p_idx),
            "icon": p["icon"],
            "visual": {
                "habits": [
                    {"kind": "action", "ref": _pick_action(s_id, p_idx), "weight": 3},
                    {"kind": "prop", "ref": p["prop"], "weight": 2},
                    {"kind": "expression", "ref": p["expression"], "weight": 2},
                    {"kind": "hum", "ref": "", "weight": 1},
                ],
                "interval": p["interval"],
                "energy": p["energy"],
                "mood": p["mood"],
            },
        })

    season_counters: dict[str, int] = {}
    for idx, (tier_id, season_id) in enumerate(remaining_slots):
        s_cnt = season_counters.get(season_id, 0)
        season_counters[season_id] = s_cnt + 1
        noun, icon, mood, base_energy, base_interval = routine_archetypes[idx % len(routine_archetypes)]
        theme_word, theme_adj = _season_label_for_slot(season_id, s_cnt)
        candidate = f"{theme_word} {noun}"
        if candidate in used_names:
            candidate = f"{_TIER_EPITHET[tier_id]} {theme_word} {noun}"
        suffix_num = 2
        base_cand = candidate
        while candidate in used_names:
            candidate = f"{base_cand} {['II', 'III', 'IV', 'V'][suffix_num - 2]}"
            suffix_num += 1
        item_id = f"beh_{_slug(candidate)}"
        while item_id in used_ids:
            item_id = f"{item_id}_{idx}"
        used_names.add(candidate)
        used_ids.add(item_id)

        prop = AMBIENT_PROPS[(idx + s_cnt) % len(AMBIENT_PROPS)]
        expr = AQUA_EXPRESSIONS[(idx + 2) % len(AQUA_EXPRESSIONS)]
        extra_kind = ("look_around", "nap", "hum")[idx % 3]
        habits = [
            {"kind": "action", "ref": _pick_action(season_id, idx), "weight": 1 + ((idx + 2) % 4)},
            {"kind": "prop", "ref": prop, "weight": 1 + ((idx + 1) % 3)},
            {"kind": "expression", "ref": expr, "weight": 1 + (idx % 3)},
            {"kind": extra_kind, "ref": "", "weight": 1 + (idx % 2)},
        ]
        min_sec = max(20, min(300, base_interval[0] + (idx % 4) * 5))
        max_sec = max(min_sec + 15, min(600, base_interval[1] + (idx % 5) * 20))
        energy = round(max(-0.3, min(0.3, base_energy + ((idx % 5) - 2) * 0.03)), 2)
        items.append({
            "id": item_id,
            "category": "behavior",
            "name": candidate,
            "desc": f"{theme_adj.capitalize()} autonomous idle routine blending {prop.replace('_', ' ')} props and {extra_kind.replace('_', ' ')}.",
            "tier": tier_id,
            "season": season_id,
            "level": _tier_level(tier_id, idx),
            "price": _tier_price(tier_id, idx),
            "icon": icon,
            "visual": {
                "habits": habits,
                "interval": [min_sec, max_sec],
                "energy": energy,
                "mood": mood,
            },
        })
    return items


# ---------------------------------------------------------------- Public API

def season_active(season_id: str, date_obj: _dt.date | _dt.datetime | str | None = None) -> bool:
    sid = str(season_id or "all").strip()
    if not sid or sid == "all":
        return True
    s = SEASON_BY_ID.get(sid)
    if s is None:
        return False
    if date_obj is None:
        d = _dt.date.today()
    elif isinstance(date_obj, _dt.datetime):
        d = date_obj.date()
    elif isinstance(date_obj, _dt.date):
        d = date_obj
    else:
        d = _dt.date.fromisoformat(str(date_obj).strip()[:10])
    mmdd = d.month * 100 + d.day
    for win in s.get("windows") or ():
        start = int(win["startMonth"]) * 100 + int(win["startDay"])
        end = int(win["endMonth"]) * 100 + int(win["endDay"])
        if start <= end:
            if start <= mmdd <= end:
                return True
        else:
            if mmdd >= start or mmdd <= end:
                return True
    return False


def active_seasons(date_obj: _dt.date | _dt.datetime | str | None = None) -> list[str]:
    return [s["id"] for s in SEASONS if season_active(s["id"], date_obj)]


def build_catalog() -> dict[str, Any]:
    accessories = _build_accessories()
    clothes = _build_clothes()
    auras = _build_auras()
    effects = _build_effects()
    actions = _build_actions()
    behaviors = _build_behaviors(actions)

    items = accessories + clothes + auras + effects + actions + behaviors

    legacy_map: dict[str, str] = {}
    for it in items:
        lid = it.get("legacyId")
        if lid:
            legacy_map[str(lid)] = it["id"]

    # Validate internal invariants cleanly on build.
    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    for it in items:
        if it["id"] in seen_ids:
            raise ValueError(f"Duplicate item id: {it['id']}")
        if it["name"] in seen_names:
            raise ValueError(f"Duplicate item name: {it['name']}")
        seen_ids.add(it["id"])
        seen_names.add(it["name"])

    return {
        "version": 1,
        "tiers": [dict(t) for t in TIERS],
        "categories": [dict(c) for c in CATEGORIES],
        "seasons": [dict(s) for s in SEASONS],
        "items": items,
        "legacyMap": legacy_map,
    }


def render_js(catalog: dict[str, Any] | None = None) -> str:
    data = catalog if catalog is not None else build_catalog()
    tiers_json = json.dumps(data["tiers"], ensure_ascii=False, indent=2)
    cats_json = json.dumps(data["categories"], ensure_ascii=False, indent=2)
    seasons_json = json.dumps(data["seasons"], ensure_ascii=False, indent=2)
    items_json = json.dumps(data["items"], ensure_ascii=False, indent=2)
    legacy_json = json.dumps(data["legacyMap"], ensure_ascii=False, indent=2)

    return f""".pragma library
// Auto-generated by scripts/aqua/wardrobe_catalog.py --write-js. Do not edit by hand.

var tiers = {tiers_json};

var categories = {cats_json};

var seasons = {seasons_json};

var items = {items_json};

var legacyMap = {legacy_json};

var _byId = {{}};
var _byCategory = {{}};
var _tierById = {{}};
var _seasonById = {{}};

(function _initLookups() {{
    var i;
    for (i = 0; i < tiers.length; ++i) {{
        _tierById[tiers[i].id] = tiers[i];
    }}
    for (i = 0; i < seasons.length; ++i) {{
        _seasonById[seasons[i].id] = seasons[i];
    }}
    for (i = 0; i < categories.length; ++i) {{
        _byCategory[categories[i].id] = [];
    }}
    for (i = 0; i < items.length; ++i) {{
        var it = items[i];
        _byId[it.id] = it;
        if (Object.prototype.hasOwnProperty.call(_byCategory, it.category)) {{
            _byCategory[it.category].push(it);
        }}
    }}
}})();

function resolveId(id) {{
    if (id === undefined || id === null) return "";
    var key = String(id).trim();
    if (!key) return "";
    if (Object.prototype.hasOwnProperty.call(_byId, key)) return key;
    var lower = key.toLowerCase();
    if (Object.prototype.hasOwnProperty.call(_byId, lower)) return lower;
    if (Object.prototype.hasOwnProperty.call(legacyMap, key)) return legacyMap[key];
    if (Object.prototype.hasOwnProperty.call(legacyMap, lower)) return legacyMap[lower];
    return "";
}}

function byId(id) {{
    var resolved = resolveId(id);
    return resolved ? _byId[resolved] : null;
}}

function forCategory(cat) {{
    var key = String(cat || "").trim().toLowerCase();
    if (!Object.prototype.hasOwnProperty.call(_byCategory, key)) return [];
    return _byCategory[key].slice();
}}

function tierInfo(id) {{
    var key = String(id || "").trim().toLowerCase();
    return Object.prototype.hasOwnProperty.call(_tierById, key) ? _tierById[key] : null;
}}

function tierRank(tierId) {{
    var t = tierInfo(tierId);
    return t && typeof t.rank === "number" ? t.rank : 0;
}}

function itemTierRank(itemId) {{
    var it = byId(itemId);
    return it ? tierRank(it.tier) : 0;
}}

function tierPerks(tierId) {{
    var t = tierInfo(tierId);
    return (t && Array.isArray(t.perks)) ? t.perks.slice() : [];
}}

function seasonInfo(id) {{
    var key = String(id || "").trim().toLowerCase();
    return Object.prototype.hasOwnProperty.call(_seasonById, key) ? _seasonById[key] : null;
}}

function _dateMonthDay(dateObj) {{
    if (dateObj !== undefined && dateObj !== null) {{
        if (typeof dateObj === "string") {{
            var m = /^(\\d{{4}})-(\\d{{1,2}})-(\\d{{1,2}})/.exec(dateObj.trim());
            if (m) {{
                return {{ month: parseInt(m[2], 10), day: parseInt(m[3], 10) }};
            }}
        }} else if (typeof dateObj.getMonth === "function") {{
            return {{ month: dateObj.getMonth() + 1, day: dateObj.getDate() }};
        }} else if (typeof dateObj === "object" && dateObj.month && dateObj.day) {{
            return {{ month: Number(dateObj.month), day: Number(dateObj.day) }};
        }}
    }}
    var now = new Date();
    return {{ month: now.getMonth() + 1, day: now.getDate() }};
}}

function seasonActive(seasonId, dateObj) {{
    var sid = String(seasonId || "all").trim().toLowerCase();
    if (!sid || sid === "all") return true;
    if (!Object.prototype.hasOwnProperty.call(_seasonById, sid)) return false;
    var season = _seasonById[sid];
    var md = _dateMonthDay(dateObj);
    var mmdd = md.month * 100 + md.day;
    var windows = season.windows || [];
    var i;
    for (i = 0; i < windows.length; ++i) {{
        var w = windows[i];
        var start = w.startMonth * 100 + w.startDay;
        var end = w.endMonth * 100 + w.endDay;
        if (start <= end) {{
            if (mmdd >= start && mmdd <= end) return true;
        }} else {{
            if (mmdd >= start || mmdd <= end) return true;
        }}
    }}
    return false;
}}

function activeSeasons(dateObj) {{
    var out = [];
    var i;
    for (i = 0; i < seasons.length; ++i) {{
        if (seasonActive(seasons[i].id, dateObj)) {{
            out.push(seasons[i].id);
        }}
    }}
    return out;
}}
"""


def write_js(output_path: Path | None = None) -> Path:
    target = output_path or (Path(__file__).resolve().parents[2] / "modules/abyss/companion/WardrobeCatalog.js")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_js(), encoding="utf-8")
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-js", action="store_true", help="Write modules/abyss/companion/WardrobeCatalog.js")
    parser.add_argument("--out", type=Path, help="Optional custom output JS path")
    parser.add_argument("--summary", action="store_true", help="Print catalog counts summary")
    args = parser.parse_args()

    cat = build_catalog()
    if args.write_js:
        written = write_js(args.out)
        print(f"Wrote {written} ({len(cat['items'])} items)")
    if args.summary or not args.write_js:
        by_cat: dict[str, int] = {}
        by_tier: dict[str, int] = {}
        by_season: dict[str, int] = {}
        for it in cat["items"]:
            by_cat[it["category"]] = by_cat.get(it["category"], 0) + 1
            by_tier[it["tier"]] = by_tier.get(it["tier"], 0) + 1
            by_season[it["season"]] = by_season.get(it["season"], 0) + 1
        print(json.dumps({
            "total": len(cat["items"]),
            "byCategory": by_cat,
            "byTier": by_tier,
            "bySeason": by_season,
            "legacyCount": len(cat["legacyMap"]),
        }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
