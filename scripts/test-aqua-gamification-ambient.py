#!/usr/bin/env python3
"""Unit and contract tests for Mochi-inspired gamification and natural ambient conversations."""

from __future__ import annotations

import datetime
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

AQUA_DIR = Path(__file__).resolve().parent / "aqua"
if str(AQUA_DIR) not in sys.path:
    sys.path.insert(0, str(AQUA_DIR))

import ambient_commentary
import gamification_store
import wardrobe_catalog


class GamificationStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._old_xdg = os.environ.get("XDG_STATE_HOME")
        os.environ["XDG_STATE_HOME"] = self._tmp.name

    def tearDown(self) -> None:
        if self._old_xdg is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = self._old_xdg
        self._tmp.cleanup()

    @staticmethod
    def _ms(y: int, m: int, d: int, h: int = 12) -> int:
        return int(datetime.datetime(y, m, d, h).timestamp() * 1000)

    def test_idempotent_tracker_sync_and_level_up(self) -> None:
        t_snap = {
            "sr": {"todayReviewed": 10, "streakDays": 3, "matureCount": 5, "totalCount": 50},
            "exercise": {"todayCompleted": 2, "streakDays": 2, "weeklyVolumeKg": 1200, "personalBests": {"Bench": 80}},
            "weekly": {"focusSessionsToday": 1, "focusSecondsToday": 1500},
            "yearly": {"milestonesTotal": 3, "milestonesDone": 1, "checklistDoneTotal": 2},
        }
        res1 = gamification_store.sync_trackers(t_snap, character="dolphin", now_ms=1795870000000)
        self.assertTrue(res1["ok"])
        st1 = res1["state"]
        # 10*4(40) + 20(sr streak) + 2*25(50) + 20(focus) + 2*15(30) = 160 XP -> Level 2.
        # PR map and milestones are seeded (no burst) on first sight.
        self.assertEqual(st1["totalXp"], 160)
        self.assertEqual(st1["level"], 2)
        self.assertGreater(st1["pearls"], 30)
        self.assertEqual(st1["streakDays"], 1)
        self.assertEqual(res1["event"]["leveledUp"], True)

        # Calling again with identical snapshot must NOT double-credit XP or Pearls.
        res2 = gamification_store.sync_trackers(t_snap, character="dolphin", now_ms=1795870005000)
        self.assertEqual(res2["state"]["totalXp"], st1["totalXp"])
        self.assertEqual(res2["state"]["pearls"], st1["pearls"])
        self.assertIsNone(res2["event"])
        # Bookkeeping hashes are not shipped to QML.
        self.assertNotIn("rewardedKeys", res2["state"]["trackers"]["todo"])
        self.assertNotIn("prBest", res2["state"]["trackers"]["exercise"])

    def test_cumulative_counters_not_recredited_next_day(self) -> None:
        snap = {"yearly": {"milestonesTotal": 1, "milestonesDone": 0, "checklistDoneTotal": 4}}
        a = gamification_store.sync_trackers(snap, now_ms=self._ms(2026, 11, 1))["state"]["totalXp"]
        b = gamification_store.sync_trackers(snap, now_ms=self._ms(2026, 11, 2))["state"]["totalXp"]
        self.assertEqual(a, 4 * 15)
        self.assertEqual(b, a)
        # Legacy weekly.completedCount (cumulative checklist) is no longer a reward source.
        c = gamification_store.sync_trackers({"weekly": {"completedCount": 9}}, now_ms=self._ms(2026, 11, 3))["state"]["totalXp"]
        self.assertEqual(c, a)

    def test_stale_daily_source_after_midnight_not_recredited(self) -> None:
        snap = {"sr": {"todayReviewed": 20}, "weekly": {"focusSessionsToday": 3, "focusSecondsToday": 4500}}
        a = gamification_store.sync_trackers(snap, now_ms=self._ms(2026, 11, 3, 23))["state"]["totalXp"]
        self.assertEqual(a, 20 * 4 + 3 * 20)
        # Same (stale) totals right after midnight: ignored.
        b = gamification_store.sync_trackers(snap, now_ms=self._ms(2026, 11, 4, 0))["state"]
        self.assertEqual(b["totalXp"], a)
        self.assertEqual(b["trackers"]["weekly"]["focusSessionsToday"], 0)
        # Source resets and counts a genuine new session: credited again.
        snap2 = {"sr": {"todayReviewed": 0}, "weekly": {"focusSessionsToday": 1, "focusSecondsToday": 1500}}
        c = gamification_store.sync_trackers(snap2, now_ms=self._ms(2026, 11, 4, 1))["state"]["totalXp"]
        self.assertEqual(c, a + 20)
        # After the guard cleared, an honest count equal to yesterday's is credited.
        snap3 = {"sr": {"todayReviewed": 20}, "weekly": {"focusSessionsToday": 1, "focusSecondsToday": 1500}}
        d = gamification_store.sync_trackers(snap3, now_ms=self._ms(2026, 11, 4, 2))["state"]["totalXp"]
        self.assertEqual(d, c + 80)

    def test_client_day_is_authoritative_within_one_day(self) -> None:
        now = self._ms(2026, 11, 4, 0)
        self.assertEqual(gamification_store._resolve_day(now, "2026-11-03"), "2026-11-03")
        self.assertEqual(gamification_store._resolve_day(now, "2026-10-01"), "2026-11-04")
        self.assertEqual(gamification_store._resolve_day(now, "garbage"), "2026-11-04")
        res = gamification_store.handle_action({"op": "sync_trackers", "nowMs": now, "today": "2026-11-03",
                                                "trackers": {"sr": {"todayReviewed": 1}}})
        self.assertEqual(res["state"]["trackers"]["sr"]["date"], "2026-11-03")

    def test_todo_identity_rewards_seed_cap_and_no_farming(self) -> None:
        base = {"todo": {"doneKeys": ["old task"], "openCount": 2, "source": "internal"}}
        r0 = gamification_store.sync_trackers(base, now_ms=self._ms(2026, 11, 5))
        self.assertEqual(r0["state"]["totalXp"], 0, "pre-existing completions are seeded, not paid")
        r1 = gamification_store.sync_trackers({"todo": {"doneKeys": ["old task", "Write report"], "openCount": 1}},
                                              now_ms=self._ms(2026, 11, 5))
        self.assertEqual(r1["state"]["totalXp"], 10)
        self.assertEqual(r1["state"]["trackers"]["todo"]["completedToday"], 1)
        self.assertEqual(r1["state"]["trackers"]["weekly"]["completedCount"], 1)
        # Uncheck + recheck (or whitespace/case variants) never pays twice, even on a later day.
        gamification_store.sync_trackers({"todo": {"doneKeys": ["old task"]}}, now_ms=self._ms(2026, 11, 6))
        r2 = gamification_store.sync_trackers({"todo": {"doneKeys": ["old task", "  write   REPORT "]}},
                                              now_ms=self._ms(2026, 11, 6))
        self.assertEqual(r2["state"]["totalXp"], 10)
        # Daily cap.
        many = {"todo": {"doneKeys": [f"task {i}" for i in range(40)]}}
        r3 = gamification_store.sync_trackers(many, now_ms=self._ms(2026, 11, 6))
        self.assertEqual(r3["state"]["trackers"]["todo"]["rewardedToday"], gamification_store.TODO_DAILY_CAP)
        self.assertEqual(r3["state"]["trackers"]["todo"]["completedToday"], 40)

    def test_real_personal_records_and_milestones(self) -> None:
        day = self._ms(2026, 11, 7)
        gamification_store.sync_trackers({"exercise": {"personalBests": {"Bench": 80, "Squat": 100}},
                                          "yearly": {"milestonesTotal": 2, "milestonesDone": 1}}, now_ms=day)
        self.assertEqual(gamification_store.get_status(now_ms=day)["state"]["totalXp"], 0)
        # Re-sending the same bests is not a PR; +0.2 kg noise is not a PR either.
        r = gamification_store.sync_trackers({"exercise": {"personalBests": {"Bench": 80.2, "Squat": 100}}}, now_ms=day)
        self.assertEqual(r["state"]["totalXp"], 0)
        r = gamification_store.sync_trackers({"exercise": {"personalBests": {"Bench": 85, "Squat": 100, "Row": 60}},
                                              "yearly": {"milestonesTotal": 2, "milestonesDone": 2}}, now_ms=day)
        self.assertEqual(r["state"]["totalXp"], 2 * 30 + 40)
        self.assertEqual(r["state"]["trackers"]["exercise"]["rewardedPrCount"], 2)
        self.assertIn("Milestone reached!", r["event"]["label"])

    def test_streak_decays_and_malformed_fields_do_not_wipe_progress(self) -> None:
        gamification_store.award_action("chat", now_ms=self._ms(2026, 11, 5))
        gamification_store.award_action("chat", now_ms=self._ms(2026, 11, 6))
        self.assertEqual(gamification_store.get_status(now_ms=self._ms(2026, 11, 7))["state"]["streakDays"], 2)
        self.assertEqual(gamification_store.get_status(now_ms=self._ms(2026, 11, 16))["state"]["streakDays"], 0)
        r = gamification_store.award_action("chat", now_ms=self._ms(2026, 11, 16))
        self.assertEqual(r["state"]["streakDays"], 1)

        path = gamification_store._state_path()
        data = json.loads(path.read_text())
        xp = data["totalXp"]
        data["pearls"] = "lots"
        data["trackers"]["sr"]["todayReviewed"] = {"bad": 1}
        path.write_text(json.dumps(data))
        st = gamification_store.get_status(now_ms=self._ms(2026, 11, 16))["state"]
        self.assertEqual(st["totalXp"], xp)
        self.assertEqual(st["pearls"], 30)

    def test_corrupt_file_is_backed_up(self) -> None:
        path = gamification_store._state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json")
        res = gamification_store.award_action("pet")
        self.assertTrue(res["ok"])
        backups = list(path.parent.glob("gamification.json.corrupt-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), "{not json")

    def test_unknown_award_kind_rejected(self) -> None:
        res = gamification_store.award_action("hack")
        self.assertFalse(res["ok"])
        self.assertEqual(gamification_store.get_status()["state"]["totalXp"], 0)

    def test_unlock_equip_and_pet_trick_mastery(self) -> None:
        r_pet = gamification_store.award_action("pet", character="shark")
        self.assertEqual(r_pet["state"]["characterMastery"]["shark"]["pets"], 1)
        r_trick = gamification_store.award_action("trick", character="shark")
        self.assertEqual(r_trick["state"]["characterMastery"]["shark"]["tricks"], 1)

        bad_eq = gamification_store.equip_item("accessory", "captain_hat")
        self.assertFalse(bad_eq["ok"])

        # Sunglasses require Level 3 and 25 Pearls under the 600-item catalog rules.
        day_now = self._ms(2026, 11, 28)
        lvl_block = gamification_store.unlock_item("accessory", "sunglasses", now_ms=day_now)
        self.assertFalse(lvl_block["ok"])
        self.assertEqual(lvl_block["error"]["code"], "level")

        # Level 1 user with 32 starter pearls CAN unlock a Common year-round clothes item.
        cat = wardrobe_catalog.build_catalog()["items"]
        common_clothes = next(
            it for it in cat
            if it["category"] == "clothes" and it["tier"] == "common" and it["season"] == "all"
        )
        u_clo = gamification_store.unlock_item("clothes", common_clothes["id"], now_ms=day_now)
        self.assertTrue(u_clo["ok"])
        self.assertIn(common_clothes["id"], u_clo["state"]["ownedIds"])
        self.assertEqual(u_clo["state"]["equippedClothes"], common_clothes["id"])

        # Earn XP via tracker sync to pass Level 3 (205 XP) and gain Pearls.
        gamification_store.sync_trackers(
            {
                "sr": {"todayReviewed": 30, "streakDays": 2},
                "exercise": {"todayCompleted": 3},
                "weekly": {"focusSessionsToday": 2, "focusSecondsToday": 3000},
            },
            now_ms=day_now,
        )
        st_l3 = gamification_store.get_status(now_ms=day_now)["state"]
        self.assertGreaterEqual(st_l3["level"], 3)

        u_res = gamification_store.unlock_item("accessory", "sunglasses", now_ms=day_now)
        self.assertTrue(u_res["ok"])
        self.assertIn("sunglasses", u_res["state"]["ownedIds"])
        self.assertIn("sunglasses", u_res["state"]["unlockedAccessories"])
        self.assertEqual(u_res["state"]["equippedAccessory"], "sunglasses")

    def test_five_slots_unequip_perform_and_season_rules(self) -> None:
        cat = wardrobe_catalog.build_catalog()["items"]
        common_clothes = next(it for it in cat if it["category"] == "clothes" and it["tier"] == "common" and it["season"] == "all")
        common_effect = next(it for it in cat if it["category"] == "effect" and it["tier"] == "common" and it["season"] == "all")
        common_behavior = next(it for it in cat if it["category"] == "behavior" and it["tier"] == "common" and it["season"] == "all")
        common_action = next(
            it for it in cat
            if it["category"] == "action" and it["tier"] == "common" and it["season"] == "all"
            and it["id"] not in gamification_store._STARTER_OWNED
        )
        tet_item = next(it for it in cat if it["category"] == "clothes" and it["tier"] == "common" and it["season"] == "lunar_new_year")

        # Give enough XP + pearls via multi-day tracker sync so level/pearls aren't the blocker.
        for d in range(1, 5):
            gamification_store.sync_trackers(
                {"sr": {"todayReviewed": 25}, "exercise": {"todayCompleted": 2}, "weekly": {"focusSessionsToday": 2, "focusSecondsToday": 3000}},
                now_ms=self._ms(2026, 7, d),
            )

        summer_ms = self._ms(2026, 7, 10)
        # Out-of-season Tết item cannot be unlocked in July.
        s_block = gamification_store.unlock_item("clothes", tet_item["id"], now_ms=summer_ms)
        self.assertFalse(s_block["ok"])
        self.assertEqual(s_block["error"]["code"], "season")

        # During Tết (Jan 25), unlock succeeds; afterwards in July, owned Tết item stays equippable!
        tet_ms = self._ms(2026, 1, 25)
        tet_ok = gamification_store.unlock_item("clothes", tet_item["id"], now_ms=tet_ms)
        self.assertTrue(tet_ok["ok"])
        self.assertEqual(tet_ok["state"]["equippedClothes"], tet_item["id"])

        # Unlock & equip all 5 slots, then unequip each slot cleanly.
        for slot, iid in (
            ("accessory", "star_clip"),
            ("clothes", common_clothes["id"]),
            ("aura", "starlight"),
            ("effect", common_effect["id"]),
            ("behavior", common_behavior["id"]),
        ):
            if iid not in gamification_store.get_status(now_ms=summer_ms)["state"]["ownedIds"]:
                self.assertTrue(gamification_store.unlock_item(slot, iid, now_ms=summer_ms)["ok"])
            eq_res = gamification_store.equip_item(slot, iid, now_ms=summer_ms)
            self.assertTrue(eq_res["ok"])

        # Re-equipping owned Tết clothes in summer works!
        self.assertTrue(gamification_store.equip_item("clothes", tet_item["id"], now_ms=summer_ms)["ok"])
        self.assertEqual(gamification_store.get_status(now_ms=summer_ms)["state"]["equippedClothes"], tet_item["id"])

        for slot, field in (
            ("accessory", "equippedAccessory"),
            ("clothes", "equippedClothes"),
            ("aura", "equippedAura"),
            ("effect", "equippedEffect"),
            ("behavior", "equippedBehavior"),
        ):
            un_res = gamification_store.unequip_item(slot, now_ms=summer_ms)
            self.assertTrue(un_res["ok"])
            self.assertEqual(un_res["state"][field], "none")

        # Perform validates ownership and enforces daily cap.
        unowned_perf = gamification_store.perform_action(common_action["id"], character="dolphin", now_ms=summer_ms)
        self.assertFalse(unowned_perf["ok"])
        self.assertEqual(unowned_perf["error"]["code"], "not_owned")

        self.assertTrue(gamification_store.unlock_item("action", common_action["id"], now_ms=summer_ms)["ok"])
        before_xp = gamification_store.get_status(now_ms=summer_ms)["state"]["totalXp"]
        p1 = gamification_store.perform_action(common_action["id"], character="dolphin", now_ms=summer_ms)
        self.assertTrue(p1["ok"])
        self.assertEqual(p1["state"]["characterMastery"]["dolphin"]["actions"], 1)
        self.assertEqual(p1["state"]["totalXp"], before_xp + gamification_store.PERFORM_REWARD[0])

        for _ in range(gamification_store.PERFORM_DAILY_CAP + 2):
            p_cap = gamification_store.perform_action(common_action["id"], character="dolphin", now_ms=summer_ms)
            self.assertTrue(p_cap["ok"])
        self.assertEqual(p_cap["state"]["dailyCounts"]["perform"], gamification_store.PERFORM_DAILY_CAP)
        xp_at_cap = p_cap["state"]["totalXp"]
        p_after = gamification_store.perform_action(common_action["id"], character="dolphin", now_ms=summer_ms)
        self.assertTrue(p_after["ok"])
        self.assertEqual(p_after["state"]["totalXp"], xp_at_cap)

    def test_v2_legacy_migration_and_multimonth_mythic_curve(self) -> None:
        v2_state = {
            "version": 2,
            "totalXp": 49,
            "level": 1,
            "pearls": 8,
            "bondScore": 26,
            "totalActions": 13,
            "streakDays": 1,
            "lastActiveDate": "2026-11-28",
            "unlockedAccessories": ["none", "star_clip", "headband"],
            "unlockedAuras": ["none", "bubbles", "starlight", "biolum"],
            "equippedAccessory": "star_clip",
            "equippedAura": "biolum",
        }
        path = gamification_store._state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(v2_state), encoding="utf-8")

        migrated = gamification_store.get_status(now_ms=self._ms(2026, 11, 28))["state"]
        self.assertEqual(migrated["version"], 3)
        self.assertEqual(migrated["totalXp"], 49)
        self.assertEqual(migrated["pearls"], 8)
        self.assertEqual(migrated["equippedAccessory"], "star_clip")
        self.assertEqual(migrated["equippedAura"], "biolum")
        self.assertEqual(migrated["equippedClothes"], "none")
        self.assertEqual(migrated["equippedEffect"], "none")
        self.assertEqual(migrated["equippedBehavior"], "none")
        self.assertIn("biolum", migrated["ownedIds"])
        self.assertIn("prismatic_splash", migrated["ownedIds"])

        # Read-only check against live ~/.local/state/alis-companion/gamification.json if present.
        live_path = Path.home() / ".local/state/alis-companion/gamification.json"
        if live_path.is_file():
            live_raw = json.loads(live_path.read_text(encoding="utf-8"))
            live_mig = gamification_store._normalize_state(live_raw, today=live_raw.get("lastActiveDate") or "2026-11-28")
            self.assertEqual(live_mig["totalXp"], live_raw["totalXp"])
            self.assertEqual(live_mig["pearls"], live_raw["pearls"])
            for acc in live_raw.get("unlockedAccessories") or []:
                if acc != "none":
                    self.assertIn(acc, live_mig["ownedIds"])
            for aura in live_raw.get("unlockedAuras") or []:
                if aura != "none":
                    self.assertIn(aura, live_mig["ownedIds"])

        # Economy sanity check: ~85 days of regular habits reaches Level 20 and affords Mythic.
        gamification_store.reset_state(now_ms=self._ms(2026, 1, 1))
        start_day = datetime.date(2026, 1, 1)
        for offset in range(90):
            d = start_day + datetime.timedelta(days=offset)
            ms = self._ms(d.year, d.month, d.day, 12)
            gamification_store.sync_trackers(
                {
                    "sr": {"todayReviewed": 18 + (offset % 5)},
                    "exercise": {"todayCompleted": 2 + (offset % 2)},
                    "weekly": {"focusSessionsToday": 1 + (offset % 2), "focusSecondsToday": 2400},
                    "todo": {"doneKeys": [f"daily-habit-{offset}-a", f"daily-habit-{offset}-b"]},
                },
                now_ms=ms,
            )
        final_st = gamification_store.get_status(now_ms=self._ms(2026, 3, 31))["state"]
        self.assertGreaterEqual(final_st["level"], 20)
        self.assertGreaterEqual(final_st["pearls"], 600)


class AmbientNaturalConversationTests(unittest.TestCase):
    def test_no_git_diff_spam_for_normal_coding(self) -> None:
        ctx = {
            "focusedApp": "Antigravity",
            "focusedTitle": "Alis-Companion - Alis - AgentWorkspace",
            "dwellMinutes": 12,
        }
        for angle in ("playful_aside", "curious_question", "micro_chat", "visual_detail", "liquid_metaphor"):
            chip = ambient_commentary._suggest_ambient_action_chip(ctx, lang="en", angle_name=angle)
            self.assertIsNone(chip, f"Unexpected chip emitted for angle={angle}: {chip}")

        # Full fallback generation on Antigravity should not attach Git Diff
        res = ambient_commentary.generate_mascot_commentary({
            "desktopContext": ctx,
            "character": "dolphin",
            "allowContextualFallback": True,
            "localOnly": True,
            "gamificationSummary": "Lv.3 · 45 Pearls · 4d streak",
        })
        self.assertTrue(res["ok"])
        self.assertFalse(res["skipped"])
        self.assertNotIn("actionChip", res)
        self.assertTrue(res["remark"].strip())

    def test_high_signal_chip_and_cooldown(self) -> None:
        stretch_ctx = {"focusedApp": "foot", "focusedTitle": "zsh", "dwellMinutes": 52}
        chip = ambient_commentary._suggest_ambient_action_chip(stretch_ctx, lang="en", angle_name="gentle_care")
        self.assertIsNotNone(chip)
        self.assertEqual(chip["label"], "2m Stretch")

        suppressed = ambient_commentary._suggest_ambient_action_chip(
            stretch_ctx, lang="en", angle_name="gentle_care", recent_chips=["2m stretch"]
        )
        self.assertIsNone(suppressed)

    def test_all_six_character_voices_work(self) -> None:
        ctx = {"focusedApp": "obsidian", "focusedTitle": "Daily Study Notes", "dwellMinutes": 10}
        for cid in ("aqua", "octo", "dolphin", "whale", "manta", "shark"):
            res = ambient_commentary.generate_mascot_commentary({
                "desktopContext": ctx,
                "character": cid,
                "allowContextualFallback": True,
                "localOnly": True,
            })
            self.assertTrue(res["ok"], f"Failed for character {cid}")
            self.assertFalse(res["skipped"])
            self.assertGreater(len(res["remark"]), 10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
