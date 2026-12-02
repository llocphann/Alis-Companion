#!/usr/bin/env python3
"""100% silent zero-focus regression suite for Wave N in Alis-Companion:
1. Ambient Cloud non-overlapping hover footer & removed top accent line.
2. Wardrobe 6-tier progression catalog/JS parity & Common clean skin variants.
3. Legendary & Mythic ambient commentary persona prompts & bilingual fallbacks.
4. Real offscreen Quickshell QML verification of WaterDropletBody (Common vs Legendary vs Mythic Arcana sigil),
   AquaWardrobePane tier perk banner, and AquaTalkCloud non-overlapping footer geometry.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
AQUA_DIR = ROOT / "scripts" / "aqua"
if str(AQUA_DIR) not in sys.path:
    sys.path.insert(0, str(AQUA_DIR))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, AQUA_DIR / f"{name}.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _find_alis_root() -> Path | None:
    if (ROOT / "services" / "AlisCompanion.qml").is_file():
        return ROOT
    for candidate in (
        Path(os.environ.get("ALIS_ROOT", "")) if os.environ.get("ALIS_ROOT") else None,
        ROOT.parent / "Alis",
    ):
        if candidate and (candidate / "services" / "AlisCompanion.qml").is_file():
            return candidate.resolve()
    return None


def test_wardrobe_tier_catalog_and_js() -> None:
    wc = _load("wardrobe_catalog")
    tiers = wc.TIERS
    expected_ids = ["common", "uncommon", "rare", "epic", "legendary", "mythic"]
    assert [t["id"] for t in tiers] == expected_ids, f"Unexpected tier order: {[t['id'] for t in tiers]}"
    for idx, t in enumerate(tiers, start=1):
        assert t["rank"] == idx, f"Tier {t['id']} rank mismatch: {t}"
        assert t.get("perkIcon"), f"Tier {t['id']} missing perkIcon"
        assert t.get("tagline"), f"Tier {t['id']} missing tagline"
        assert t.get("perks") and len(t["perks"]) >= 2, f"Tier {t['id']} missing perks"

    catalog = wc.build_catalog()
    items = catalog["items"]
    common_items = [it for it in items if it["tier"] == "common"]
    assert len(common_items) >= 40, f"Expected >= 40 common items, got {len(common_items)}"
    for it in common_items:
        assert not it.get("sparkle", False), f"Common item must not have sparkle: {it['id']}"

    js_path = ROOT / "modules" / "abyss" / "companion" / "WardrobeCatalog.js"
    js_src = js_path.read_text(encoding="utf-8")
    for token in ("function tierRank(", "function itemTierRank(", "function tierPerks(", '"perkIcon"', '"tagline"'):
        assert token in js_src, f"WardrobeCatalog.js missing {token}"


def test_ambient_cloud_and_top_line_contracts() -> None:
    cloud_src = (ROOT / "modules" / "abyss" / "companion" / "AquaTalkCloud.qml").read_text(encoding="utf-8")
    assert "height: 1.5" not in cloud_src, "Top-edge 1.5px accent line must be removed from AquaTalkCloud.qml"
    assert "mascotHoverActionsProgress" in cloud_src, "Animated non-overlapping mascot hover footer missing"
    assert "mascotHoverActionsHeight" in cloud_src, "mascotHoverActionsHeight layout reservation missing"


def test_ambient_commentary_legendary_mythic() -> None:
    ac = _load("ambient_commentary")
    ac_src = (AQUA_DIR / "ambient_commentary.py").read_text(encoding="utf-8")
    assert "Mythic Arcana" in ac_src and "Legendary" in ac_src, "LLM persona hint for Legendary/Mythic missing"

    # Bilingual fallback remarks include Legendary/Mythic lines in the candidate pool
    for lang in ("en", "vi"):
        mythic_hits = [
            ac._build_contextual_fallback_remark(
                {},
                language=lang,
                character="aqua",
                wardrobe_tier="mythic",
                wardrobe_item="Astral Nova Crown",
            )[0]
            for _ in range(30)
        ]
        assert any("Astral Nova Crown" in t for t in mythic_hits), f"Mythic fallback pool missing item name ({lang}): {mythic_hits[:3]}"

        leg_hits = [
            ac._build_contextual_fallback_remark(
                {},
                language=lang,
                character="octo",
                wardrobe_tier="legendary",
                wardrobe_item="Sovereign Cape",
            )[0]
            for _ in range(30)
        ]
        assert any("Sovereign Cape" in t for t in leg_hits), f"Legendary fallback pool missing item name ({lang}): {leg_hits[:3]}"


def test_qml_runtime_offscreen() -> None:
    if not shutil.which("qs"):
        print("SKIP: qs unavailable for Companion Wave N offscreen runtime")
        return
    alis_root = _find_alis_root()
    if alis_root is None:
        print("SKIP: Alis host root unavailable for Companion Wave N offscreen runtime")
        return

    qml_code = r'''
import QtQuick
import QtTest
import Quickshell
import qs
import qs.services
import qs.modules.common
import qs.modules.abyss.companion
import "modules/abyss/companion/WardrobeCatalog.js" as WC

Window {
    id: win
    visible: true
    width: 960
    height: 760
    color: "#111318"
    Component.onCompleted: Quickshell.watchFiles = false

    WaterDropletBody {
        id: droplet
        x: 40
        y: 40
        width: 112
        height: 112
        effectsEnabled: true
        motionEnabled: true
        equippedAccessory: ""
    }

    Item {
        id: fakeActor
        x: 340
        y: 200
        width: 96
        height: 96
        property bool inputReady: true
    }

    AquaTalkCloud {
        id: cloud
        actor: fakeActor
        outputWidth: 960
        outputHeight: 760
        allowed: true
    }

    AquaWardrobePane {
        id: pane
        x: 40
        y: 220
        width: 480
        height: 460
    }

    TestCase {
        id: tc
        when: false
        optional: true
        property int checks: 0
        function check(cond, msg) {
            checks++
            if (!cond) throw new Error(msg)
        }
        function findByName(item, name) {
            if (!item) return null
            if (item.objectName === name) return item
            const kids = item.children || []
            for (let i = 0; i < kids.length; ++i) {
                const hit = findByName(kids[i], name)
                if (hit) return hit
            }
            if (item.contentItem) {
                const hit = findByName(item.contentItem, name)
                if (hit) return hit
            }
            return null
        }
        function run() {
            try {
                tryCompare(Config, "ready", true, 5000)
                // 1. Wardrobe tier rank progression on WaterDropletBody
                const commonHat = WC.items.find(i => i.tier === "common" && i.category === "accessory")
                const rareHat = WC.items.find(i => i.tier === "rare" && i.category === "accessory")
                const legHat = WC.items.find(i => i.tier === "legendary" && i.category === "accessory")
                const mythicHat = WC.items.find(i => i.tier === "mythic" && i.category === "accessory")
                check(!!commonHat && !!rareHat && !!legHat && !!mythicHat, "Missing sample tier items in WardrobeCatalog")

                droplet.accentColor = "#2563eb"
                droplet.equippedAccessory = commonHat.id
                tryVerify(() => droplet.highestWardrobeTierRank === 1, 1000)
                const sigilLoader = findByName(droplet, "aquaMythicArcanaSigilLoader")
                check(sigilLoader !== null && !sigilLoader.active, "Common tier must NOT activate Mythic Arcana sigil")
                check(droplet._infusedAccentBase.toString() === droplet.accentColor.toString(),
                    "Common tier must NOT activate Legendary chromatic infusion")

                droplet.equippedAccessory = rareHat.id
                tryVerify(() => droplet.highestWardrobeTierRank === 3, 1000)
                check(!sigilLoader.active && droplet._infusedAccentBase.toString() === droplet.accentColor.toString(),
                    "Rare tier must not activate Legendary/Mythic perks")

                droplet.equippedAccessory = legHat.id
                tryVerify(() => droplet.highestWardrobeTierRank === 5, 1000)
                check(droplet._infusedAccentBase.toString() !== droplet.accentColor.toString(),
                    "Legendary tier must activate chromatic body infusion")
                check(!sigilLoader.active, "Legendary tier must not activate Mythic Arcana sigil")

                droplet.equippedAccessory = mythicHat.id
                tryVerify(() => droplet.highestWardrobeTierRank === 6, 1000)
                check(sigilLoader.active === true, "Mythic tier must activate Mythic Arcana sigil")
                check(droplet._infusedAccentBase.toString() !== droplet.accentColor.toString(),
                    "Mythic tier must activate chromatic body infusion")
                droplet.effectsEnabled = false
                tryVerify(() => sigilLoader.active === false, 1000)
                droplet.effectsEnabled = true
                tryVerify(() => sigilLoader.active === true, 1000)

                // Mythic behavior (no visual.colors) MUST still activate infusion + sigil (both solo and with accessory)
                const mythicBehavior = WC.items.find(i => i.tier === "mythic" && i.category === "behavior")
                check(!!mythicBehavior, "Missing mythic behavior item in WardrobeCatalog")
                droplet.equippedAccessory = ""
                droplet.equippedBehavior = mythicBehavior.id
                tryVerify(() => droplet.highestWardrobeTierRank === 6, 1000)
                check(droplet._wardrobeTierMeta.colors !== null && droplet._wardrobeTierMeta.colors.length >= 2,
                    "Mythic behavior without visual.colors must synthesize tier palette")
                check(droplet._infusedAccentBase.toString() !== droplet.accentColor.toString(),
                    "Mythic behavior must still activate chromatic body infusion")
                check(sigilLoader.active === true, "Mythic behavior must activate Mythic Arcana sigil")

                // Multi-species parity (Octo & Dolphin share liquidAccent + Mythic Arcana sigil)
                for (const species of ["octo", "dolphin", "whale"]) {
                    droplet.character = species
                    wait(20)
                    check(droplet._infusedAccentBase.toString() !== droplet.accentColor.toString() && sigilLoader.active === true,
                        "Species " + species + " lost Mythic infusion or Arcana sigil")
                }
                droplet.character = "aqua"
                droplet.equippedBehavior = ""

                // 2. Ambient Cloud hover actions stay strictly below speechText with zero overlap
                AquaMind.showMascotRemark("A lively mascot remark that must never be overlapped by Reply or Dismiss!", "happy", 12000)
                wait(80)
                const speech = findByName(cloud, "aquaSpeechText")
                const actions = findByName(cloud, "aquaMascotHoverActions")
                check(speech !== null && actions !== null, "Ambient cloud speechText or mascotHoverActions missing")
                check(cloud.visible === true && speech.visible === true, "Ambient cloud must show mascot remark")
                mouseMove(cloud, cloud.width * 0.5, cloud.height * 0.5)
                tryVerify(() => actions.height >= 24, 1000)
                const sTopLeft = speech.mapToItem(cloud, 0, 0)
                const aTopLeft = actions.mapToItem(cloud, 0, 0)
                check(aTopLeft.y >= sTopLeft.y + speech.implicitHeight - 1,
                    "Mascot hover actions overlap speechText: actions.y=" + aTopLeft.y
                    + " speechBottom=" + (sTopLeft.y + speech.implicitHeight))
                AquaMind.dismissMascotRemark()

                // 3. Wardrobe pane displays tier perk banner when filtering by tier
                pane.selectedTier = "mythic"
                wait(60)
                const banner = findByName(pane, "aquaWardrobeTierPerkBanner")
                check(banner !== null && banner.visible === true, "Wardrobe tier perk banner must show when filtering mythic tier")
                pane.selectedTier = "all"
                wait(60)
                check(banner.visible === false, "Wardrobe tier perk banner must hide when tier filter is all")

                console.info("WAVE_N_COMPANION_QML_PASS", checks)
            } catch (e) {
                console.error("WAVE_N_COMPANION_QML_FAIL", e.message, e.stack ?? "")
            }
            Qt.quit()
        }
    }

    Timer { interval: 120; running: true; onTriggered: tc.run() }
}
'''
    with tempfile.TemporaryDirectory(prefix="wave-n-comp-qml-") as td:
        folder = Path(td)
        for name in ("modules", "services", "GlobalStates.qml", "qmldir", "defaults", "translations", "assets"):
            src = alis_root / name
            if src.exists():
                if name in ("modules", "services"):
                    shutil.copytree(src, folder / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
                else:
                    (folder / name).symlink_to(src)
        # Overlay Alis-Companion modules & services
        comp_mod_dst = folder / "modules" / "abyss" / "companion"
        if comp_mod_dst.exists() or comp_mod_dst.is_symlink():
            if comp_mod_dst.is_symlink():
                comp_mod_dst.unlink()
            else:
                shutil.rmtree(comp_mod_dst)
        comp_svc_dir = (ROOT / "optional" / "alis-companion" / "services")
        if not comp_svc_dir.is_dir():
            comp_svc_dir = ROOT / "services"
        comp_mod_src = (ROOT / "optional" / "alis-companion" / "modules" / "abyss" / "companion")
        if not comp_mod_src.is_dir():
            comp_mod_src = ROOT / "modules" / "abyss" / "companion"
        shutil.copytree(comp_mod_src, comp_mod_dst)
        for svc in comp_svc_dir.iterdir():
            if svc.is_file() and svc.name != "qmldir":
                shutil.copy2(svc, folder / "services" / svc.name)
        host_qmldir = (folder / "services" / "qmldir").read_text(encoding="utf-8")
        comp_qmldir = (comp_svc_dir / "qmldir").read_text(encoding="utf-8")
        merged_lines = [ln for ln in host_qmldir.splitlines() if ln.strip()]
        existing = set(merged_lines)
        for ln in comp_qmldir.splitlines():
            if ln.strip() and not ln.strip().startswith("module ") and ln.strip() not in existing:
                merged_lines.append(ln.strip())
                existing.add(ln.strip())
        (folder / "services" / "qmldir").write_text("\n".join(merged_lines) + "\n", encoding="utf-8")
        (folder / "shell.qml").write_text(qml_code, encoding="utf-8")

        scripts_dir = str(alis_root / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from native_test_session import private_wayland, run_qs

        with private_wayland(folder / "wl", isolate_xdg=True) as wl_env:
            if wl_env is None:
                print("SKIP: private_wayland unavailable for Companion Wave N QML runtime")
                return
            proc = run_qs(folder, wl_env, timeout=25)
        combined = proc.stdout + "\n" + (proc.stderr or "")
        bad = ("WAVE_N_COMPANION_QML_FAIL", "ReferenceError:", "TypeError:", "Binding loop", "Unable to assign")
        if proc.returncode != 0 or "WAVE_N_COMPANION_QML_PASS" not in combined or any(b in combined for b in bad):
            print(combined)
            raise SystemExit(1)


def main() -> int:
    test_wardrobe_tier_catalog_and_js()
    test_ambient_cloud_and_top_line_contracts()
    test_ambient_commentary_legendary_mythic()
    test_qml_runtime_offscreen()
    print("WAVE_N_COMPANION_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
