"""Persistent Mochi-inspired gamification, habit tracker, and 600-item wardrobe state for Alis Companion.

Rewards are derived from *watermarks*: every tracker remembers how much of a
source counter has already been credited so repeated syncs (QML debounce,
60 s heartbeat, restarts) never double count. Daily counters roll over on the
client's local day; cumulative counters (yearly checklists, milestones, todo
identities, personal bests) are never reset so they cannot be re-credited.

Level & Pearl Economy Curve (designed for multi-month progression to Mythic):
  - XP per level:
      * Levels 1–5: ``80 + (lvl - 1) * 45`` (80, 125, 170, 215, 260 XP; cum 850 at L6)
      * Levels 6+:  ``80 + (lvl - 1) * 45 + (lvl - 5) * 25``
    Cumulative XP milestones:
      * Level 3  (Uncommon, 25–40p):     205 XP  (~1–2 active days)
      * Level 6  (Rare, 50–80p):         850 XP  (~4–6 days)
      * Level 10 (Epic, 100–150p):     2,590 XP  (~2–3 weeks)
      * Level 15 (Legendary, 200–300p): 6,340 XP (~5–6 weeks)
      * Level 20 (Mythic, 400–600p):  11,840 XP  (~2.5–4 months of regular habits)
  - Typical daily earnings (~120–240 XP/day, ~30–55 Pearls/day from flashcards,
    workouts, focus laps, tasks, plus daily-capped care/perform actions) plus
    +15 Pearls per level-up (+285 bonus Pearls by Level 20) allow steady
    Common/Uncommon/Rare/Epic unlocking along the way while reaching Mythic tier
    and affording 400–600 Pearl Mythic items over ~2.5–4 months.
"""

from __future__ import annotations

import contextlib
import copy
import datetime as _dt
import hashlib
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Iterator

try:  # POSIX advisory lock so concurrent utility workers cannot lose updates.
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    _fcntl = None  # type: ignore[assignment]

try:
    import wardrobe_catalog as _wardrobe_catalog
except ImportError:  # pragma: no cover - package import fallback
    from . import wardrobe_catalog as _wardrobe_catalog

_LOCK = threading.RLock()

COMPANION_IDS = ("aqua", "octo", "dolphin", "whale", "manta", "shark")
EQUIP_SLOTS = ("accessory", "clothes", "aura", "effect", "behavior")
_SLOT_TO_FIELD: dict[str, str] = {
    "accessory": "equippedAccessory",
    "clothes": "equippedClothes",
    "aura": "equippedAura",
    "effect": "equippedEffect",
    "behavior": "equippedBehavior",
}
_CATEGORY_ALIASES: dict[str, str] = {
    "accessory": "accessory",
    "accessories": "accessory",
    "clothes": "clothes",
    "aura": "aura",
    "auras": "aura",
    "effect": "effect",
    "effects": "effect",
    "action": "action",
    "actions": "action",
    "behavior": "behavior",
    "behaviors": "behavior",
}

# Reward tuning (XP, Pearls) per credited unit.
SR_REVIEW_REWARD = (4, 1)
SR_STREAK_REWARD = (20, 5)
EXERCISE_REWARD = (25, 6)
EXERCISE_PR_REWARD = (30, 8)
FOCUS_SESSION_REWARD = (20, 5)
TODO_REWARD = (10, 2)
TODO_DAILY_CAP = 20
YEARLY_CHECKLIST_REWARD = (15, 4)
MILESTONE_REWARD = (40, 10)
PERFORM_REWARD = (4, 1, 1)  # (xp, pearls, bond)
PERFORM_DAILY_CAP = 12
PR_MIN_IMPROVEMENT_KG = 0.5
_MAX_TODO_KEYS = 500
_MAX_PR_ENTRIES = 300

_CATALOG: dict[str, Any] = _wardrobe_catalog.build_catalog()
_ITEM_BY_ID: dict[str, dict[str, Any]] = {it["id"]: it for it in _CATALOG["items"]}
_LEGACY_MAP: dict[str, str] = dict(_CATALOG["legacyMap"])
_SEASON_LABELS: dict[str, str] = {s["id"]: s["label"] for s in _CATALOG["seasons"]}

# Legacy subset constants preserved for backward compatibility.
ACCESSORY_CATALOG: tuple[dict[str, Any], ...] = (
    {"id": "none", "label": "None", "cost": 0, "unlockLevel": 1, "icon": "block", "description": "Clean look without headwear."},
) + tuple(
    {
        "id": it["id"],
        "label": it["name"],
        "cost": it["price"],
        "unlockLevel": it["level"],
        "icon": it["icon"],
        "description": it["desc"],
    }
    for it in _CATALOG["items"]
    if it["category"] == "accessory" and it.get("legacyId")
)

AURA_CATALOG: tuple[dict[str, Any], ...] = (
    {"id": "none", "label": "Clean Glass", "cost": 0, "unlockLevel": 1, "icon": "water_drop", "description": "Subtle default ambient aura."},
) + tuple(
    {
        "id": it["id"],
        "label": it["name"],
        "cost": it["price"],
        "unlockLevel": it["level"],
        "icon": it["icon"],
        "description": it["desc"],
    }
    for it in _CATALOG["items"]
    if it["category"] == "aura" and it.get("legacyId")
)

_STARTER_ACCESSORIES = ("star_clip", "headband")
_STARTER_AURAS = ("bubbles", "starlight")
_STARTER_ACTIONS = tuple(_wardrobe_catalog.LEGACY_TRICK_IDS)
_STARTER_OWNED: tuple[str, ...] = _STARTER_ACCESSORIES + _STARTER_AURAS + _STARTER_ACTIONS
_ISO_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------- helpers

def _int(value: Any, default: int = 0) -> int:
    """Lenient int coercion: malformed JSON fields must never wipe progress."""
    try:
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return int(value) if value == value else default  # NaN guard
        if isinstance(value, str) and value.strip():
            return int(float(value.strip()))
    except (TypeError, ValueError, OverflowError):
        pass
    return default


def _nonneg(value: Any, default: int = 0) -> int:
    return max(0, _int(value, default))


def _float(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
        return out if out == out and out not in (float("inf"), float("-inf")) else default
    except (TypeError, ValueError):
        return default


def _state_path() -> Path:
    base = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state"))
    return base / "alis-companion" / "gamification.json"


def _today_str(now_ms: int | None = None) -> str:
    if now_ms is not None:
        dt = _dt.datetime.fromtimestamp(max(0, _int(now_ms)) / 1000.0)
    else:
        dt = _dt.datetime.now()
    return dt.strftime("%Y-%m-%d")


def _yesterday_str(today: str) -> str:
    try:
        return (_dt.date.fromisoformat(today) - _dt.timedelta(days=1)).isoformat()
    except Exception:
        return ""


def _resolve_day(now_ms: Any = None, client_day: Any = None) -> str:
    """Prefer the shell's local day (QML `Date`) so both sides roll over together.

    The client value is only trusted when it is a valid ISO date within one day
    of the server clock (guards against garbage / replayed payloads).
    """
    server_day = _today_str(_int(now_ms) if now_ms is not None else None)
    cand = str(client_day or "").strip()
    if not _ISO_DAY_RE.match(cand):
        return server_day
    try:
        delta = abs((_dt.date.fromisoformat(cand) - _dt.date.fromisoformat(server_day)).days)
    except ValueError:
        return server_day
    return cand if delta <= 1 else server_day


def _normalize_category(raw: Any) -> str:
    key = str(raw or "").strip().lower()
    return _CATEGORY_ALIASES.get(key, "")


def _resolve_item_id(raw: Any) -> str:
    key = str(raw or "").strip()
    if not key or key.lower() == "none":
        return ""
    if key in _ITEM_BY_ID:
        return key
    low = key.lower()
    if low in _ITEM_BY_ID:
        return low
    if key in _LEGACY_MAP:
        return _LEGACY_MAP[key]
    if low in _LEGACY_MAP:
        return _LEGACY_MAP[low]
    return ""


def _xp_needed_for_level(level: int) -> int:
    lvl = max(1, int(level))
    base = 80 + (lvl - 1) * 45
    if lvl > 5:
        base += (lvl - 5) * 25
    return base


def compute_level_progress(total_xp: int) -> tuple[int, int, int]:
    xp = max(0, int(total_xp))
    level = 1
    while level < 999:
        need = _xp_needed_for_level(level)
        if xp < need:
            return level, xp, need
        xp -= need
        level += 1
    return level, xp, _xp_needed_for_level(level)


def _todo_key_hash(raw: Any) -> str:
    text = " ".join(str(raw or "").split()).lower()
    if not text:
        return ""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _default_mastery() -> dict[str, dict[str, int]]:
    return {cid: {"xp": 0, "level": 1, "tricks": 0, "pets": 0, "actions": 0} for cid in COMPANION_IDS}


def _default_trackers(day: str) -> dict[str, Any]:
    return {
        "sr": {
            "date": day,
            "todayReviewed": 0,
            "rewardedTodayCount": 0,
            "staleCarry": 0,
            "streakDays": 0,
            "bestStreakRewarded": 0,
            "matureCount": 0,
            "totalCount": 0,
        },
        "exercise": {
            "date": day,
            "todayCompleted": 0,
            "rewardedTodayCount": 0,
            "streakDays": 0,
            "weeklyVolumeKg": 0.0,
            "prCount": 0,
            "rewardedPrCount": 0,
            "prBest": {},
            "prSeeded": False,
        },
        "weekly": {
            "date": day,
            "completedCount": 0,
            "focusSessionsToday": 0,
            "rewardedFocusToday": 0,
            "staleCarry": 0,
            "focusMinutesToday": 0,
        },
        "yearly": {
            "milestonesTotal": 0,
            "milestonesDone": 0,
            "rewardedMilestonesDone": 0,
            "milestonesSeeded": False,
            "checklistDoneTotal": 0,
            "rewardedChecklistDone": 0,
        },
        "todo": {
            "date": day,
            "completedToday": 0,
            "rewardedToday": 0,
            "doneCount": 0,
            "openCount": 0,
            "source": "",
            "rewardedKeys": [],
            "seeded": False,
        },
    }


def _sync_legacy_unlocked(state: dict[str, Any]) -> None:
    owned = [iid for iid in state.get("ownedIds") or [] if iid in _ITEM_BY_ID]
    state["ownedIds"] = owned
    state["unlockedAccessories"] = ["none"] + [
        iid for iid in owned if _ITEM_BY_ID[iid]["category"] == "accessory"
    ]
    state["unlockedAuras"] = ["none"] + [
        iid for iid in owned if _ITEM_BY_ID[iid]["category"] == "aura"
    ]


def _default_state(today: str | None = None) -> dict[str, Any]:
    day = today or _today_str()
    state: dict[str, Any] = {
        "version": 3,
        "totalXp": 0,
        "level": 1,
        "xpIntoLevel": 0,
        "xpNextLevel": _xp_needed_for_level(1),
        "pearls": 30,
        "bondScore": 0,
        "totalActions": 0,
        "streakDays": 0,
        "lastActiveDate": "",
        "unlockedCharacters": list(COMPANION_IDS),
        "ownedIds": list(_STARTER_OWNED),
        "unlockedAccessories": ["none"] + list(_STARTER_ACCESSORIES),
        "unlockedAuras": ["none"] + list(_STARTER_AURAS),
        "equippedAccessory": "none",
        "equippedClothes": "none",
        "equippedAura": "bubbles",
        "equippedEffect": "none",
        "equippedBehavior": "none",
        "characterMastery": _default_mastery(),
        "dailyCounts": {"date": day, "pet": 0, "trick": 0, "chat": 0, "perform": 0},
        "trackers": _default_trackers(day),
        "recentEvents": [],
        "updatedAtMs": int(time.time() * 1000),
    }
    _sync_legacy_unlocked(state)
    return state


def _merge_tracker(base: dict[str, Any], raw: Any) -> None:
    """Merge persisted tracker values onto defaults, coercing to the default's type."""
    if not isinstance(raw, dict):
        return
    for key, default in list(base.items()):
        if key not in raw:
            continue
        val = raw[key]
        if isinstance(default, bool):
            base[key] = bool(val)
        elif isinstance(default, int):
            base[key] = _nonneg(val)
        elif isinstance(default, float):
            base[key] = max(0.0, _float(val))
        elif isinstance(default, str):
            base[key] = str(val or "")
        elif isinstance(default, list):
            base[key] = [str(x) for x in val if isinstance(x, str)] if isinstance(val, list) else []
        elif isinstance(default, dict):
            base[key] = {str(k): max(0.0, _float(v)) for k, v in val.items()} if isinstance(val, dict) else {}


def _normalize_state(raw: Any, today: str | None = None) -> dict[str, Any]:
    day = today or _today_str()
    base = _default_state(day)
    if not isinstance(raw, dict):
        return base

    base["totalXp"] = _nonneg(raw.get("totalXp"))
    lvl, into, nxt = compute_level_progress(base["totalXp"])
    base["level"] = lvl
    base["xpIntoLevel"] = into
    base["xpNextLevel"] = nxt
    base["pearls"] = _nonneg(raw.get("pearls"), 30) if raw.get("pearls") is not None else 30
    base["bondScore"] = min(9999, _nonneg(raw.get("bondScore")))
    base["totalActions"] = _nonneg(raw.get("totalActions"))
    base["lastActiveDate"] = str(raw.get("lastActiveDate") or "")
    # A habit streak only survives while the last rewarded day is today or yesterday.
    streak = _nonneg(raw.get("streakDays"))
    if base["lastActiveDate"] not in (day, _yesterday_str(day)):
        streak = 0
    base["streakDays"] = streak

    # Migrate v1/v2 `unlockedAccessories` + `unlockedAuras` and merge v3 `ownedIds`.
    owned: list[str] = []
    seen_owned: set[str] = set()

    def _add_owned(candidate: Any) -> None:
        if not isinstance(candidate, str):
            return
        resolved = _resolve_item_id(candidate)
        if resolved and resolved not in seen_owned:
            seen_owned.add(resolved)
            owned.append(resolved)

    for raw_id in (raw.get("ownedIds") or []):
        _add_owned(raw_id)
    for raw_id in (raw.get("unlockedAccessories") or []):
        _add_owned(raw_id)
    for raw_id in (raw.get("unlockedAuras") or []):
        _add_owned(raw_id)
    for starter in _STARTER_OWNED:
        _add_owned(starter)

    # Ensure equipped legacy items on pre-v3 files remain owned if somehow valid.
    for slot, field in _SLOT_TO_FIELD.items():
        raw_eq = raw.get(field)
        if raw_eq is None and slot == "aura":
            raw_eq = "bubbles"
        eq_str = str(raw_eq if raw_eq is not None else "none").strip()
        if not eq_str or eq_str.lower() == "none":
            base[field] = "none"
            continue
        resolved_eq = _resolve_item_id(eq_str)
        if (
            resolved_eq
            and resolved_eq in seen_owned
            and _ITEM_BY_ID[resolved_eq]["category"] == slot
        ):
            base[field] = resolved_eq
        else:
            base[field] = "none"

    base["ownedIds"] = owned
    _sync_legacy_unlocked(base)

    mastery = _default_mastery()
    raw_mastery = raw.get("characterMastery")
    if isinstance(raw_mastery, dict):
        for cid in COMPANION_IDS:
            m = raw_mastery.get(cid)
            if isinstance(m, dict):
                mxp = _nonneg(m.get("xp"))
                mastery[cid] = {
                    "xp": mxp,
                    "level": 1 + mxp // 100,
                    "tricks": _nonneg(m.get("tricks")),
                    "pets": _nonneg(m.get("pets")),
                    "actions": _nonneg(m.get("actions")),
                }
    base["characterMastery"] = mastery

    dc = raw.get("dailyCounts") if isinstance(raw.get("dailyCounts"), dict) else {}
    if dc.get("date") == day:
        base["dailyCounts"] = {
            "date": day,
            "pet": _nonneg(dc.get("pet")),
            "trick": _nonneg(dc.get("trick")),
            "chat": _nonneg(dc.get("chat")),
            "perform": _nonneg(dc.get("perform")),
        }

    rt = raw.get("trackers") if isinstance(raw.get("trackers"), dict) else {}
    trackers = base["trackers"]
    for k in trackers:
        _merge_tracker(trackers[k], rt.get(k))
    if isinstance(rt.get("yearly"), dict) and "rewardedMilestonesDone" not in rt["yearly"]:
        # Upgraded from v1: milestones finished before this field existed were never
        # rewarded individually; seed on the next sync instead of paying a burst.
        trackers["yearly"]["milestonesSeeded"] = False

    # Roll daily counters if the local day changed. ``staleCarry`` remembers
    # yesterday's final source value: right after midnight a source binding may
    # still report yesterday's total, which must not be credited again.
    if trackers["sr"].get("date") != day:
        carry = trackers["sr"].get("todayReviewed") if trackers["sr"].get("date") == _yesterday_str(day) else 0
        trackers["sr"].update(date=day, todayReviewed=0, rewardedTodayCount=0, staleCarry=_nonneg(carry))
    if trackers["exercise"].get("date") != day:
        trackers["exercise"].update(date=day, todayCompleted=0, rewardedTodayCount=0)
    if trackers["weekly"].get("date") != day:
        carry = trackers["weekly"].get("focusSessionsToday") if trackers["weekly"].get("date") == _yesterday_str(day) else 0
        trackers["weekly"].update(date=day, completedCount=0, focusSessionsToday=0, rewardedFocusToday=0,
                                  focusMinutesToday=0, staleCarry=_nonneg(carry))
    if trackers["todo"].get("date") != day:
        trackers["todo"].update(date=day, completedToday=0, rewardedToday=0)

    events = raw.get("recentEvents")
    if isinstance(events, list):
        base["recentEvents"] = [e for e in events if isinstance(e, dict)][-12:]
    base["updatedAtMs"] = _int(raw.get("updatedAtMs"), int(time.time() * 1000))
    return base


@contextlib.contextmanager
def _store_lock() -> Iterator[None]:
    """Thread + process lock around a read-modify-write cycle."""
    with _LOCK:
        fh = None
        if _fcntl is not None:
            try:
                path = _state_path()
                path.parent.mkdir(parents=True, exist_ok=True)
                fh = open(path.with_suffix(".lock"), "a+", encoding="utf-8")
                _fcntl.flock(fh.fileno(), _fcntl.LOCK_EX)
            except OSError:
                if fh is not None:
                    fh.close()
                fh = None
        try:
            yield
        finally:
            if fh is not None:
                try:
                    _fcntl.flock(fh.fileno(), _fcntl.LOCK_UN)  # type: ignore[union-attr]
                finally:
                    fh.close()


def _load_locked(today: str | None = None) -> dict[str, Any]:
    path = _state_path()
    if not path.exists():
        return _default_state(today)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        # Keep the unreadable file for recovery instead of silently overwriting it.
        try:
            path.replace(path.with_name(f"{path.name}.corrupt-{int(time.time())}"))
        except OSError:
            pass
        return _default_state(today)
    return _normalize_state(data, today)


def _save_locked(state: dict[str, Any]) -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    state["version"] = 3
    _sync_legacy_unlocked(state)
    state["updatedAtMs"] = int(time.time() * 1000)
    payload = json.dumps(state, ensure_ascii=False, indent=2)
    fd, tmp_path = tempfile.mkstemp(prefix=".gamification_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _apply_rewards(
    state: dict[str, Any],
    *,
    xp_delta: int,
    pearl_delta: int,
    bond_delta: int,
    source: str,
    label: str,
    character: str = "aqua",
    today: str | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    day = today or _today_str(now_ms)
    cid = character if character in COMPANION_IDS else "aqua"
    old_level = int(state["level"])
    xp_add = max(0, int(xp_delta))
    pearl_add = max(0, int(pearl_delta))
    bond_add = max(0, int(bond_delta))

    if xp_add > 0 or pearl_add > 0:
        last = str(state.get("lastActiveDate") or "")
        if last == _yesterday_str(day):
            state["streakDays"] = max(1, int(state.get("streakDays") or 0) + 1)
        elif last != day:
            state["streakDays"] = 1
        else:
            state["streakDays"] = max(1, int(state.get("streakDays") or 0))
        state["lastActiveDate"] = day

    state["totalXp"] = int(state["totalXp"]) + xp_add
    new_lvl, into, nxt = compute_level_progress(state["totalXp"])
    leveled_up = new_lvl > old_level
    state["level"] = new_lvl
    state["xpIntoLevel"] = into
    state["xpNextLevel"] = nxt

    auto_unlocks: list[str] = []
    if leveled_up:
        pearl_add += 15 * (new_lvl - old_level)

    state["pearls"] = int(state["pearls"]) + pearl_add
    state["bondScore"] = min(9999, int(state["bondScore"]) + bond_add)
    state["totalActions"] = int(state["totalActions"]) + 1

    m = state["characterMastery"].setdefault(cid, {"xp": 0, "level": 1, "tricks": 0, "pets": 0, "actions": 0})
    m["xp"] = int(m.get("xp") or 0) + xp_add
    m["level"] = 1 + m["xp"] // 100

    evt = {
        "ts": int(now_ms if now_ms is not None else time.time() * 1000),
        "source": str(source),
        "label": str(label)[:96],
        "xpDelta": xp_add,
        "pearlDelta": pearl_add,
        "leveledUp": leveled_up,
        "newLevel": new_lvl,
        "autoUnlocks": auto_unlocks,
    }
    if xp_add > 0 or pearl_add > 0 or leveled_up:
        state["recentEvents"] = (list(state.get("recentEvents") or []) + [evt])[-12:]
    return evt


def _public_state(state: dict[str, Any]) -> dict[str, Any]:
    public_state = copy.deepcopy(state)
    # Identity hashes are bookkeeping only; keep the QML payload small.
    todo_pub = public_state.get("trackers", {}).get("todo")
    if isinstance(todo_pub, dict):
        todo_pub.pop("rewardedKeys", None)
    ex_pub = public_state.get("trackers", {}).get("exercise")
    if isinstance(ex_pub, dict):
        ex_pub.pop("prBest", None)
    return public_state


def _build_response(
    state: dict[str, Any],
    event: dict[str, Any] | None = None,
    *,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    lvl = int(state.get("level") or 1)
    owned = set(state.get("ownedIds") or [])
    resp: dict[str, Any] = {
        "ok": True,
        "state": _public_state(state),
        "event": event,
        "catalog": {
            "totalItems": len(_ITEM_BY_ID),
            "ownedCount": len(owned),
            "nextLevel": lvl + 1,
        },
    }
    if extra:
        resp.update(extra)
    return resp


def _error_response(
    state: dict[str, Any],
    code: str,
    message: str,
) -> dict[str, Any]:
    return {
        "ok": False,
        "state": _public_state(state),
        "error": {"code": str(code), "message": str(message)[:160]},
    }


def get_status(now_ms: int | None = None, today: str | None = None) -> dict[str, Any]:
    with _store_lock():
        state = _load_locked(_resolve_day(now_ms, today))
        return _build_response(state)


# ---------------------------------------------------------------- tracker sync

def _passes_stale_guard(st: dict[str, Any], value: int) -> bool:
    """False while the source still echoes yesterday's final count after rollover."""
    carry = _nonneg(st.get("staleCarry"))
    if carry <= 0:
        return True
    if value == carry:
        return False
    st["staleCarry"] = 0
    return True


def _sync_sr(st: dict[str, Any], src: dict[str, Any], notes: list[str]) -> tuple[int, int]:
    xp = pearls = 0
    rev = _nonneg(src.get("todayReviewed"))
    streak = _nonneg(src.get("streakDays"))
    if not _passes_stale_guard(st, rev):
        rev = 0
    st["todayReviewed"] = rev
    st["streakDays"] = streak
    st["matureCount"] = _nonneg(src.get("matureCount"))
    st["totalCount"] = _nonneg(src.get("totalCount"))
    prev = _nonneg(st.get("rewardedTodayCount"))
    if rev > prev:
        delta = rev - prev
        st["rewardedTodayCount"] = rev
        xp += delta * SR_REVIEW_REWARD[0]
        pearls += delta * SR_REVIEW_REWARD[1]
        notes.append(f"+{delta} flashcards")
    best = _nonneg(st.get("bestStreakRewarded"))
    if streak >= 2 and streak > best:
        st["bestStreakRewarded"] = streak
        xp += SR_STREAK_REWARD[0]
        pearls += SR_STREAK_REWARD[1]
        notes.append(f"{streak}d study streak")
    return xp, pearls


def _sync_exercise(st: dict[str, Any], src: dict[str, Any], notes: list[str]) -> tuple[int, int]:
    xp = pearls = 0
    done = _nonneg(src.get("todayCompleted"))
    st["todayCompleted"] = done
    st["streakDays"] = _nonneg(src.get("streakDays"))
    st["weeklyVolumeKg"] = max(0.0, round(_float(src.get("weeklyVolumeKg")), 1))
    prev = _nonneg(st.get("rewardedTodayCount"))
    if done > prev:
        delta = done - prev
        st["rewardedTodayCount"] = done
        xp += delta * EXERCISE_REWARD[0]
        pearls += delta * EXERCISE_REWARD[1]
        notes.append(f"+{delta} exercises")

    bests_in = src.get("personalBests")
    if isinstance(bests_in, dict):
        # Real PR detection: a lift whose best estimated 1RM improves, or a new
        # weighted lift once the baseline has been seeded.
        known: dict[str, float] = dict(st.get("prBest") or {})
        seeded = bool(st.get("prSeeded"))
        new_prs = 0
        for raw_name, raw_val in bests_in.items():
            name = " ".join(str(raw_name or "").split()).lower()[:80]
            val = round(max(0.0, _float(raw_val)), 1)
            if not name or val <= 0:
                continue
            old = known.get(name)
            if old is None:
                if seeded:
                    new_prs += 1
                known[name] = val
            elif val >= old + PR_MIN_IMPROVEMENT_KG:
                new_prs += 1
                known[name] = val
        if len(known) > _MAX_PR_ENTRIES:
            known = dict(sorted(known.items(), key=lambda kv: kv[1], reverse=True)[:_MAX_PR_ENTRIES])
        st["prBest"] = known
        st["prSeeded"] = True
        st["prCount"] = len(known)
        if new_prs:
            st["rewardedPrCount"] = _nonneg(st.get("rewardedPrCount")) + new_prs
            xp += new_prs * EXERCISE_PR_REWARD[0]
            pearls += new_prs * EXERCISE_PR_REWARD[1]
            notes.append("New workout PR!" if new_prs == 1 else f"{new_prs} workout PRs!")
    elif "prCount" in src:
        # Legacy payload (count of lifts with a record): watermark only.
        prs = _nonneg(src.get("prCount"))
        st["prCount"] = prs
        prev_pr = _nonneg(st.get("rewardedPrCount"))
        if prs > prev_pr:
            delta_pr = prs - prev_pr
            st["rewardedPrCount"] = prs
            xp += delta_pr * EXERCISE_PR_REWARD[0]
            pearls += delta_pr * EXERCISE_PR_REWARD[1]
            notes.append("New workout PR!")
    return xp, pearls


def _sync_focus(st: dict[str, Any], src: dict[str, Any], notes: list[str]) -> tuple[int, int]:
    xp = pearls = 0
    sessions = _nonneg(src.get("focusSessionsToday"))
    focus_min = _nonneg(src.get("focusSecondsToday")) // 60
    if not _passes_stale_guard(st, sessions):
        sessions = focus_min = 0
    st["focusSessionsToday"] = sessions
    st["focusMinutesToday"] = focus_min
    prev = _nonneg(st.get("rewardedFocusToday"))
    if sessions > prev:
        delta = sessions - prev
        st["rewardedFocusToday"] = sessions
        xp += delta * FOCUS_SESSION_REWARD[0]
        pearls += delta * FOCUS_SESSION_REWARD[1]
        notes.append(f"+{delta} focus lap" + ("s" if delta > 1 else ""))
    return xp, pearls


def _sync_yearly(st: dict[str, Any], src: dict[str, Any], notes: list[str]) -> tuple[int, int]:
    xp = pearls = 0
    total = _nonneg(src.get("milestonesTotal"))
    done = min(total, _nonneg(src.get("milestonesDone"))) if total else _nonneg(src.get("milestonesDone"))
    chk_done = _nonneg(src.get("checklistDoneTotal"))
    st["milestonesTotal"] = total
    st["milestonesDone"] = done
    st["checklistDoneTotal"] = chk_done
    prev_chk = _nonneg(st.get("rewardedChecklistDone"))
    if chk_done > prev_chk:
        delta = chk_done - prev_chk
        st["rewardedChecklistDone"] = chk_done
        xp += delta * YEARLY_CHECKLIST_REWARD[0]
        pearls += delta * YEARLY_CHECKLIST_REWARD[1]
        notes.append(f"+{delta} plan checklist")
    if not st.get("milestonesSeeded"):
        st["rewardedMilestonesDone"] = max(_nonneg(st.get("rewardedMilestonesDone")), done)
        st["milestonesSeeded"] = True
    prev_ms = _nonneg(st.get("rewardedMilestonesDone"))
    if done > prev_ms:
        delta = done - prev_ms
        st["rewardedMilestonesDone"] = done
        xp += delta * MILESTONE_REWARD[0]
        pearls += delta * MILESTONE_REWARD[1]
        notes.append("Milestone reached!" if delta == 1 else f"{delta} milestones reached!")
    return xp, pearls


def _sync_todo(st: dict[str, Any], src: dict[str, Any], notes: list[str]) -> tuple[int, int]:
    xp = pearls = 0
    raw_keys = src.get("doneKeys") if isinstance(src.get("doneKeys"), list) else []
    hashes: list[str] = []
    for raw in raw_keys[:1000]:
        h = _todo_key_hash(raw)
        if h and h not in hashes:
            hashes.append(h)
    st["doneCount"] = len(hashes)
    st["openCount"] = _nonneg(src.get("openCount"))
    st["source"] = str(src.get("source") or "")[:24]
    known: list[str] = list(st.get("rewardedKeys") or [])
    known_set = set(known)
    fresh = [h for h in hashes if h not in known_set]
    if not st.get("seeded"):
        # First sight of the todo source: adopt existing completions as baseline.
        known.extend(fresh)
        fresh = []
        st["seeded"] = True
    if fresh:
        known.extend(fresh)
        st["completedToday"] = _nonneg(st.get("completedToday")) + len(fresh)
        room = max(0, TODO_DAILY_CAP - _nonneg(st.get("rewardedToday")))
        credited = min(room, len(fresh))
        if credited:
            st["rewardedToday"] = _nonneg(st.get("rewardedToday")) + credited
            xp += credited * TODO_REWARD[0]
            pearls += credited * TODO_REWARD[1]
            notes.append(f"+{credited} task" + ("s" if credited > 1 else ""))
    st["rewardedKeys"] = known[-_MAX_TODO_KEYS:]
    return xp, pearls


def sync_trackers(
    trackers: dict[str, Any],
    character: str = "aqua",
    now_ms: int | None = None,
    today: str | None = None,
) -> dict[str, Any]:
    trackers = trackers if isinstance(trackers, dict) else {}
    with _store_lock():
        day = _resolve_day(now_ms, today)
        state = _load_locked(day)
        st = state["trackers"]
        xp_gain = 0
        pearl_gain = 0
        notes: list[str] = []

        def section(name: str) -> dict[str, Any]:
            val = trackers.get(name)
            return val if isinstance(val, dict) else {}

        for name, fn, slot in (
            ("sr", _sync_sr, "sr"),
            ("exercise", _sync_exercise, "exercise"),
            ("weekly", _sync_focus, "weekly"),
            ("yearly", _sync_yearly, "yearly"),
            ("todo", _sync_todo, "todo"),
        ):
            src = section(name)
            if src:
                gx, gp = fn(st[slot], src, notes)
                xp_gain += gx
                pearl_gain += gp
        # Weekly card shows tasks finished today (todo integration).
        st["weekly"]["completedCount"] = _nonneg(st["todo"].get("completedToday"))

        evt = None
        if xp_gain > 0 or pearl_gain > 0:
            evt = _apply_rewards(
                state,
                xp_delta=xp_gain,
                pearl_delta=pearl_gain,
                bond_delta=max(1, len(notes) * 2),
                source="tracker_sync",
                label=" · ".join(notes),
                character=character,
                today=day,
                now_ms=now_ms,
            )
        _save_locked(state)
        return _build_response(state, evt)


def award_action(
    kind: str,
    character: str = "aqua",
    label: str = "",
    now_ms: int | None = None,
    today: str | None = None,
) -> dict[str, Any]:
    with _store_lock():
        day = _resolve_day(now_ms, today)
        state = _load_locked(day)
        op = str(kind or "pet").strip().lower()
        cid = character if character in COMPANION_IDS else "aqua"
        dc = state["dailyCounts"]
        m = state["characterMastery"].setdefault(cid, {"xp": 0, "level": 1, "tricks": 0, "pets": 0, "actions": 0})

        xp = 0
        pearls = 0
        bond = 1
        nice_label = label or op
        if op == "pet":
            m["pets"] = int(m.get("pets") or 0) + 1
            if int(dc.get("pet") or 0) < 15:
                dc["pet"] = int(dc.get("pet") or 0) + 1
                xp, pearls, bond = 3, 1, 2
            nice_label = label or f"Petted {cid.capitalize()}"
        elif op == "trick":
            m["tricks"] = int(m.get("tricks") or 0) + 1
            if int(dc.get("trick") or 0) < 10:
                dc["trick"] = int(dc.get("trick") or 0) + 1
                xp, pearls, bond = 5, 1, 2
            nice_label = label or f"{cid.capitalize()} signature trick"
        elif op == "chat":
            if int(dc.get("chat") or 0) < 20:
                dc["chat"] = int(dc.get("chat") or 0) + 1
                xp, pearls, bond = 6, 1, 2
            nice_label = label or "Friendly chat"
        else:
            return _error_response(state, "unknown_action", f"Unknown reward action: {op}")

        evt = _apply_rewards(
            state,
            xp_delta=xp,
            pearl_delta=pearls,
            bond_delta=bond,
            source=op,
            label=nice_label,
            character=cid,
            today=day,
            now_ms=now_ms,
        )
        _save_locked(state)
        return _build_response(state, evt)


# ---------------------------------------------------------------- wardrobe actions

def _can_unlock_in_state(
    state: dict[str, Any],
    raw_item_id: str,
    today: str,
    expected_category: str = "",
) -> dict[str, Any]:
    resolved = _resolve_item_id(raw_item_id)
    if not resolved or resolved not in _ITEM_BY_ID:
        return {"ok": False, "reason": "unknown", "message": f"Unknown item: {raw_item_id}"}
    item = _ITEM_BY_ID[resolved]
    if expected_category and item["category"] != expected_category:
        return {"ok": False, "reason": "unknown", "message": f"Item {item['name']} is in {item['category']}, not {expected_category}."}
    if resolved in (state.get("ownedIds") or []):
        return {"ok": False, "reason": "owned", "message": f"{item['name']} is already owned.", "item": item}
    if not _wardrobe_catalog.season_active(item["season"], today):
        s_label = _SEASON_LABELS.get(item["season"], item["season"])
        return {"ok": False, "reason": "season", "message": f"{item['name']} is only unlockable during {s_label}.", "item": item}
    if int(state.get("level") or 1) < int(item["level"]):
        return {"ok": False, "reason": "level", "message": f"Requires Level {item['level']} to unlock {item['name']}.", "item": item}
    if int(state.get("pearls") or 0) < int(item["price"]):
        return {"ok": False, "reason": "pearls", "message": f"Need {item['price']} Ocean Pearls to unlock {item['name']}.", "item": item}
    return {"ok": True, "reason": "", "message": "", "item": item}


def can_unlock(
    item_id: str,
    now_ms: int | None = None,
    today: str | None = None,
) -> dict[str, Any]:
    with _store_lock():
        day = _resolve_day(now_ms, today)
        state = _load_locked(day)
        chk = _can_unlock_in_state(state, item_id, day)
        return {"ok": chk["ok"], "reason": chk["reason"], "message": chk["message"]}


def equip_item(
    kind: str,
    item_id: str | None = None,
    now_ms: int | None = None,
    today: str | None = None,
) -> dict[str, Any]:
    # Allow single-arg `equip_item("star_clip")` or two-arg `equip_item("accessory", "star_clip")`.
    if item_id is None:
        raw_kind = ""
        raw_item = str(kind or "")
    else:
        raw_kind = str(kind or "")
        raw_item = str(item_id or "")

    with _store_lock():
        day = _resolve_day(now_ms, today)
        state = _load_locked(day)
        slot = _normalize_category(raw_kind)
        if raw_kind.strip() and not slot:
            return _error_response(state, "invalid_slot", f"Unknown reward slot: {raw_kind}")

        if raw_item.strip().lower() == "none":
            if slot in _SLOT_TO_FIELD:
                state[_SLOT_TO_FIELD[slot]] = "none"
                _save_locked(state)
                return _build_response(state)
            return _error_response(state, "invalid_slot", "Specify a slot category to unequip.")

        resolved = _resolve_item_id(raw_item)
        if not resolved or resolved not in _ITEM_BY_ID:
            return _error_response(state, "unknown", f"Unknown wardrobe item: {raw_item}")
        item = _ITEM_BY_ID[resolved]
        cat = item["category"]
        if slot and cat != slot:
            return _error_response(state, "category_mismatch", f"{item['name']} belongs to {cat}, not {slot}.")
        if cat not in _SLOT_TO_FIELD:
            return _error_response(state, "not_equippable", f"{item['name']} is an action — use Perform instead.")
        if resolved not in state["ownedIds"]:
            return _error_response(state, "not_owned", f"{item['name']} is not unlocked yet.")

        state[_SLOT_TO_FIELD[cat]] = resolved
        _save_locked(state)
        return _build_response(state)


def unequip_item(
    category: str,
    now_ms: int | None = None,
    today: str | None = None,
) -> dict[str, Any]:
    with _store_lock():
        day = _resolve_day(now_ms, today)
        state = _load_locked(day)
        slot = _normalize_category(category)
        if slot not in _SLOT_TO_FIELD:
            return _error_response(state, "invalid_slot", f"Cannot unequip category: {category}")
        state[_SLOT_TO_FIELD[slot]] = "none"
        _save_locked(state)
        return _build_response(state)


def unlock_item(
    kind: str,
    item_id: str | None = None,
    now_ms: int | None = None,
    today: str | None = None,
) -> dict[str, Any]:
    if item_id is None:
        raw_kind = ""
        raw_item = str(kind or "")
    else:
        raw_kind = str(kind or "")
        raw_item = str(item_id or "")

    with _store_lock():
        day = _resolve_day(now_ms, today)
        state = _load_locked(day)
        slot = _normalize_category(raw_kind)
        if raw_kind.strip() and not slot:
            return _error_response(state, "invalid_slot", f"Unknown category: {raw_kind}")

        chk = _can_unlock_in_state(state, raw_item, day, expected_category=slot)
        if not chk["ok"]:
            return _error_response(state, chk["reason"], chk["message"])

        item = chk["item"]
        resolved = item["id"]
        price = int(item["price"])
        state["pearls"] = int(state["pearls"]) - price
        state["ownedIds"].append(resolved)
        _sync_legacy_unlocked(state)

        if item["category"] in _SLOT_TO_FIELD:
            state[_SLOT_TO_FIELD[item["category"]]] = resolved

        evt = {
            "ts": int(now_ms if now_ms is not None else time.time() * 1000),
            "source": "unlock",
            "label": f"Unlocked {item['name']}",
            "xpDelta": 0,
            "pearlDelta": -price,
            "leveledUp": False,
            "newLevel": int(state["level"]),
            "autoUnlocks": [item["name"]],
        }
        state["recentEvents"] = (list(state.get("recentEvents") or []) + [evt])[-12:]
        _save_locked(state)
        return _build_response(state, evt)


def perform_action(
    item_id: str,
    character: str = "aqua",
    now_ms: int | None = None,
    today: str | None = None,
) -> dict[str, Any]:
    with _store_lock():
        day = _resolve_day(now_ms, today)
        state = _load_locked(day)
        resolved = _resolve_item_id(item_id)
        if not resolved or resolved not in _ITEM_BY_ID:
            return _error_response(state, "unknown", f"Unknown action: {item_id}")
        item = _ITEM_BY_ID[resolved]
        if item["category"] != "action":
            return _error_response(state, "not_action", f"{item['name']} is not a performable action.")
        if resolved not in state["ownedIds"]:
            return _error_response(state, "not_owned", f"Unlock {item['name']} before performing it.")

        cid = character if character in COMPANION_IDS else "aqua"
        dc = state["dailyCounts"]
        m = state["characterMastery"].setdefault(cid, {"xp": 0, "level": 1, "tricks": 0, "pets": 0, "actions": 0})
        m["actions"] = int(m.get("actions") or 0) + 1

        xp = pearls = bond = 0
        if int(dc.get("perform") or 0) < PERFORM_DAILY_CAP:
            dc["perform"] = int(dc.get("perform") or 0) + 1
            xp, pearls, bond = PERFORM_REWARD

        evt = _apply_rewards(
            state,
            xp_delta=xp,
            pearl_delta=pearls,
            bond_delta=bond,
            source="perform",
            label=f"Performed {item['name']}",
            character=cid,
            today=day,
            now_ms=now_ms,
        )
        _save_locked(state)
        return _build_response(state, evt, extra={"performed": {"id": resolved, "name": item["name"]}})


def reset_state(now_ms: int | None = None, today: str | None = None) -> dict[str, Any]:
    with _store_lock():
        state = _default_state(_resolve_day(now_ms, today))
        _save_locked(state)
        return _build_response(state)


def handle_action(payload: dict[str, Any]) -> dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    op = str(payload.get("op") or "status").strip().lower()
    char = str(payload.get("character") or "aqua").strip().lower()
    now_raw = payload.get("nowMs")
    now_ms = _int(now_raw) if now_raw is not None else None
    today = str(payload.get("today") or "") or None
    if op == "sync_trackers":
        return sync_trackers(payload.get("trackers") if isinstance(payload.get("trackers"), dict) else {}, character=char, now_ms=now_ms, today=today)
    if op == "award":
        return award_action(str(payload.get("kind") or "pet"), character=char, label=str(payload.get("label") or ""), now_ms=now_ms, today=today)
    if op == "equip":
        return equip_item(str(payload.get("kind") or ""), str(payload.get("itemId") or "none"), now_ms=now_ms, today=today)
    if op == "unequip":
        return unequip_item(str(payload.get("category") or payload.get("kind") or ""), now_ms=now_ms, today=today)
    if op == "unlock":
        return unlock_item(str(payload.get("kind") or ""), str(payload.get("itemId") or ""), now_ms=now_ms, today=today)
    if op == "perform":
        return perform_action(str(payload.get("itemId") or payload.get("actionId") or ""), character=char, now_ms=now_ms, today=today)
    if op == "can_unlock":
        return can_unlock(str(payload.get("itemId") or ""), now_ms=now_ms, today=today)
    if op == "reset":
        return reset_state(now_ms=now_ms, today=today)
    return get_status(now_ms=now_ms, today=today)
