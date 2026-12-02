pragma Singleton
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import qs.modules.common
import qs.services
import "../modules/abyss/companion/CompanionCast.js" as Cast
import "../modules/abyss/companion/WardrobeCatalog.js" as WardrobeCatalog

// Central habit gamification, wardrobe & rewards hub. Reads plugin state only through
// public properties (never mutates plugins) and lets gamification_store.py
// credit deltas with persistent watermarks:
//   - Spaced Repetition  (AlisIntergration.spacedRepetition): historyByDay[today].reviewed,
//     todayReviewedCount, streakDays, matureCount, totalCount
//   - Exercises Tracker  (AlisIntergration.exercisesTracker): todaySummary.todayCompletedExercises
//     (always *today*, unlike dayPlan which follows selectedDate), streakDays, weeklyVolumeKg,
//     personalRecords[].bestEstimated1RmKg
//   - Pomodoro           (Persistent.states.timer.pomodoro.todayDate/todaySessions/todayFocusSeconds,
//     day-checked on every read so a stale TimerService binding after midnight is ignored)
//   - Todo / Nexus daily note (Todo.list[].done/content, Todo.nexusBackend.sourceDate)
//   - Yearly planner     (Events.list[].plannerKind/checklist)
Singleton {
    id: root

    property var state: ({
        version: 3,
        totalXp: 0,
        level: 1,
        xpIntoLevel: 0,
        xpNextLevel: 80,
        pearls: 30,
        bondScore: 0,
        totalActions: 0,
        streakDays: 0,
        ownedIds: [
            "star_clip", "headband", "bubbles", "starlight",
            "prismatic_splash", "tentacle_drum", "sonar_flip",
            "rainbow_spout", "constellation_glide", "chomp_spin"
        ],
        equippedAccessory: "none",
        equippedClothes: "none",
        equippedAura: "bubbles",
        equippedEffect: "none",
        equippedBehavior: "none",
        unlockedAccessories: ["none", "star_clip", "headband"],
        unlockedAuras: ["none", "bubbles", "starlight"],
        characterMastery: ({}),
        trackers: ({
            sr: ({ todayReviewed: 0, streakDays: 0, matureCount: 0, totalCount: 0 }),
            exercise: ({ todayCompleted: 0, streakDays: 0, weeklyVolumeKg: 0, prCount: 0 }),
            weekly: ({ completedCount: 0, focusSessionsToday: 0, focusMinutesToday: 0 }),
            yearly: ({ milestonesTotal: 0, milestonesDone: 0, checklistDoneTotal: 0 }),
            todo: ({ completedToday: 0, doneCount: 0, openCount: 0 })
        }),
        recentEvents: []
    })

    property var lastEvent: null
    property string lastNotice: ""
    property int celebrationSeq: 0
    property string celebrationKind: ""
    property int trickSeq: 0
    property string trickKind: ""
    property int actionSeq: 0
    property string actionId: ""

    readonly property int level: Math.max(1, Number(state?.level ?? 1))
    readonly property int totalXp: Math.max(0, Number(state?.totalXp ?? 0))
    readonly property int xpIntoLevel: Math.max(0, Number(state?.xpIntoLevel ?? 0))
    readonly property int xpNextLevel: Math.max(1, Number(state?.xpNextLevel ?? 80))
    readonly property int pearls: Math.max(0, Number(state?.pearls ?? 0))
    readonly property int bondScore: Math.max(0, Number(state?.bondScore ?? 0))
    readonly property int streakDays: Math.max(0, Number(state?.streakDays ?? 0))
    readonly property real xpProgress: Math.max(0, Math.min(1, xpIntoLevel / xpNextLevel))

    function _resolvedEquipped(rawVal, expectedCategory, fallbackVal): string {
        if (rawVal === undefined || rawVal === null)
            return fallbackVal
        const raw = String(rawVal).trim()
        if (!raw.length || raw.toLowerCase() === "none")
            return "none"
        const item = WardrobeCatalog.byId(raw)
        if (!item || item.category !== expectedCategory)
            return "none"
        return item.id
    }

    readonly property string equippedAccessory: root._resolvedEquipped(state?.equippedAccessory, "accessory", "none")
    readonly property string equippedClothes: root._resolvedEquipped(state?.equippedClothes, "clothes", "none")
    readonly property string equippedAura: root._resolvedEquipped(state?.equippedAura, "aura", "bubbles")
    readonly property string equippedEffect: root._resolvedEquipped(state?.equippedEffect, "effect", "none")
    readonly property string equippedBehavior: root._resolvedEquipped(state?.equippedBehavior, "behavior", "none")

    readonly property var ownedIds: {
        const out = []
        const seen = {}
        const addList = arr => {
            if (!Array.isArray(arr)) return
            for (let i = 0; i < arr.length; ++i) {
                const resolved = WardrobeCatalog.resolveId(arr[i])
                if (resolved && !seen[resolved]) {
                    seen[resolved] = true
                    out.push(resolved)
                }
            }
        }
        addList(state?.ownedIds)
        addList(state?.unlockedAccessories)
        addList(state?.unlockedAuras)
        return out
    }

    readonly property var _ownedSet: {
        const set = {}
        const ids = root.ownedIds
        for (let i = 0; i < ids.length; ++i)
            set[ids[i]] = true
        return set
    }

    readonly property var catalogAccessories: root._legacyCategoryRows("accessory", "None", "block", "Clean look without headwear.", root.equippedAccessory)
    readonly property var catalogAuras: root._legacyCategoryRows("aura", "Clean Glass", "water_drop", "Subtle default ambient aura.", root.equippedAura)

    function _legacyCategoryRows(cat, noneLabel, noneIcon, noneDesc, currentEquipped): var {
        const rows = [{
            id: "none",
            label: noneLabel,
            cost: 0,
            unlockLevel: 1,
            icon: noneIcon,
            description: noneDesc,
            unlocked: true,
            equipped: currentEquipped === "none"
        }]
        const list = WardrobeCatalog.forCategory(cat)
        for (let i = 0; i < list.length; ++i) {
            const it = list[i]
            rows.push({
                id: it.id,
                label: it.name,
                cost: it.price,
                unlockLevel: it.level,
                icon: it.icon,
                description: it.desc,
                tier: it.tier,
                season: it.season,
                unlocked: Boolean(root._ownedSet[it.id]),
                equipped: currentEquipped === it.id
            })
        }
        return rows
    }

    readonly property var _celebrationKinds: ["confetti", "levelup", "heart"]

    property real _lastPetAt: 0
    property real _lastTrickAt: 0
    property real _lastChatAt: 0
    property string _lastSyncHash: ""
    // Bumped by the heartbeat so the digest re-evaluates across midnight even
    // when no source property changes.
    property string _clockDay: root._todayIso()

    signal rewardCelebrated(string kind, string label, int xpDelta, int pearlDelta, bool leveledUp)

    function equippedForCategory(category): string {
        const cat = String(category ?? "").trim().toLowerCase()
        if (cat === "accessory") return root.equippedAccessory
        if (cat === "clothes") return root.equippedClothes
        if (cat === "aura") return root.equippedAura
        if (cat === "effect") return root.equippedEffect
        if (cat === "behavior") return root.equippedBehavior
        return "none"
    }

    function highestEquippedWardrobeMeta(): var {
        const slots = [
            { cat: "accessory", id: root.equippedAccessory },
            { cat: "clothes", id: root.equippedClothes },
            { cat: "aura", id: root.equippedAura },
            { cat: "effect", id: root.equippedEffect },
            { cat: "behavior", id: root.equippedBehavior }
        ]
        let bestRank = 0
        let best = null
        for (let i = 0; i < slots.length; ++i) {
            const raw = String(slots[i].id ?? "")
            if (!raw || raw === "none") continue
            const it = WardrobeCatalog.byId(raw)
            if (!it) continue
            const r = WardrobeCatalog.tierRank(it.tier)
            if (r > bestRank) {
                bestRank = r
                best = it
            }
        }
        return ({
            rank: bestRank,
            tier: best ? String(best.tier || "common") : "",
            itemId: best ? String(best.id || "") : "",
            itemName: best ? String(best.name || "") : "",
            category: best ? String(best.category || "") : ""
        })
    }

    function isOwned(id): bool {
        const resolved = WardrobeCatalog.resolveId(id)
        return Boolean(resolved && root._ownedSet[resolved])
    }

    function canUnlock(id): var {
        const item = WardrobeCatalog.byId(id)
        if (!item)
            return ({ ok: false, reason: "unknown", message: "Unknown wardrobe item." })
        if (root.isOwned(item.id))
            return ({ ok: false, reason: "owned", message: item.name + " is already owned." })
        if (!WardrobeCatalog.seasonActive(item.season, new Date())) {
            const sInfo = WardrobeCatalog.seasonInfo(item.season)
            const sLabel = sInfo ? sInfo.label : item.season
            return ({ ok: false, reason: "season", message: item.name + " is only unlockable during " + sLabel + "." })
        }
        if (root.level < Number(item.level ?? 1))
            return ({ ok: false, reason: "level", message: "Requires Level " + item.level + " to unlock " + item.name + "." })
        if (root.pearls < Number(item.price ?? 0))
            return ({ ok: false, reason: "pearls", message: "Need " + item.price + " Ocean Pearls to unlock " + item.name + "." })
        return ({ ok: true, reason: "", message: "" })
    }

    function unlock(id): bool {
        const item = WardrobeCatalog.byId(id)
        const chk = root.canUnlock(id)
        if (!chk.ok || !item) {
            root.lastNotice = String(chk.message || "Cannot unlock item.")
            return false
        }
        root.lastNotice = ""
        return AquaMind.sendGamificationAction("unlock", {
            kind: item.category,
            itemId: item.id,
            character: AquaMind.character,
            today: root._todayIso()
        })
    }

    function equip(id): bool {
        const item = WardrobeCatalog.byId(id)
        if (!item) {
            root.lastNotice = "Unknown wardrobe item."
            return false
        }
        if (item.category === "action") {
            root.lastNotice = item.name + " is an action — use Perform instead."
            return false
        }
        if (!root.isOwned(item.id)) {
            root.lastNotice = item.name + " is not unlocked yet."
            return false
        }
        root.lastNotice = ""
        return AquaMind.sendGamificationAction("equip", {
            kind: item.category,
            itemId: item.id,
            character: AquaMind.character,
            today: root._todayIso()
        })
    }

    function unequip(category): bool {
        const cat = String(category ?? "").trim().toLowerCase()
        if (!["accessory", "clothes", "aura", "effect", "behavior"].includes(cat)) {
            root.lastNotice = "Cannot unequip " + cat + "."
            return false
        }
        root.lastNotice = ""
        return AquaMind.sendGamificationAction("unequip", {
            category: cat,
            character: AquaMind.character,
            today: root._todayIso()
        })
    }

    function performAction(id): bool {
        const item = WardrobeCatalog.byId(id)
        if (!item || item.category !== "action") {
            root.lastNotice = "Unknown wardrobe action."
            return false
        }
        if (!root.isOwned(item.id)) {
            root.lastNotice = "Unlock " + item.name + " before performing it."
            return false
        }
        root.lastNotice = ""
        root.actionId = item.id
        root.actionSeq = root.actionSeq + 1
        if (root._trickOwner(item.id).length > 0) {
            root.trickKind = item.id
            root.trickSeq = root.trickSeq + 1
        }
        AquaMind.sendGamificationAction("perform", {
            itemId: item.id,
            today: root._todayIso(),
            character: Cast.normalize(AquaMind.character)
        })
        return true
    }

    function masteryFor(character): var {
        const key = Cast.normalize(character)
        const map = root.state?.characterMastery
        return (map && map[key]) ? map[key] : ({ xp: 0, level: 1, tricks: 0, pets: 0, actions: 0 })
    }

    function _todayIso(): string {
        const d = new Date()
        return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
    }

    function _spacedRepetitionService(): var {
        if (typeof AlisIntergration === "undefined" || !AlisIntergration) return null
        return AlisIntergration.spacedRepetition ?? AlisIntergration.session?.spacedRepetition ?? null
    }

    function _exercisesTrackerService(): var {
        if (typeof AlisIntergration === "undefined" || !AlisIntergration) return null
        return AlisIntergration.exercisesTracker ?? AlisIntergration.session?.exercisesTracker ?? null
    }

    function _num(value): real {
        const n = Number(value)
        return Number.isFinite(n) ? n : 0
    }

    function collectTrackerSnapshot(): var {
        const todayStr = root._todayIso()
        void root._clockDay
        const snap = { today: todayStr }

        // 1. Spaced Repetition (omitted while the plugin is disabled/unloaded so the
        //    store keeps the last known values instead of zeroing them).
        try {
            const sr = root._spacedRepetitionService()
            if (sr && sr.ready === true) {
                void sr.todayReviewedCount // change notification; value read fresh below
                // historyByDay is keyed by the local civil day and is read fresh here,
                // so a cached analytics value from yesterday cannot leak past midnight.
                const hist = sr.historyByDay ?? ({})
                const todayEntry = hist[todayStr]
                snap.sr = {
                    todayReviewed: todayEntry ? root._num(todayEntry.reviewed) : 0,
                    streakDays: root._num(sr.streakDays),
                    matureCount: root._num(sr.matureCount),
                    totalCount: root._num(sr.totalCount)
                }
            }
        } catch (_e) {}

        // 2. Exercises Tracker: todaySummary is always computed for today
        //    (dayPlan follows the user's selectedDate in the tracker UI).
        try {
            const ex = root._exercisesTrackerService()
            if (ex && ex.ready === true) {
                void ex.revision
                const summary = ex.todaySummary ?? ({})
                const isToday = String(summary.todayDate ?? "") === todayStr
                const records = Array.isArray(ex.personalRecords) ? ex.personalRecords : []
                const bests = {}
                for (let i = 0; i < records.length && i < 300; ++i) {
                    const rec = records[i]
                    const name = String(rec?.name ?? "").trim()
                    const best = root._num(rec?.bestEstimated1RmKg) || root._num(rec?.maxWeightKg)
                    if (name.length && best > 0) bests[name] = best
                }
                snap.exercise = {
                    todayCompleted: isToday ? root._num(summary.todayCompletedExercises) : 0,
                    streakDays: root._num(ex.streakDays),
                    weeklyVolumeKg: root._num(ex.weeklyVolumeKg),
                    personalBests: bests
                }
            }
        } catch (_e) {}

        // 3. Pomodoro focus laps (TimerService persists them in Persistent.states).
        try {
            void (typeof TimerService !== "undefined" ? TimerService.todaySessions : 0)
            const pomo = (typeof Persistent !== "undefined" && Persistent.ready) ? Persistent.states?.timer?.pomodoro : null
            if (pomo) {
                const fresh = String(pomo.todayDate ?? "") === todayStr
                snap.weekly = {
                    focusSessionsToday: fresh ? Math.max(0, root._num(pomo.todaySessions)) : 0,
                    focusSecondsToday: fresh ? Math.max(0, root._num(pomo.todayFocusSeconds)) : 0
                }
            }
        } catch (_e) {}

        // 4. Yearly planner: checklists on yearly plans/trips/milestones + milestones done.
        try {
            const evList = (typeof Events !== "undefined" && Events.ready && Array.isArray(Events.list)) ? Events.list : null
            if (evList) {
                let yrTotal = 0
                let yrDone = 0
                let yrCheckDone = 0
                for (let i = 0; i < evList.length; ++i) {
                    const ev = evList[i]
                    if (!ev) continue
                    const pk = String(ev.plannerKind ?? "").toLowerCase()
                    const cl = Array.isArray(ev.checklist) ? ev.checklist : []
                    let allChkDone = cl.length > 0
                    for (let c = 0; c < cl.length; ++c) {
                        if (cl[c]?.done === true) yrCheckDone += 1
                        else allChkDone = false
                    }
                    if (pk === "milestone") {
                        yrTotal += 1
                        if (ev.done === true || allChkDone) yrDone += 1
                    }
                }
                snap.yearly = { milestonesTotal: yrTotal, milestonesDone: yrDone, checklistDoneTotal: yrCheckDone }
            }
        } catch (_e) {}

        // 5. Todo (internal list or Nexus daily-note tasks). Completed tasks are sent
        //    as identity keys; the store credits each identity once (capped per day).
        try {
            if (typeof Todo !== "undefined" && Todo && Todo.ready === true && Array.isArray(Todo.list)) {
                const dailyNote = Todo.useNexus === true && Todo.useMarkdownNote === true
                const notePrefix = dailyNote ? (String(Todo.nexusBackend?.sourceDate ?? todayStr) + "|") : ""
                const doneKeys = []
                let openCount = 0
                const list = Todo.list
                for (let i = 0; i < list.length && i < 1000; ++i) {
                    const item = list[i]
                    if (!item) continue
                    const text = String(item.content ?? item.title ?? item.text ?? "").trim()
                    if (!text.length) continue
                    if (item.done === true) doneKeys.push(notePrefix + text)
                    else openCount += 1
                }
                snap.todo = { doneKeys: doneKeys, openCount: openCount, source: String(Todo.backend ?? "internal") }
            }
        } catch (_e) {}

        return snap
    }

    function applyServerPayload(res): void {
        if (!res || typeof res !== "object") return
        if (res.state) root.state = res.state
        if (res.event && typeof res.event === "object") {
            root.lastEvent = res.event
            const xp = Number(res.event.xpDelta ?? 0)
            const pr = Number(res.event.pearlDelta ?? 0)
            const lvlUp = Boolean(res.event.leveledUp)
            if (lvlUp || xp >= 12 || res.event.source === "unlock") {
                root.celebrationKind = lvlUp ? "levelup" : "confetti"
                root.celebrationSeq = root.celebrationSeq + 1
                root.rewardCelebrated(root.celebrationKind, String(res.event.label ?? ""), xp, pr, lvlUp)
            }
        }
        root.lastNotice = (res.error && res.error.message) ? String(res.error.message) : ""
    }

    function refresh(): bool {
        return AquaMind.sendGamificationAction("status", { character: AquaMind.character, today: root._todayIso() })
    }

    function syncTrackers(force = false): void {
        const snap = collectTrackerSnapshot()
        const h = JSON.stringify(snap)
        if (!force && h === root._lastSyncHash) return
        const sent = AquaMind.sendGamificationAction("sync_trackers", {
            character: AquaMind.character,
            today: snap.today,
            trackers: snap
        })
        // Only remember the snapshot once it was actually queued, so a busy
        // worker does not swallow the update until the next source change.
        if (sent === false) {
            root._lastSyncHash = ""
            if (root._syncRetryCount < 6 && !syncRetryTimer.running) {
                root._syncRetryCount = root._syncRetryCount + 1
                syncRetryTimer.restart()
            }
        } else {
            root._lastSyncHash = h
            root._syncRetryCount = 0
            syncRetryTimer.stop()
        }
    }

    function recordPet(character = ""): void {
        root.celebrationKind = "heart"
        root.celebrationSeq = root.celebrationSeq + 1
        const now = Date.now()
        if (now - root._lastPetAt < 8000) return
        root._lastPetAt = now
        AquaMind.sendGamificationAction("award", {
            kind: "pet",
            today: root._todayIso(),
            character: Cast.normalize(character || AquaMind.character)
        })
    }

    // Accepts either a companion id ("dolphin") or a signature trick id
    // ("sonar_flip", as documented for the `trick <kind>` IPC).
    function _trickOwner(kind): string {
        const key = String(kind || "").trim().toLowerCase()
        if (!key.length) return ""
        for (const cid of ["aqua", "octo", "dolphin", "whale", "manta", "shark"]) {
            if (cid === key || String(Cast.meta(cid).signatureTrick) === key) return cid
        }
        return ""
    }

    function triggerTrick(character = ""): string {
        const owner = root._trickOwner(character)
        const cid = Cast.normalize(owner || AquaMind.character)
        const trick = Cast.meta(cid).signatureTrick
        root.trickKind = trick
        root.trickSeq = root.trickSeq + 1
        root.actionId = trick
        root.actionSeq = root.actionSeq + 1
        const now = Date.now()
        if (now - root._lastTrickAt >= 6000) {
            root._lastTrickAt = now
            AquaMind.sendGamificationAction("award", {
                kind: "trick",
                today: root._todayIso(),
                character: cid,
                label: Cast.meta(cid).signatureLabel
            })
        }
        return trick
    }

    function triggerCelebrate(kind = "confetti"): void {
        const k = String(kind || "confetti").trim().toLowerCase()
        root.celebrationKind = root._celebrationKinds.indexOf(k) >= 0 ? k : "confetti"
        root.celebrationSeq = root.celebrationSeq + 1
    }

    function recordChat(character = ""): void {
        const now = Date.now()
        if (now - root._lastChatAt < 15000) return
        root._lastChatAt = now
        AquaMind.sendGamificationAction("award", {
            kind: "chat",
            today: root._todayIso(),
            character: Cast.normalize(character || AquaMind.character)
        })
    }

    function equipItem(kind, itemId): void {
        const iid = String(itemId ?? "").trim()
        if (!iid.length || iid.toLowerCase() === "none") {
            root.unequip(kind)
        } else {
            root.equip(iid)
        }
    }

    function unlockOrEquip(kind, itemId): void {
        const iid = String(itemId ?? "").trim()
        if (!iid.length || iid.toLowerCase() === "none") {
            root.unequip(kind)
            return
        }
        if (root.isOwned(iid))
            root.equip(iid)
        else
            root.unlock(iid)
    }

    function summaryText(): string {
        const t = root.state?.trackers ?? ({})
        const srRev = Number(t.sr?.todayReviewed ?? 0)
        const srStrk = Number(t.sr?.streakDays ?? 0)
        const exDone = Number(t.exercise?.todayCompleted ?? 0)
        const exStrk = Number(t.exercise?.streakDays ?? 0)
        const foc = Number(t.weekly?.focusSessionsToday ?? 0)
        const tasks = Number(t.todo?.completedToday ?? 0)
        const yrDone = Number(t.yearly?.milestonesDone ?? 0)
        return `Lv.${root.level} · ${root.pearls} Pearls · ${root.streakDays}d streak · flashcards=${srRev}(streak ${srStrk}d) · workouts=${exDone}(streak ${exStrk}d) · focus=${foc} · tasks=${tasks} · milestones=${yrDone}`
    }

    Connections {
        target: AquaMind
        function onGamificationUpdated(res): void {
            root.applyServerPayload(res)
        }
    }

    // Every read inside collectTrackerSnapshot() is captured as a binding
    // dependency (Events.list, Persistent pomodoro fields, SR historyByDay,
    // ExercisesTracker revision/todaySummary, Todo.list), so any source change
    // schedules a debounced sync.
    property int _syncRetryCount: 0
    readonly property string _liveTrackerDigest: JSON.stringify(root.collectTrackerSnapshot())
    on_LiveTrackerDigestChanged: {
        root._syncRetryCount = 0
        syncTimer.restart()
    }

    Timer {
        id: syncTimer
        interval: 900
        repeat: false
        onTriggered: root.syncTrackers(false)
    }

    Timer {
        id: syncRetryTimer
        interval: 5000
        repeat: false
        onTriggered: root.syncTrackers(false)
    }

    Connections {
        target: typeof DateTime !== "undefined" ? DateTime : null
        ignoreUnknownSignals: true
        function onTodayDateChanged(): void {
            const day = root._todayIso()
            if (day !== root._clockDay) root._clockDay = day
            root.syncTrackers(false)
        }
    }

    Component.onCompleted: {
        Qt.callLater(() => {
            root.refresh()
            syncTimer.restart()
        })
    }
}
