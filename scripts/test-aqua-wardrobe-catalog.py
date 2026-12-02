#!/usr/bin/env python3
"""Schema, seasonal window, legacy mapping, and Python<->JS sync tests for the Wardrobe Catalog."""

from __future__ import annotations

import datetime as _dt
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AQUA_DIR = ROOT / "scripts/aqua"
if str(AQUA_DIR) not in sys.path:
    sys.path.insert(0, str(AQUA_DIR))

import wardrobe_catalog as wc

JS_PATH = ROOT / "modules/abyss/companion/WardrobeCatalog.js"
CAST_PATH = ROOT / "modules/abyss/companion/CompanionCast.js"
AMBIENT_PROP_PATH = ROOT / "modules/abyss/companion/AquaAmbientProp.qml"


class WardrobeCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.catalog = wc.build_catalog()
        cls.items = cls.catalog["items"]

    def test_category_counts_tiers_seasons_and_uniqueness(self) -> None:
        expected_cats = {"accessory", "clothes", "aura", "effect", "action", "behavior"}
        expected_tiers = {"common", "uncommon", "rare", "epic", "legendary", "mythic"}
        expected_seasons = {
            "all", "spring", "summer", "autumn", "winter",
            "lunar_new_year", "valentine", "mid_autumn", "halloween", "christmas",
        }
        self.assertEqual({c["id"] for c in self.catalog["categories"]}, expected_cats)
        self.assertEqual({t["id"] for t in self.catalog["tiers"]}, expected_tiers)
        self.assertEqual({s["id"] for s in self.catalog["seasons"]}, expected_seasons)

        by_cat: dict[str, list[dict]] = {c: [] for c in expected_cats}
        seen_ids: set[str] = set()
        seen_names: set[str] = set()
        for it in self.items:
            for req in ("id", "category", "name", "desc", "tier", "season", "level", "price", "icon", "visual"):
                self.assertIn(req, it, f"Missing {req} on {it}")
            self.assertNotIn(it["id"], seen_ids, f"Duplicate id: {it['id']}")
            self.assertNotIn(it["name"], seen_names, f"Duplicate name: {it['name']}")
            seen_ids.add(it["id"])
            seen_names.add(it["name"])
            self.assertIn(it["category"], by_cat)
            by_cat[it["category"]].append(it)

        for cat, rows in by_cat.items():
            self.assertGreaterEqual(len(rows), 90, f"{cat} too few items: {len(rows)}")
            self.assertLessEqual(len(rows), 110, f"{cat} too many items: {len(rows)}")
            self.assertEqual({r["tier"] for r in rows}, expected_tiers, f"{cat} missing tiers")
            self.assertEqual({r["season"] for r in rows}, expected_seasons, f"{cat} missing seasons")

    def test_price_level_and_visual_schemas(self) -> None:
        tier_cfg = {t["id"]: t for t in wc.TIERS}
        action_ids = {it["id"] for it in self.items if it["category"] == "action"}
        prop_text = AMBIENT_PROP_PATH.read_text(encoding="utf-8")

        hex_re = re.compile(r"^#[0-9a-fA-F]{6}$")
        for it in self.items:
            t = tier_cfg[it["tier"]]
            self.assertGreaterEqual(it["level"], t["minLevel"], it["id"])
            self.assertGreaterEqual(it["price"], t["priceMin"], it["id"])
            self.assertLessEqual(it["price"], t["priceMax"], it["id"])
            v = it["visual"]
            cat = it["category"]

            if cat == "accessory":
                self.assertIn(v["template"], wc.ACCESSORY_TEMPLATES, it["id"])
                self.assertIn(v["pattern"], wc.PATTERNS, it["id"])
                self.assertIsInstance(v["sparkle"], bool)
                self.assertGreater(v["scale"], 0.5)
                self.assertEqual(len(v["colors"]), 3)
                for col in v["colors"]:
                    self.assertRegex(col, hex_re)
            elif cat == "clothes":
                self.assertIn(v["template"], wc.CLOTHES_TEMPLATES, it["id"])
                self.assertIn(v["pattern"], wc.PATTERNS, it["id"])
                self.assertIsInstance(v["sparkle"], bool)
                self.assertEqual(len(v["colors"]), 3)
                for col in v["colors"]:
                    self.assertRegex(col, hex_re)
            elif cat == "aura":
                self.assertIn(v["particle"], wc.AURA_PARTICLES, it["id"])
                self.assertIn(v["motion"], wc.AURA_MOTIONS, it["id"])
                self.assertTrue(4 <= v["count"] <= 14, it["id"])
                self.assertTrue(2 <= len(v["colors"]) <= 3, it["id"])
                for col in v["colors"]:
                    self.assertRegex(col, hex_re)
                self.assertTrue(0.5 <= v["speed"] <= 1.6, it["id"])
                self.assertTrue(0.7 <= v["size"] <= 1.4, it["id"])
                self.assertTrue(0.0 <= v["glow"] <= 1.0, it["id"])
            elif cat == "effect":
                self.assertIn(v["burst"], wc.EFFECT_BURSTS, it["id"])
                self.assertIsInstance(v["ring"], bool)
                self.assertTrue(6 <= v["count"] <= 24, it["id"])
                self.assertEqual(len(v["colors"]), 3)
                for col in v["colors"]:
                    self.assertRegex(col, hex_re)
                self.assertTrue(700 <= v["duration"] <= 1600, it["id"])
                self.assertTrue(-1.0 <= v["gravity"] <= 1.0, it["id"])
            elif cat == "action":
                self.assertGreater(len(v["steps"]), 0, it["id"])
                total_ms = 0
                for step in v["steps"]:
                    self.assertIn(step["prim"], wc.ACTION_PRIMS, it["id"])
                    self.assertTrue(0.5 <= step["amount"] <= 1.5, it["id"])
                    self.assertGreater(step["duration"], 0, it["id"])
                    self.assertGreaterEqual(step["count"], 1, it["id"])
                    total_ms += int(step["duration"])
                self.assertLessEqual(total_ms, 4000, it["id"])
                self.assertIn(v["expression"], wc.AQUA_EXPRESSIONS, it["id"])
                self.assertTrue(v["effect"] == "" or v["effect"] in wc.EFFECT_BURSTS, it["id"])
            elif cat == "behavior":
                lo, hi = v["interval"]
                self.assertTrue(20 <= lo <= hi <= 600, it["id"])
                self.assertTrue(-0.3 <= v["energy"] <= 0.3, it["id"])
                self.assertTrue(str(v["mood"]).strip())
                self.assertGreater(len(v["habits"]), 0, it["id"])
                for h in v["habits"]:
                    self.assertIn(h["kind"], wc.BEHAVIOR_KINDS, it["id"])
                    self.assertTrue(1 <= h["weight"] <= 5, it["id"])
                    if h["kind"] == "action":
                        self.assertIn(h["ref"], action_ids, it["id"])
                    elif h["kind"] == "expression":
                        self.assertIn(h["ref"], wc.AQUA_EXPRESSIONS, it["id"])
                    elif h["kind"] == "prop":
                        self.assertIn(f'"{h["ref"]}"', prop_text, it["id"])

    def test_legacy_map_covers_store_and_companion_cast_tricks(self) -> None:
        cast_src = CAST_PATH.read_text(encoding="utf-8")
        tricks = set(re.findall(r'signatureTrick:\s*"([^"]+)"', cast_src))
        self.assertEqual(len(tricks), 6)
        legacy = self.catalog["legacyMap"]
        by_id = {it["id"]: it for it in self.items}

        for acc_id in wc.LEGACY_ACCESSORY_IDS:
            self.assertIn(acc_id, legacy)
            self.assertEqual(by_id[legacy[acc_id]]["category"], "accessory")
        for aura_id in wc.LEGACY_AURA_IDS:
            self.assertIn(aura_id, legacy)
            self.assertEqual(by_id[legacy[aura_id]]["category"], "aura")
        for trick_id in tricks:
            self.assertIn(trick_id, legacy)
            self.assertEqual(by_id[legacy[trick_id]]["category"], "action")

    def test_season_windows(self) -> None:
        checks = {
            _dt.date(2026, 1, 3): {"all", "winter", "christmas"},
            _dt.date(2026, 1, 25): {"all", "winter", "lunar_new_year"},
            _dt.date(2026, 2, 14): {"all", "winter", "lunar_new_year", "valentine"},
            _dt.date(2026, 3, 15): {"all", "spring"},
            _dt.date(2026, 7, 4): {"all", "summer"},
            _dt.date(2026, 9, 20): {"all", "autumn", "mid_autumn"},
            _dt.date(2026, 10, 25): {"all", "autumn", "halloween"},
            _dt.date(2026, 11, 28): {"all", "autumn"},
            _dt.date(2026, 12, 24): {"all", "winter", "christmas"},
        }
        for d, expected in checks.items():
            self.assertEqual(set(wc.active_seasons(d)), expected, f"Mismatch on {d}")
            self.assertTrue(wc.season_active("all", d))

    def test_js_module_matches_python_and_runs_in_node_vm(self) -> None:
        self.assertEqual(
            JS_PATH.read_text(encoding="utf-8"),
            wc.render_js(self.catalog),
            "WardrobeCatalog.js is out of sync with wardrobe_catalog.py --write-js",
        )
        script = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const ctx = vm.createContext({ Date });
const src = fs.readFileSync(process.argv[1], "utf8").replace(/^\.pragma library\s*/, "");
vm.runInContext(src, ctx);
const py = JSON.parse(fs.readFileSync(0, "utf8"));

assert.deepEqual(JSON.parse(JSON.stringify(ctx.tiers)), py.tiers);
assert.deepEqual(JSON.parse(JSON.stringify(ctx.categories)), py.categories);
assert.deepEqual(JSON.parse(JSON.stringify(ctx.seasons)), py.seasons);
assert.deepEqual(JSON.parse(JSON.stringify(ctx.items)), py.items);
assert.deepEqual(JSON.parse(JSON.stringify(ctx.legacyMap)), py.legacyMap);

for (const c of py.categories) {
    assert.equal(ctx.forCategory(c.id).length, py.items.filter(x => x.category === c.id).length);
}
for (const lid of Object.keys(py.legacyMap)) {
    const it = ctx.byId(lid);
    assert.ok(it, "Missing legacy byId: " + lid);
    assert.equal(it.id, py.legacyMap[lid]);
}
assert.equal(ctx.tierInfo("mythic").minLevel, 20);
assert.equal(ctx.tierInfo("mythic").color, "#f472b6");
assert.equal(ctx.seasonActive("lunar_new_year", new Date("2026-01-25")), true);
assert.equal(ctx.seasonActive("lunar_new_year", new Date("2026-07-15")), false);
assert.equal(ctx.seasonActive("christmas", new Date("2026-01-03")), true);
assert.equal(ctx.seasonActive("christmas", new Date("2026-12-24")), true);
assert.ok(ctx.activeSeasons(new Date("2026-02-14")).includes("valentine"));
console.log("JS_PY_SYNC_PASS");
"""
        proc = subprocess.run(
            ["node", "-e", script, str(JS_PATH)],
            input=json.dumps(self.catalog),
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertIn("JS_PY_SYNC_PASS", proc.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
