pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import qs.services
import "../../../services"
import qs.modules.common
import qs.modules.common.functions
import qs.modules.common.widgets
import qs.modules.abyss.looks
import "CompanionCast.js" as Cast
import "WardrobeCatalog.js" as WardrobeCatalog

Item {
    id: root
    objectName: "aquaWardrobePane"
    property Item actor: null
    property bool embeddedMode: false

    property string activeCategory: "accessory"
    property string selectedTier: "all"
    property string ownershipFilter: "all" // "all" | "owned" | "locked"
    property bool onlyInSeason: false
    property string searchQuery: ""
    property string hoveredId: ""
    property Item hoveredCardItem: null
    property bool hoveredCardPressed: false
    property string selectedId: ""
    property var _lastTipItem: null
    property bool _destroyed: false
    Component.onDestruction: _destroyed = true

    property int previewActionSeq: 0
    property string previewActionId: ""
    property int previewCelebrateSeq: 0
    property string previewCelebrateKind: ""

    signal closeRequested()

    function closePane(): void {
        root.closeRequested();
    }

    function clearSearchIfActive(): bool {
        if (searchInput.text.length > 0) {
            searchInput.text = "";
            return true;
        }
        return false;
    }

    function clearCardHover(): void {
        root.hoveredId = "";
        root.hoveredCardItem = null;
        root.hoveredCardPressed = false;
    }

    function formatCompactCount(val): string {
        const n = Math.max(0, Math.floor(Number(val) || 0));
        if (n < 1000)
            return String(n);
        if (n < 10000)
            return (n / 1000).toFixed(1).replace(/\.0$/, "") + "k";
        if (n < 1000000)
            return Math.floor(n / 100) / 10 + "k";
        return (n / 1000000).toFixed(1).replace(/\.0$/, "") + "M";
    }

    readonly property bool hovered: root.visible && wardrobeHover.hovered
    readonly property bool hasActiveInputFocus: searchInput.activeFocus
    readonly property string activeCharacter: Cast.normalize(root.actor?.character || AquaMind.character)
    readonly property var activeCharacterMeta: Cast.meta(root.activeCharacter)
    readonly property var activeMastery: AquaGamification.masteryFor(root.activeCharacter)
    readonly property var activeTrackers: AquaGamification.state?.trackers ?? ({})

    readonly property color colTonalBase: ColorUtils.applyAlpha(
        Qt.color(Appearance.colors.colLayer1Base).valid
            ? Appearance.colors.colLayer1Base
            : Appearance.colors.colLayer0Base,
        1.0
    )
    readonly property bool isLightSurface: Qt.color(root.colTonalBase).hslLightness > 0.55
    readonly property real tonalDir: Qt.color(root.colTonalBase).hslLightness > 0.86 ? -1 : 1
    readonly property color colInk: root.isLightSurface
        ? Appearance.colors.colOnLayer1
        : AbyssStyle.textColor
    readonly property color colMutedInk: root.isLightSurface
        ? ColorUtils.applyAlpha(Appearance.colors.colOnLayer1, 0.68)
        : AbyssStyle.textColorMuted
    readonly property color colAccent: root.isLightSurface
        ? Appearance.colors.colPrimary
        : AbyssStyle.accent
    readonly property color colAccentFg: Qt.color(root.colAccent).hslLightness > 0.58
        ? "#0b1420"
        : "#ffffff"
    readonly property color colSuccess: root.isLightSurface ? "#059669" : "#34d399"
    readonly property color colErrorInk: root.isLightSurface && Qt.color(Appearance.colors.colError).hslLightness > 0.52
        ? ColorUtils.colorWithLightness(Appearance.colors.colError, 0.42)
        : Appearance.colors.colError
    readonly property color colPearlIcon: root.isLightSurface ? "#0284c7" : "#38bdf8"
    readonly property color colStreakIcon: root.isLightSurface ? "#ea580c" : "#fb923c"
    readonly property color colBoxSubtle: ColorUtils.applyAlpha(
        ColorUtils.tonalStep(root.colTonalBase, root.tonalDir * (root.isLightSurface ? 0.030 : 0.018), 1.04),
        0.92
    )
    readonly property color colBoxLayer: ColorUtils.applyAlpha(
        ColorUtils.tonalStep(root.colTonalBase, root.tonalDir * (root.isLightSurface ? 0.048 : 0.026), 1.05),
        0.94
    )
    readonly property color colBoxElevated: ColorUtils.applyAlpha(
        ColorUtils.tonalStep(root.colTonalBase, root.tonalDir * (root.isLightSurface ? 0.072 : 0.046), 1.08),
        0.96
    )
    readonly property color colBoxBorder: ColorUtils.applyAlpha(
        root.colInk,
        root.isLightSurface ? 0.14 : 0.13
    )
    readonly property color colTooltipSurface: Config.options?.panelFamily === "abyss"
        ? ColorUtils.applyAlpha(AbyssStyle.surfaceDeep, 0.97)
        : Appearance.colors.colLayer3
    readonly property bool isLightTooltip: Qt.color(root.colTooltipSurface).hslLightness > 0.55
    readonly property color colTooltipText: Config.options?.panelFamily === "abyss"
        ? (root.isLightTooltip ? Appearance.colors.colOnLayer0 : AbyssStyle.textColor)
        : Appearance.colors.colOnLayer3
    readonly property color colTooltipMuted: ColorUtils.applyAlpha(root.colTooltipText, 0.72)
    readonly property color colTooltipDivider: ColorUtils.applyAlpha(root.colTooltipText, 0.12)

    readonly property var activeSeasonMap: {
        const list = WardrobeCatalog.activeSeasons(new Date());
        const map = {};
        for (let i = 0; i < list.length; ++i)
            map[list[i]] = true;
        return map;
    }

    function isSeasonActive(seasonId): bool {
        const s = String(seasonId || "all");
        return s === "all" || Boolean(root.activeSeasonMap[s]);
    }

    function _adaptiveBadgeColor(hexOrColor, lightCap): color {
        const c = Qt.color(hexOrColor);
        if (!c.valid)
            return root.colAccent;
        if (root.isLightSurface && c.hslLightness > lightCap)
            return ColorUtils.colorWithLightness(c, lightCap);
        return c;
    }

    function tierColor(tierId): color {
        const t = WardrobeCatalog.tierInfo(tierId);
        return root._adaptiveBadgeColor(t ? t.color : "#9ca3af", 0.42);
    }

    function tierLabel(tierId): string {
        const t = WardrobeCatalog.tierInfo(tierId);
        return t ? Translation.tr(String(t.label)) : String(tierId);
    }

    function tierRank(tierId): int {
        return WardrobeCatalog.tierRank(tierId);
    }

    function tierTagline(tierId): string {
        const t = WardrobeCatalog.tierInfo(tierId);
        return t && t.tagline ? Translation.tr(String(t.tagline)) : "";
    }

    function tierPerkIcon(tierId): string {
        const t = WardrobeCatalog.tierInfo(tierId);
        return t && t.perkIcon ? String(t.perkIcon) : "auto_awesome";
    }

    function tierPerksList(tierId): var {
        return WardrobeCatalog.tierPerks(tierId);
    }

    function tierPerksSummary(tierId): string {
        const list = WardrobeCatalog.tierPerks(tierId);
        if (!Array.isArray(list) || list.length === 0)
            return "";
        return list.map(p => Translation.tr(String(p))).join(" · ");
    }

    function seasonLabel(seasonId): string {
        const s = WardrobeCatalog.seasonInfo(seasonId);
        return s ? String(s.label) : String(seasonId);
    }

    function seasonIcon(seasonId): string {
        const s = WardrobeCatalog.seasonInfo(seasonId);
        return s ? String(s.icon) : "event";
    }

    function seasonColor(seasonId): color {
        const s = WardrobeCatalog.seasonInfo(seasonId);
        return s ? root._adaptiveBadgeColor(s.color, 0.44) : root.colAccent;
    }

    function ownedCountInCategory(catId): int {
        void AquaGamification.ownedIds;
        const list = WardrobeCatalog.forCategory(catId);
        let n = 0;
        for (let i = 0; i < list.length; ++i) {
            if (list[i] && AquaGamification.isOwned(list[i].id))
                n += 1;
        }
        return n;
    }

    readonly property var categoryItems: WardrobeCatalog.forCategory(root.activeCategory)

    readonly property var filteredItems: {
        void AquaGamification.ownedIds;
        const src = root.categoryItems;
        const q = String(root.searchQuery ?? "").trim().toLowerCase();
        const tier = root.selectedTier;
        const ownF = root.ownershipFilter;
        const inSeasonOnly = root.onlyInSeason;
        const out = [];
        for (let i = 0; i < src.length; ++i) {
            const it = src[i];
            if (!it)
                continue;
            if (tier !== "all" && it.tier !== tier)
                continue;
            if (inSeasonOnly && !root.isSeasonActive(it.season))
                continue;
            const owned = AquaGamification.isOwned(it.id);
            if (ownF === "owned" && !owned)
                continue;
            if (ownF === "locked" && owned)
                continue;
            if (q.length > 0) {
                const hay = (it.name + " " + it.desc + " " + root.seasonLabel(it.season) + " " + it.tier).toLowerCase();
                if (hay.indexOf(q) < 0)
                    continue;
            }
            out.push(it);
        }
        return out;
    }

    readonly property var selectedItem: {
        const sid = root.selectedId;
        if (sid.length > 0) {
            const found = WardrobeCatalog.byId(sid);
            if (found && found.category === root.activeCategory)
                return found;
        }
        return null;
    }

    readonly property var hoveredItem: root.hoveredId.length > 0 ? WardrobeCatalog.byId(root.hoveredId) : null
    readonly property var tipItem: root.hoveredItem ?? root._lastTipItem
    readonly property var tryOnItem: root.hoveredItem || root.selectedItem

    onHoveredItemChanged: {
        if (root.hoveredItem)
            root._lastTipItem = root.hoveredItem;
    }

    onHoveredIdChanged: {
        cardTooltip.suppressUntilHoverExit = false;
        cardTooltip.anchorRevision += 1;
        cardTooltip.updateAnchor();
    }

    onHoveredCardItemChanged: {
        cardTooltip.anchorRevision += 1;
        cardTooltip.updateAnchor();
    }

    onVisibleChanged: {
        if (!root.visible)
            root.clearCardHover();
    }

    function previewSlotValue(slot): string {
        const cand = root.tryOnItem;
        if (cand && cand.category === slot)
            return cand.id;
        return AquaGamification.equippedForCategory(slot);
    }

    readonly property bool showingTryOnBadge: {
        const cand = root.tryOnItem;
        if (!cand || cand.category === "action")
            return false;
        return cand.id !== AquaGamification.equippedForCategory(cand.category);
    }

    readonly property var habitTrackerRows: [
        {
            icon: "menu_book",
            label: Translation.tr("Flashcards"),
            stat: Number(root.activeTrackers.sr?.todayReviewed ?? 0) + " · " + Number(root.activeTrackers.sr?.streakDays ?? 0) + "d"
        },
        {
            icon: "fitness_center",
            label: Translation.tr("Workouts"),
            stat: Number(root.activeTrackers.exercise?.todayCompleted ?? 0) + " · " + Number(root.activeTrackers.exercise?.streakDays ?? 0) + "d"
        },
        {
            icon: "timer",
            label: Translation.tr("Focus & Weekly"),
            stat: Number(root.activeTrackers.weekly?.focusSessionsToday ?? 0) + " lap"
        },
        {
            icon: "flag",
            label: Translation.tr("Yearly Plans"),
            stat: Number(root.activeTrackers.yearly?.milestonesDone ?? 0) + "/" + Number(root.activeTrackers.yearly?.milestonesTotal ?? 0)
        },
        {
            icon: "check_circle",
            label: Translation.tr("Tasks"),
            stat: Number(root.activeTrackers.todo?.completedToday ?? 0) + "/" + (Number(root.activeTrackers.todo?.doneCount ?? 0) + Number(root.activeTrackers.todo?.openCount ?? 0))
        }
    ]

    function selectCategory(catId): void {
        root.activeCategory = String(catId);
        root.clearCardHover();
        root.selectedId = "";
        grid.positionViewAtBeginning();
    }

    function activateItem(item): void {
        if (!item)
            return;
        root.selectedId = item.id;
        if (item.category === "action") {
            root.previewActionId = item.id;
            root.previewActionSeq = root.previewActionSeq + 1;
        } else if (item.category === "effect") {
            root.previewCelebrateKind = "confetti";
            root.previewCelebrateSeq = root.previewCelebrateSeq + 1;
        }
    }

    function triggerCardAction(item): void {
        if (!item)
            return;
        root.selectedId = item.id;
        const owned = AquaGamification.isOwned(item.id);
        if (!owned) {
            AquaGamification.unlock(item.id);
            return;
        }
        if (item.category === "action") {
            AquaGamification.performAction(item.id);
            return;
        }
        const eq = AquaGamification.equippedForCategory(item.category);
        if (eq === item.id) {
            root.selectedId = "";
            AquaGamification.unequip(item.category);
        } else {
            AquaGamification.equip(item.id);
        }
    }

    Timer {
        id: noticeAutoClearTimer
        interval: 5000
        repeat: false
        onTriggered: AquaGamification.lastNotice = ""
    }

    Connections {
        target: AquaGamification
        function onCelebrationSeqChanged(): void {
            root.previewCelebrateKind = AquaGamification.celebrationKind;
            root.previewCelebrateSeq = root.previewCelebrateSeq + 1;
        }
        function onActionSeqChanged(): void {
            if (AquaGamification.actionId.length > 0) {
                root.previewActionId = AquaGamification.actionId;
                root.previewActionSeq = root.previewActionSeq + 1;
            }
        }
        function onLastNoticeChanged(): void {
            if (AquaGamification.lastNotice.length > 0)
                noticeAutoClearTimer.restart();
            else
                noticeAutoClearTimer.stop();
        }
    }

    implicitHeight: layoutCol.implicitHeight
    focus: true
    Component.onCompleted: {
        if (AquaGamification.lastNotice.length > 0)
            noticeAutoClearTimer.restart();
        if (!root.embeddedMode) {
            Qt.callLater(() => {
                if (!root._destroyed && root.visible && !searchInput.activeFocus)
                    root.forceActiveFocus();
            });
        }
    }
    Keys.onEscapePressed: event => {
        root.closePane();
        event.accepted = true;
    }

    HoverHandler {
        id: wardrobeHover
        blocking: false
    }

    TextMetrics {
        id: inSeasonMetrics
        font.pixelSize: 10
        font.weight: Font.DemiBold
        text: Translation.tr("In season")
    }

    TextMetrics {
        id: habitsMetrics
        font.pixelSize: 10
        font.weight: Font.DemiBold
        text: Translation.tr("Habits")
    }

    ColumnLayout {
        id: layoutCol
        anchors.fill: parent
        spacing: 6

        // ==================== COMPACT HEADER: LIVE 3D TRY-ON + STATS (DETAILS ON HOVER) ====================
        Rectangle {
            id: headerCard
            objectName: "aquaWardrobeHeaderCard"
            Layout.fillWidth: true
            implicitHeight: headerInnerRow.implicitHeight + 12
            Layout.preferredHeight: implicitHeight
            Layout.minimumHeight: implicitHeight
            radius: 11
            color: root.colBoxLayer
            border.width: 1
            border.color: root.colBoxBorder
            clip: true

            RowLayout {
                id: headerInnerRow
                anchors.fill: parent
                anchors.margins: 6
                spacing: root.width < 310 ? 6 : 8

                // Live 3D Try-On Companion Preview (generous top headroom for crowns & tall hats)
                Rectangle {
                    id: previewStage
                    objectName: "aquaWardrobePreviewStage"
                    readonly property real stageW: root.width < 290 ? 60 : 66
                    readonly property real stageH: root.width < 290 ? 64 : 68
                    Layout.preferredWidth: stageW
                    Layout.preferredHeight: stageH
                    Layout.alignment: Qt.AlignVCenter
                    radius: 10
                    color: root.colBoxElevated
                    border.width: 1
                    border.color: root.tryOnItem
                        ? Qt.alpha(root.tierColor(root.tryOnItem.tier), 0.58)
                        : root.colBoxBorder
                    clip: true

                    HoverHandler {
                        id: previewHover
                        blocking: false
                    }

                    WaterDropletBody {
                        id: tryOnPreview
                        objectName: "aquaWardrobePreviewBody"
                        anchors.centerIn: parent
                        anchors.verticalCenterOffset: 6
                        width: 68
                        height: 80
                        scale: root.width < 290 ? 0.50 : 0.55
                        transformOrigin: Item.Center
                        character: root.activeCharacter
                        expression: "happy"
                        motionEnabled: AbyssStyle.motionEnabled && root.visible
                        effectsEnabled: Appearance.effectsEnabled && AbyssRenderPolicy.aquaQuality !== "performance"
                        powerProfile: AbyssRenderPolicy.powerProfile
                        bubblesEnabled: Appearance.effectsEnabled
                        nearbyInteraction: previewHover.hovered || tryOnPreview.hovered
                        renderQuality: AbyssRenderPolicy.aquaQuality
                        translucency: 0.16
                        grounded: true
                        equippedAccessory: root.previewSlotValue("accessory")
                        equippedClothes: root.previewSlotValue("clothes")
                        equippedAura: root.previewSlotValue("aura")
                        equippedEffect: root.previewSlotValue("effect")
                        equippedBehavior: root.previewSlotValue("behavior")
                        celebrationSeq: root.previewCelebrateSeq
                        celebrationKind: root.previewCelebrateKind
                        trickSeq: AquaGamification.trickSeq
                        trickKind: AquaGamification.trickKind
                        actionSeq: root.previewActionSeq
                        actionId: root.previewActionId
                        onPetted: ch => AquaGamification.recordPet(ch)
                    }

                    Rectangle {
                        visible: root.showingTryOnBadge
                        anchors.horizontalCenter: parent.horizontalCenter
                        anchors.bottom: parent.bottom
                        anchors.bottomMargin: 2
                        height: 13
                        width: Math.min(parent.width - 4, previewBadgeText.implicitWidth + 8)
                        radius: 6.5
                        color: ColorUtils.applyAlpha(root.colTooltipSurface, 0.90)
                        border.width: 1
                        border.color: Qt.alpha(root.colAccent, 0.55)
                        StyledText {
                            id: previewBadgeText
                            anchors.centerIn: parent
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            text: Translation.tr("Preview")
                            font.pixelSize: 8
                            font.weight: Font.DemiBold
                            color: root.colAccent
                        }
                    }

                    StyledToolTip {
                        useParentHover: false
                        externalHoverState: previewHover.hovered
                        extraVisibleCondition: previewHover.hovered
                        position: "bottom"
                        text: {
                            const base = root.activeCharacterMeta.name + " · " + Translation.tr("Mastery") + " Lv." + (root.activeMastery?.level ?? 1) + " · " + Translation.tr("Bond") + " " + AquaGamification.bondScore;
                            return root.showingTryOnBadge && root.tryOnItem
                                ? (base + "\n" + Translation.tr("Preview") + ": " + root.tryOnItem.name)
                                : base;
                        }
                    }
                }

                // Right Column: Space-Aware Stat Pills + Habits Hover Popover + Sync + XP Bar
                ColumnLayout {
                    id: headerRightCol
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.alignment: Qt.AlignVCenter
                    spacing: 5

                    readonly property real habitsTextExtra: habitsMetrics.advanceWidth + 11
                    readonly property real baseRowNeed: lvlBadge.implicitWidth + pearlBadge.implicitWidth + 22 + 22 + 12
                    readonly property bool showStreakInline: width >= (baseRowNeed + streakBadge.implicitWidth + 4)
                    readonly property bool showHabitsLabel: width >= (baseRowNeed + (showStreakInline ? streakBadge.implicitWidth + 4 : 0) + habitsTextExtra + 4)

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: 3

                        // Level Pill
                        Rectangle {
                            id: lvlBadge
                            Layout.preferredHeight: 22
                            implicitWidth: lvlBadgeRow.implicitWidth + 10
                            implicitHeight: 22
                            radius: 11
                            color: Qt.alpha(root.colAccent, root.isLightSurface ? 0.14 : 0.16)
                            border.width: 1
                            border.color: Qt.alpha(root.colAccent, 0.36)
                            HoverHandler {
                                id: lvlHover
                                blocking: false
                            }
                            Row {
                                id: lvlBadgeRow
                                anchors.centerIn: parent
                                spacing: 3
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "stars"
                                    iconSize: 13
                                    color: root.colAccent
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: "Lv." + AquaGamification.level
                                    font.pixelSize: Appearance.font.pixelSize.smallest
                                    font.weight: Font.Bold
                                    color: root.colInk
                                }
                            }
                            StyledToolTip {
                                useParentHover: false
                                externalHoverState: lvlHover.hovered
                                extraVisibleCondition: lvlHover.hovered
                                position: "bottom"
                                text: "Lv." + AquaGamification.level + " · " + AquaGamification.xpIntoLevel + "/" + AquaGamification.xpNextLevel + " XP · " + Translation.tr("Mastery") + " Lv." + (root.activeMastery?.level ?? 1) + " · " + Translation.tr("Bond") + " " + AquaGamification.bondScore
                            }
                        }

                        // Pearls Pill (compact k-suffix for 4+ digits; exact amount on hover)
                        Rectangle {
                            id: pearlBadge
                            Layout.preferredHeight: 22
                            implicitWidth: pearlBadgeRow.implicitWidth + 10
                            implicitHeight: 22
                            radius: 11
                            color: root.colBoxSubtle
                            border.width: 1
                            border.color: root.colBoxBorder
                            HoverHandler {
                                id: pearlHover
                                blocking: false
                            }
                            Row {
                                id: pearlBadgeRow
                                anchors.centerIn: parent
                                spacing: 3
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "diamond"
                                    iconSize: 13
                                    color: root.colPearlIcon
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: root.formatCompactCount(AquaGamification.pearls)
                                    font.pixelSize: Appearance.font.pixelSize.smallest
                                    font.weight: Font.DemiBold
                                    color: root.colInk
                                }
                            }
                            StyledToolTip {
                                useParentHover: false
                                externalHoverState: pearlHover.hovered
                                extraVisibleCondition: pearlHover.hovered
                                position: "bottom"
                                text: AquaGamification.pearls + " " + Translation.tr("Ocean Pearls")
                            }
                        }

                        // Streak Pill (auto-folds into Habits hover popover on ultra-narrow widths)
                        Rectangle {
                            id: streakBadge
                            visible: headerRightCol.showStreakInline
                            Layout.preferredHeight: 22
                            implicitWidth: streakBadgeRow.implicitWidth + 10
                            implicitHeight: 22
                            radius: 11
                            color: root.colBoxSubtle
                            border.width: 1
                            border.color: root.colBoxBorder
                            HoverHandler {
                                id: streakHover
                                blocking: false
                            }
                            Row {
                                id: streakBadgeRow
                                anchors.centerIn: parent
                                spacing: 3
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "bolt"
                                    iconSize: 13
                                    color: root.colStreakIcon
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: AquaGamification.streakDays + "d"
                                    font.pixelSize: Appearance.font.pixelSize.smallest
                                    font.weight: Font.DemiBold
                                    color: root.colInk
                                }
                            }
                            StyledToolTip {
                                useParentHover: false
                                externalHoverState: streakHover.hovered
                                extraVisibleCondition: streakHover.hovered
                                position: "bottom"
                                text: Translation.tr("Habit Streak") + ": " + AquaGamification.streakDays + "d"
                            }
                        }

                        Item {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                        }

                        // Habits Breakdown Hover Pill (hides the 5 tracker chips behind hover)
                        Rectangle {
                            id: habitsBadge
                            objectName: "aquaWardrobeHabitsBadge"
                            Layout.preferredHeight: 22
                            implicitWidth: headerRightCol.showHabitsLabel ? (habitsBadgeRow.implicitWidth + 12) : 22
                            implicitHeight: 22
                            radius: 11
                            color: habitsHover.hovered ? Qt.alpha(root.colAccent, 0.16) : root.colBoxSubtle
                            border.width: 1
                            border.color: habitsHover.hovered ? Qt.alpha(root.colAccent, 0.44) : root.colBoxBorder

                            HoverHandler {
                                id: habitsHover
                                blocking: false
                            }

                            Row {
                                id: habitsBadgeRow
                                anchors.centerIn: parent
                                spacing: 3
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "insights"
                                    iconSize: 13
                                    color: root.colAccent
                                }
                                StyledText {
                                    visible: headerRightCol.showHabitsLabel
                                    anchors.verticalCenter: parent.verticalCenter
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: Translation.tr("Habits")
                                    font.pixelSize: 10
                                    font.weight: Font.DemiBold
                                    color: root.colInk
                                }
                            }

                            PopupToolTip {
                                id: habitsTooltip
                                objectName: "aquaWardrobeHabitsTooltip"
                                text: Translation.tr("Habits")
                                useParentHover: false
                                externalHoverState: habitsHover.hovered
                                extraVisibleCondition: habitsHover.hovered
                                anchorEdges: Edges.Bottom
                                anchorGravity: Edges.Bottom
                                delay: 60
                                horizontalPadding: 0
                                verticalPadding: 0
                                horizontalMargin: 4
                                verticalMargin: 4

                                contentItem: Item {
                                    id: habitsTipRoot
                                    anchors.centerIn: parent
                                    property bool shown: false
                                    implicitWidth: habitsTipBg.implicitWidth
                                    implicitHeight: habitsTipBg.implicitHeight
                                    opacity: shown ? 1 : 0
                                    scale: shown ? 1 : 0.94

                                    Behavior on opacity {
                                        enabled: Appearance.animationsEnabled
                                        NumberAnimation {
                                            duration: Appearance.animation.elementMoveFast.duration
                                            easing.type: Easing.OutCubic
                                        }
                                    }
                                    Behavior on scale {
                                        enabled: Appearance.animationsEnabled
                                        NumberAnimation {
                                            duration: Appearance.animation.elementMoveFast.duration
                                            easing.type: Easing.OutCubic
                                        }
                                    }

                                    Rectangle {
                                        id: habitsTipBg
                                        width: Math.min(238, Math.max(196, root.width - 16))
                                        implicitWidth: width
                                        implicitHeight: habitsTipCol.implicitHeight + 16
                                        height: implicitHeight
                                        radius: 10
                                        color: root.colTooltipSurface
                                        border.width: 1
                                        border.color: Qt.alpha(root.colAccent, 0.42)

                                        ColumnLayout {
                                            id: habitsTipCol
                                            anchors.left: parent.left
                                            anchors.right: parent.right
                                            anchors.top: parent.top
                                            anchors.margins: 8
                                            spacing: 5

                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: 6
                                                StyledText {
                                                    text: Translation.tr("Habits")
                                                    font.pixelSize: 11
                                                    font.weight: Font.Bold
                                                    color: root.colTooltipText
                                                }
                                                Item {
                                                    Layout.fillWidth: true
                                                }
                                                StyledText {
                                                    text: AquaGamification.streakDays + "d · " + Translation.tr("Bond") + " " + AquaGamification.bondScore + " · " + Translation.tr("Mastery") + " Lv." + (root.activeMastery?.level ?? 1)
                                                    font.pixelSize: 9
                                                    font.weight: Font.DemiBold
                                                    color: root.colAccent
                                                }
                                            }

                                            Rectangle {
                                                Layout.fillWidth: true
                                                height: 1
                                                color: root.colTooltipDivider
                                            }

                                            Repeater {
                                                model: root.habitTrackerRows
                                                RowLayout {
                                                    id: trackerRowItem
                                                    required property var modelData
                                                    Layout.fillWidth: true
                                                    spacing: 6
                                                    MaterialSymbol {
                                                        text: trackerRowItem.modelData.icon
                                                        iconSize: 12
                                                        color: root.colAccent
                                                    }
                                                    StyledText {
                                                        Layout.fillWidth: true
                                                        Layout.minimumWidth: 0
                                                        elide: Text.ElideRight
                                                        text: trackerRowItem.modelData.label
                                                        font.pixelSize: 10
                                                        color: root.colTooltipText
                                                    }
                                                    StyledText {
                                                        text: trackerRowItem.modelData.stat
                                                        font.pixelSize: 10
                                                        font.weight: Font.DemiBold
                                                        color: root.colTooltipMuted
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        // Sync Habits Icon Button (dead-centered)
                        RippleButton {
                            id: syncHabitsBtn
                            objectName: "aquaWardrobeSyncBtn"
                            Layout.preferredWidth: 22
                            Layout.preferredHeight: 22
                            implicitWidth: 22
                            implicitHeight: 22
                            buttonRadius: 11
                            focusPolicy: Qt.NoFocus
                            colBackground: root.colBoxElevated
                            colBackgroundHover: Qt.alpha(root.colAccent, 0.20)
                            onClicked: AquaGamification.syncTrackers(true)
                            StyledToolTip {
                                extraVisibleCondition: syncHabitsBtn.buttonHovered
                                position: "bottom"
                                text: Translation.tr("Sync Habits")
                            }
                            contentItem: Item {
                                MaterialSymbol {
                                    anchors.centerIn: parent
                                    text: "sync"
                                    iconSize: 13
                                    color: root.colAccent
                                }
                            }
                        }
                    }

                    // XP Progress Bar (full XP / Bond / Mastery details on hover)
                    Item {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 8
                        implicitHeight: 8

                        HoverHandler {
                            id: xpBarHover
                            blocking: false
                        }

                        Rectangle {
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            height: 6
                            radius: 3
                            color: Qt.alpha(root.colInk, 0.12)
                            Rectangle {
                                anchors.left: parent.left
                                anchors.top: parent.top
                                anchors.bottom: parent.bottom
                                width: Math.max(parent.height, Math.round(parent.width * AquaGamification.xpProgress))
                                radius: 3
                                color: root.colAccent
                                Behavior on width {
                                    enabled: AbyssStyle.motionEnabled && root.visible
                                    NumberAnimation {
                                        duration: 220
                                        easing.type: Easing.OutCubic
                                    }
                                }
                            }
                        }

                        StyledToolTip {
                            useParentHover: false
                            externalHoverState: xpBarHover.hovered
                            extraVisibleCondition: xpBarHover.hovered
                            position: "bottom"
                            text: AquaGamification.xpIntoLevel + "/" + AquaGamification.xpNextLevel + " XP · " + Translation.tr("Bond") + " " + AquaGamification.bondScore + " · " + Translation.tr("Mastery") + " Lv." + (root.activeMastery?.level ?? 1)
                        }
                    }

                    // Minimal Single-Line Caption (overflow-safe)
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: 6
                        StyledText {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            elide: Text.ElideRight
                            text: root.hoveredItem
                                ? root.hoveredItem.name
                                : (AquaGamification.xpIntoLevel + "/" + AquaGamification.xpNextLevel + " XP")
                            font.pixelSize: 10
                            font.weight: root.hoveredItem ? Font.DemiBold : Font.Normal
                            color: root.hoveredItem ? root.tierColor(root.hoveredItem.tier) : root.colMutedInk
                        }
                        StyledText {
                            Layout.maximumWidth: Math.max(48, Math.floor(headerRightCol.width * 0.48))
                            elide: Text.ElideRight
                            text: root.hoveredItem
                                ? root.tierLabel(root.hoveredItem.tier)
                                : (Translation.tr("Mastery") + " Lv." + (root.activeMastery?.level ?? 1))
                            font.pixelSize: 10
                            font.weight: Font.DemiBold
                            color: root.hoveredItem ? root.tierColor(root.hoveredItem.tier) : root.colAccent
                        }
                    }
                }
            }
        }

        // ==================== 6 CATEGORY TABS (CENTERED ICON + LABEL) ====================
        Item {
            id: categoryGrid
            Layout.fillWidth: true
            readonly property int cols: root.width >= 500 ? 6 : 3
            readonly property int gap: 4
            readonly property int cellW: Math.max(48, Math.floor((width - (cols - 1) * gap) / cols))
            readonly property int gridH: Math.ceil(6 / cols) * 24 + (Math.ceil(6 / cols) - 1) * gap
            implicitHeight: gridH
            Layout.preferredHeight: gridH
            Layout.minimumHeight: gridH

            Repeater {
                model: WardrobeCatalog.categories
                RippleButton {
                    id: catBtn
                    required property var modelData
                    required property int index
                    objectName: "aquaWardrobeCat-" + modelData.id
                    x: (index % categoryGrid.cols) * (categoryGrid.cellW + categoryGrid.gap)
                    y: Math.floor(index / categoryGrid.cols) * (24 + categoryGrid.gap)
                    width: categoryGrid.cellW
                    height: 24
                    implicitWidth: categoryGrid.cellW
                    implicitHeight: 24
                    buttonRadius: 9
                    focusPolicy: Qt.NoFocus
                    toggled: root.activeCategory === modelData.id
                    colBackground: root.colBoxLayer
                    colBackgroundHover: Qt.alpha(root.colAccent, 0.14)
                    colBackgroundToggled: Qt.alpha(root.colAccent, root.isLightSurface ? 0.20 : 0.24)
                    colBackgroundToggledHover: Qt.alpha(root.colAccent, 0.28)
                    onClicked: root.selectCategory(modelData.id)

                    StyledToolTip {
                        extraVisibleCondition: catBtn.buttonHovered
                        position: "bottom"
                        text: Translation.tr(catBtn.modelData.label) + " (" + root.ownedCountInCategory(catBtn.modelData.id) + "/" + WardrobeCatalog.forCategory(catBtn.modelData.id).length + ")"
                    }

                    contentItem: Item {
                        clip: true
                        RowLayout {
                            anchors.centerIn: parent
                            width: Math.min(implicitWidth, Math.max(0, parent.width - 10))
                            spacing: 4
                            MaterialSymbol {
                                Layout.alignment: Qt.AlignVCenter
                                text: catBtn.modelData.icon
                                iconSize: 13
                                color: catBtn.toggled ? root.colAccent : root.colMutedInk
                            }
                            StyledText {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.alignment: Qt.AlignVCenter
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                                text: Translation.tr(catBtn.modelData.label)
                                elide: Text.ElideRight
                                font.pixelSize: 11
                                font.weight: catBtn.toggled ? Font.DemiBold : Font.Normal
                                color: catBtn.toggled ? root.colInk : root.colMutedInk
                            }
                        }
                    }
                }
            }
        }

        // ==================== FILTER ROW 1: SEARCH + OWNERSHIP SEGMENTED PILL ====================
        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: 26
            Layout.minimumHeight: 26
            spacing: 4

            Rectangle {
                Layout.fillWidth: true
                Layout.minimumWidth: 68
                Layout.preferredHeight: 26
                radius: 8
                color: root.colBoxLayer
                border.width: 1
                border.color: searchInput.activeFocus ? Qt.alpha(root.colAccent, 0.55) : root.colBoxBorder
                TapHandler {
                    onTapped: searchInput.forceActiveFocus()
                }
                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 7
                    anchors.rightMargin: 5
                    spacing: 4
                    MaterialSymbol {
                        Layout.alignment: Qt.AlignVCenter
                        text: "search"
                        iconSize: 13
                        color: root.colMutedInk
                    }
                    TextInput {
                        id: searchInput
                        objectName: "aquaWardrobeSearch"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.fillHeight: true
                        verticalAlignment: TextInput.AlignVCenter
                        color: root.colInk
                        font.pixelSize: Appearance.font.pixelSize.smallest
                        selectByMouse: true
                        clip: true
                        onTextChanged: root.searchQuery = text
                        Keys.onEscapePressed: event => {
                            if (text.length > 0) {
                                text = "";
                                event.accepted = true;
                            } else {
                                root.closePane();
                                event.accepted = true;
                            }
                        }
                        StyledText {
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            visible: searchInput.text.length === 0 && !searchInput.preeditText
                            elide: Text.ElideRight
                            text: Translation.tr("Search wardrobe...")
                            font.pixelSize: Appearance.font.pixelSize.smallest
                            color: root.colMutedInk
                        }
                    }
                    RippleButton {
                        id: searchClearBtn
                        objectName: "aquaWardrobeSearchClearBtn"
                        visible: searchInput.text.length > 0
                        Layout.preferredWidth: 16
                        Layout.preferredHeight: 16
                        implicitWidth: 16
                        implicitHeight: 16
                        buttonRadius: 8
                        focusPolicy: Qt.NoFocus
                        onClicked: searchInput.text = ""
                        contentItem: Item {
                            MaterialSymbol {
                                anchors.centerIn: parent
                                text: "close"
                                iconSize: 11
                                color: root.colMutedInk
                            }
                        }
                    }
                }
            }

            Rectangle {
                Layout.preferredHeight: 26
                implicitWidth: ownFilterRow.implicitWidth + 4
                implicitHeight: 26
                radius: 8
                color: root.colBoxLayer
                border.width: 1
                border.color: root.colBoxBorder
                Row {
                    id: ownFilterRow
                    anchors.centerIn: parent
                    spacing: 2
                    Repeater {
                        model: [
                            { id: "all", label: Translation.tr("All") },
                            { id: "owned", label: Translation.tr("Owned") },
                            { id: "locked", label: Translation.tr("Locked") }
                        ]
                        RippleButton {
                            id: ownChip
                            required property var modelData
                            objectName: "aquaWardrobeOwn-" + modelData.id
                            height: 22
                            implicitWidth: ownChipLbl.implicitWidth + 14
                            implicitHeight: 22
                            buttonRadius: 6
                            focusPolicy: Qt.NoFocus
                            toggled: root.ownershipFilter === modelData.id
                            colBackground: "transparent"
                            colBackgroundHover: Qt.alpha(root.colAccent, 0.12)
                            colBackgroundToggled: Qt.alpha(root.colAccent, root.isLightSurface ? 0.20 : 0.24)
                            colBackgroundToggledHover: Qt.alpha(root.colAccent, root.isLightSurface ? 0.28 : 0.32)
                            onClicked: root.ownershipFilter = modelData.id
                            contentItem: Item {
                                StyledText {
                                    id: ownChipLbl
                                    anchors.centerIn: parent
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: ownChip.modelData.label
                                    font.pixelSize: 10
                                    font.weight: ownChip.toggled ? Font.DemiBold : Font.Normal
                                    color: ownChip.toggled ? root.colInk : root.colMutedInk
                                }
                            }
                        }
                    }
                }
            }
        }

        // ==================== FILTER ROW 2: COMPACT RARITY DOTS (HOVER FOR INFO) + SPACE-AWARE IN SEASON ====================
        RowLayout {
            id: tierFilterBar
            Layout.fillWidth: true
            Layout.preferredHeight: 22
            Layout.minimumHeight: 22
            spacing: 4

            readonly property real inSeasonFullWidth: Math.ceil(inSeasonMetrics.advanceWidth) + 28
            readonly property bool showInSeasonText: width >= (tierRow.implicitWidth + inSeasonFullWidth + 8)

            Row {
                id: tierRow
                Layout.alignment: Qt.AlignVCenter
                spacing: 3

                RippleButton {
                    id: tierAllBtn
                    objectName: "aquaWardrobeTier-all"
                    height: 20
                    implicitWidth: tierAllLbl.implicitWidth + 12
                    implicitHeight: 20
                    buttonRadius: 10
                    focusPolicy: Qt.NoFocus
                    toggled: root.selectedTier === "all"
                    colBackground: root.colBoxLayer
                    colBackgroundHover: Qt.alpha(root.colAccent, 0.12)
                    colBackgroundToggled: Qt.alpha(root.colAccent, root.isLightSurface ? 0.20 : 0.24)
                    colBackgroundToggledHover: Qt.alpha(root.colAccent, root.isLightSurface ? 0.28 : 0.32)
                    onClicked: root.selectedTier = "all"
                    contentItem: Item {
                        StyledText {
                            id: tierAllLbl
                            anchors.centerIn: parent
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            text: Translation.tr("All")
                            font.pixelSize: 10
                            font.weight: tierAllBtn.toggled ? Font.DemiBold : Font.Normal
                            color: tierAllBtn.toggled ? root.colInk : root.colMutedInk
                        }
                    }
                }

                Repeater {
                    model: WardrobeCatalog.tiers
                    RippleButton {
                        id: tierChip
                        required property var modelData
                        objectName: "aquaWardrobeTier-" + modelData.id
                        readonly property color dotColor: root.tierColor(modelData.id)
                        height: 20
                        implicitWidth: toggled ? (tierChipRow.implicitWidth + 12) : 20
                        implicitHeight: 20
                        buttonRadius: 10
                        focusPolicy: Qt.NoFocus
                        toggled: root.selectedTier === modelData.id
                        colBackground: Qt.alpha(dotColor, root.isLightSurface ? 0.14 : 0.10)
                        colBackgroundHover: Qt.alpha(dotColor, 0.24)
                        colBackgroundToggled: Qt.alpha(dotColor, root.isLightSurface ? 0.24 : 0.28)
                        colBackgroundToggledHover: Qt.alpha(dotColor, root.isLightSurface ? 0.32 : 0.36)
                        onClicked: root.selectedTier = (root.selectedTier === modelData.id ? "all" : modelData.id)

                        StyledToolTip {
                            extraVisibleCondition: tierChip.buttonHovered
                            position: "bottom"
                            text: Translation.tr(tierChip.modelData.label)
                                + (tierChip.modelData.tagline ? (" — " + Translation.tr(tierChip.modelData.tagline)) : "")
                                + " · Lv." + tierChip.modelData.minLevel + "+ · " + tierChip.modelData.priceMin + "–" + tierChip.modelData.priceMax + "p"
                        }

                        contentItem: Item {
                            Row {
                                id: tierChipRow
                                anchors.centerIn: parent
                                spacing: 4
                                Rectangle {
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 7
                                    height: 7
                                    radius: 3.5
                                    color: tierChip.dotColor
                                }
                                StyledText {
                                    visible: tierChip.toggled
                                    anchors.verticalCenter: parent.verticalCenter
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: Translation.tr(tierChip.modelData.label)
                                    font.pixelSize: 10
                                    font.weight: Font.DemiBold
                                    color: root.colInk
                                }
                            }
                        }
                    }
                }
            }

            Item {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
            }

            RippleButton {
                id: inSeasonBtn
                objectName: "aquaWardrobeInSeasonBtn"
                Layout.preferredHeight: 20
                Layout.alignment: Qt.AlignVCenter
                implicitWidth: tierFilterBar.showInSeasonText ? (inSeasonRow.implicitWidth + 12) : 22
                implicitHeight: 20
                buttonRadius: 10
                focusPolicy: Qt.NoFocus
                toggled: root.onlyInSeason
                colBackground: root.colBoxLayer
                colBackgroundHover: Qt.alpha(root.colAccent, 0.14)
                colBackgroundToggled: Qt.alpha(root.colAccent, root.isLightSurface ? 0.20 : 0.24)
                colBackgroundToggledHover: Qt.alpha(root.colAccent, root.isLightSurface ? 0.28 : 0.32)
                onClicked: root.onlyInSeason = !root.onlyInSeason
                StyledToolTip {
                    extraVisibleCondition: inSeasonBtn.buttonHovered
                    position: "bottom"
                    text: Translation.tr("In season")
                }
                contentItem: Item {
                    Row {
                        id: inSeasonRow
                        anchors.centerIn: parent
                        spacing: 3
                        MaterialSymbol {
                            anchors.verticalCenter: parent.verticalCenter
                            text: "local_florist"
                            iconSize: 12
                            color: inSeasonBtn.toggled ? root.colAccent : root.colMutedInk
                        }
                        StyledText {
                            visible: tierFilterBar.showInSeasonText
                            anchors.verticalCenter: parent.verticalCenter
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            text: Translation.tr("In season")
                            font.pixelSize: 10
                            font.weight: inSeasonBtn.toggled ? Font.DemiBold : Font.Normal
                            color: inSeasonBtn.toggled ? root.colInk : root.colMutedInk
                        }
                    }
                }
            }
        }

        // ==================== TIER PERKS BANNER (WHEN FILTERED BY A SPECIFIC TIER) ====================
        Rectangle {
            id: tierPerkBanner
            objectName: "aquaWardrobeTierPerkBanner"
            visible: root.selectedTier !== "all"
            Layout.fillWidth: true
            implicitHeight: visible ? (tierPerkBannerRow.implicitHeight + 10) : 0
            Layout.preferredHeight: implicitHeight
            radius: 8
            readonly property color activeTierColor: root.tierColor(root.selectedTier)
            color: Qt.alpha(activeTierColor, root.isLightSurface ? 0.11 : 0.12)
            border.width: 1
            border.color: Qt.alpha(activeTierColor, 0.34)

            RowLayout {
                id: tierPerkBannerRow
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: 8
                anchors.rightMargin: 8
                spacing: 6

                MaterialSymbol {
                    Layout.alignment: Qt.AlignVCenter
                    text: root.tierPerkIcon(root.selectedTier)
                    iconSize: 14
                    color: tierPerkBanner.activeTierColor
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 1
                    StyledText {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: root.tierLabel(root.selectedTier) + " · " + root.tierTagline(root.selectedTier)
                        elide: Text.ElideRight
                        font.pixelSize: 10
                        font.weight: Font.Bold
                        color: root.colInk
                    }
                    StyledText {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: root.tierPerksSummary(root.selectedTier)
                        wrapMode: Text.WordWrap
                        font.pixelSize: 9
                        color: root.colMutedInk
                    }
                }
            }
        }

        // ==================== SCROLLING GRID WITH INTEGRATED EQUIP/UNLOCK/PERFORM & SHARED HOVER CARD ====================
        Item {
            id: gridContainer
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 120

            HoverHandler {
                id: gridHover
                blocking: false
                onHoveredChanged: {
                    if (!hovered)
                        root.clearCardHover();
                }
            }

            Timer {
                id: scrollSuppressTimer
                interval: 180
                repeat: false
            }

            GridView {
                id: grid
                objectName: "aquaWardrobeGrid"
                anchors.fill: parent
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                cacheBuffer: 420
                readonly property int columnCount: width >= 370 ? 3 : 2
                cellWidth: Math.floor(width / columnCount)
                cellHeight: 88
                model: root.filteredItems
                onContentYChanged: {
                    scrollSuppressTimer.restart();
                    root.clearCardHover();
                }
                onMovingChanged: {
                    if (moving) {
                        scrollSuppressTimer.restart();
                        root.clearCardHover();
                    }
                }
                ScrollBar.vertical: ScrollBar {
                    policy: ScrollBar.AsNeeded
                }

                delegate: Item {
                    id: cardWrap
                    required property var modelData
                    required property int index
                    width: grid.cellWidth
                    height: grid.cellHeight

                    readonly property bool owned: {
                        void AquaGamification.ownedIds;
                        return AquaGamification.isOwned(modelData.id);
                    }
                    readonly property bool equipped: modelData.category !== "action"
                        && AquaGamification.equippedForCategory(modelData.category) === modelData.id
                    readonly property var canUnlockInfo: {
                        void AquaGamification.ownedIds;
                        void AquaGamification.level;
                        void AquaGamification.pearls;
                        return AquaGamification.canUnlock(modelData.id);
                    }
                    readonly property bool selected: root.selectedId === modelData.id
                    readonly property bool seasonOk: root.isSeasonActive(modelData.season)
                    readonly property color tColor: root.tierColor(modelData.tier)
                    readonly property bool isHovered: cardHover.hovered && gridHover.hovered && !scrollSuppressTimer.running
                    readonly property bool cardPressed: cardActionBtn.down || cardBgMouse.pressed

                    onIsHoveredChanged: {
                        if (isHovered) {
                            root.hoveredId = cardWrap.modelData.id;
                            root.hoveredCardItem = card;
                            root.hoveredCardPressed = cardWrap.cardPressed;
                        } else if (root.hoveredId === cardWrap.modelData.id) {
                            root.clearCardHover();
                        }
                    }

                    onCardPressedChanged: {
                        if (root.hoveredId === cardWrap.modelData.id)
                            root.hoveredCardPressed = cardWrap.cardPressed;
                    }

                    Component.onDestruction: {
                        if (root.hoveredId === cardWrap.modelData.id)
                            root.clearCardHover();
                    }

                    Rectangle {
                        id: card
                        objectName: "aquaWardrobeCard-" + cardWrap.modelData.id
                        anchors.fill: parent
                        anchors.margins: 2.5
                        radius: 9
                        color: cardWrap.equipped
                            ? Qt.alpha(root.colAccent, root.isLightSurface ? 0.14 : 0.13)
                            : (cardWrap.isHovered || cardWrap.selected
                                ? Qt.alpha(cardWrap.tColor, root.isLightSurface ? 0.13 : 0.14)
                                : root.colBoxLayer)
                        border.width: (cardWrap.equipped || cardWrap.isHovered || cardWrap.selected) ? 1.5 : 1
                        border.color: cardWrap.equipped
                            ? root.colAccent
                            : (cardWrap.isHovered || cardWrap.selected
                                ? cardWrap.tColor
                                : Qt.alpha(cardWrap.tColor, cardWrap.owned ? 0.36 : 0.18))

                        HoverHandler {
                            id: cardHover
                            blocking: false
                        }

                        MouseArea {
                            id: cardBgMouse
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.activateItem(cardWrap.modelData)
                        }

                        ColumnLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 6
                            anchors.rightMargin: 6
                            anchors.topMargin: 5
                            anchors.bottomMargin: 5
                            spacing: 3

                            // Top micro header: rarity-colored icon + optional season icon + non-redundant owned badge
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 4
                                MaterialSymbol {
                                    Layout.alignment: Qt.AlignVCenter
                                    text: cardWrap.modelData.icon
                                    iconSize: 15
                                    color: cardWrap.tColor
                                }
                                MaterialSymbol {
                                    visible: cardWrap.modelData.season !== "all"
                                    Layout.alignment: Qt.AlignVCenter
                                    text: root.seasonIcon(cardWrap.modelData.season)
                                    iconSize: 11
                                    opacity: cardWrap.seasonOk ? 0.95 : 0.50
                                    color: root.seasonColor(cardWrap.modelData.season)
                                }
                                Item {
                                    Layout.fillWidth: true
                                }
                                MaterialSymbol {
                                    visible: root.tierRank(cardWrap.modelData.tier) >= 5
                                    Layout.alignment: Qt.AlignVCenter
                                    text: root.tierPerkIcon(cardWrap.modelData.tier)
                                    iconSize: 11
                                    color: cardWrap.tColor
                                }
                                MaterialSymbol {
                                    visible: cardWrap.owned && !cardWrap.equipped
                                    Layout.alignment: Qt.AlignVCenter
                                    text: "verified"
                                    iconSize: 12
                                    color: root.colSuccess
                                }
                            }

                            // Clean item title (full name, tier, season & description shown on hover)
                            StyledText {
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                text: cardWrap.modelData.name
                                textFormat: Text.PlainText
                                wrapMode: Text.WordWrap
                                maximumLineCount: 2
                                elide: Text.ElideRight
                                verticalAlignment: Text.AlignVCenter
                                font.pixelSize: 11
                                font.weight: Font.DemiBold
                                color: root.colInk
                            }

                            // Integrated Action Pill Button: Equip | Equipped/Unequip | Perform | Unlock | Locked
                            RippleButton {
                                id: cardActionBtn
                                objectName: "aquaWardrobeCardAction-" + cardWrap.modelData.id
                                Layout.fillWidth: true
                                Layout.preferredHeight: 22
                                implicitHeight: 22
                                buttonRadius: 7
                                focusPolicy: Qt.NoFocus

                                readonly property bool isActionCat: cardWrap.modelData.category === "action"
                                readonly property bool canUnlockNow: !cardWrap.owned && cardWrap.canUnlockInfo.ok
                                readonly property bool isUnequipHover: cardWrap.owned && cardWrap.equipped && cardActionBtn.buttonHovered
                                readonly property bool usePrimaryFill: cardWrap.isHovered && ((cardWrap.owned && !cardWrap.equipped) || canUnlockNow)

                                readonly property string actionIcon: {
                                    if (cardWrap.owned) {
                                        if (isActionCat)
                                            return "play_arrow";
                                        if (cardWrap.equipped)
                                            return cardActionBtn.buttonHovered ? "close" : "check";
                                        return "check";
                                    }
                                    if (canUnlockNow)
                                        return "lock_open";
                                    if (cardWrap.canUnlockInfo.reason === "season")
                                        return "event_busy";
                                    if (cardWrap.canUnlockInfo.reason === "pearls")
                                        return "diamond";
                                    return "lock";
                                }

                                readonly property string actionLabel: {
                                    if (cardWrap.owned) {
                                        if (isActionCat)
                                            return Translation.tr("Perform");
                                        if (cardWrap.equipped)
                                            return cardActionBtn.buttonHovered ? Translation.tr("Unequip") : Translation.tr("Equipped");
                                        return Translation.tr("Equip");
                                    }
                                    if (canUnlockNow)
                                        return Translation.tr("Unlock") + " · " + cardWrap.modelData.price + "p";
                                    if (cardWrap.canUnlockInfo.reason === "season")
                                        return root.seasonLabel(cardWrap.modelData.season);
                                    if (cardWrap.canUnlockInfo.reason === "pearls")
                                        return cardWrap.modelData.price + "p";
                                    return "Lv." + cardWrap.modelData.level + " · " + cardWrap.modelData.price + "p";
                                }

                                readonly property color fgIconColor: {
                                    if (usePrimaryFill)
                                        return root.colAccentFg;
                                    if (isUnequipHover)
                                        return root.colErrorInk;
                                    if (cardWrap.owned || canUnlockNow)
                                        return root.colAccent;
                                    return cardActionBtn.buttonHovered ? root.colErrorInk : root.colMutedInk;
                                }

                                readonly property color fgTextColor: {
                                    if (usePrimaryFill)
                                        return root.colAccentFg;
                                    if (isUnequipHover)
                                        return root.colErrorInk;
                                    if (cardWrap.owned || canUnlockNow)
                                        return root.colInk;
                                    return cardActionBtn.buttonHovered ? root.colErrorInk : root.colMutedInk;
                                }

                                colBackground: {
                                    if (usePrimaryFill)
                                        return root.colAccent;
                                    if (cardWrap.owned && cardWrap.equipped)
                                        return Qt.alpha(root.colAccent, root.isLightSurface ? 0.20 : 0.22);
                                    if (cardWrap.owned)
                                        return Qt.alpha(root.colAccent, root.isLightSurface ? 0.12 : 0.13);
                                    if (canUnlockNow)
                                        return Qt.alpha(root.colAccent, root.isLightSurface ? 0.15 : 0.16);
                                    return Qt.alpha(root.colInk, root.isLightSurface ? 0.06 : 0.05);
                                }
                                colBackgroundHover: {
                                    if (usePrimaryFill || (cardWrap.owned && !cardWrap.equipped) || canUnlockNow)
                                        return root.isLightSurface ? Qt.darker(root.colAccent, 1.08) : Qt.lighter(root.colAccent, 1.08);
                                    if (cardWrap.owned && cardWrap.equipped)
                                        return Qt.alpha(Appearance.colors.colError, 0.20);
                                    return Qt.alpha(Appearance.colors.colError, 0.15);
                                }

                                onClicked: root.triggerCardAction(cardWrap.modelData)

                                contentItem: Item {
                                    clip: true
                                    RowLayout {
                                        anchors.centerIn: parent
                                        width: Math.min(implicitWidth, Math.max(0, parent.width - 8))
                                        spacing: 3
                                        MaterialSymbol {
                                            Layout.alignment: Qt.AlignVCenter
                                            text: cardActionBtn.actionIcon
                                            iconSize: 12
                                            color: cardActionBtn.fgIconColor
                                        }
                                        StyledText {
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            Layout.alignment: Qt.AlignVCenter
                                            horizontalAlignment: Text.AlignHCenter
                                            verticalAlignment: Text.AlignVCenter
                                            text: cardActionBtn.actionLabel
                                            elide: Text.ElideRight
                                            font.pixelSize: 10
                                            font.weight: (cardWrap.owned || cardActionBtn.canUnlockNow) ? Font.DemiBold : Font.Normal
                                            color: cardActionBtn.fgTextColor
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // Viewport-clamped shared anchor for the single rich Item Hover Card
            Item {
                id: hoveredCardAnchor
                objectName: "aquaWardrobeHoveredCardAnchor"
                readonly property var mappedRect: {
                    void grid.contentY;
                    void cardTooltip.anchorRevision;
                    const item = root.hoveredCardItem;
                    if (!item || !item.visible)
                        return ({ x: 0, y: 0, w: 0, h: 0 });
                    const pt = item.mapToItem(gridContainer, 0, 0);
                    const topY = Math.max(0, pt.y);
                    const botY = Math.min(gridContainer.height, pt.y + item.height);
                    const leftX = Math.max(0, pt.x);
                    const rightX = Math.min(gridContainer.width, pt.x + item.width);
                    return ({
                        x: leftX,
                        y: topY,
                        w: Math.max(0, rightX - leftX),
                        h: Math.max(0, botY - topY)
                    });
                }
                x: mappedRect.x
                y: mappedRect.y
                width: mappedRect.w
                height: mappedRect.h

                readonly property bool placeBelow: y < 96 && (gridContainer.height - (y + height)) >= 100
                readonly property bool cardHoveredVisible: Boolean(!scrollSuppressTimer.running && root.hoveredItem && root.hoveredCardItem && root.hoveredCardItem.visible && gridHover.hovered && width > 8 && height > 8)

                PopupToolTip {
                    id: cardTooltip
                    objectName: "aquaWardrobeCardTooltip"
                    text: root.tipItem ? String(root.tipItem.name ?? "") : ""
                    useParentHover: false
                    externalHoverState: hoveredCardAnchor.cardHoveredVisible
                    extraVisibleCondition: hoveredCardAnchor.cardHoveredVisible
                    externalPressedState: root.hoveredCardPressed
                    anchorEdges: hoveredCardAnchor.placeBelow ? Edges.Bottom : Edges.Top
                    anchorGravity: hoveredCardAnchor.placeBelow ? Edges.Bottom : Edges.Top
                    delay: 140
                    horizontalPadding: 0
                    verticalPadding: 0
                    horizontalMargin: 4
                    verticalMargin: 4

                    contentItem: Item {
                        id: cardTipRoot
                        anchors.centerIn: parent
                        property bool shown: false
                        readonly property var itemData: root.tipItem
                        readonly property bool itemOwned: {
                            void AquaGamification.ownedIds;
                            return itemData ? AquaGamification.isOwned(itemData.id) : false;
                        }
                        readonly property bool itemEquipped: Boolean(itemData && itemData.category !== "action"
                            && AquaGamification.equippedForCategory(itemData.category) === itemData.id)
                        readonly property var itemUnlockInfo: {
                            void AquaGamification.ownedIds;
                            void AquaGamification.level;
                            void AquaGamification.pearls;
                            return itemData ? AquaGamification.canUnlock(itemData.id) : ({ ok: false, reason: "", message: "" });
                        }
                        readonly property bool itemSeasonOk: itemData ? root.isSeasonActive(itemData.season) : true
                        readonly property color itemTierColor: itemData ? root.tierColor(itemData.tier) : root.colAccent

                        implicitWidth: cardTipBg.implicitWidth
                        implicitHeight: cardTipBg.implicitHeight
                        opacity: shown ? 1 : 0
                        scale: shown ? 1 : 0.94

                        Behavior on opacity {
                            enabled: Appearance.animationsEnabled
                            NumberAnimation {
                                duration: Appearance.animation.elementMoveFast.duration
                                easing.type: Easing.OutCubic
                            }
                        }
                        Behavior on scale {
                            enabled: Appearance.animationsEnabled
                            NumberAnimation {
                                duration: Appearance.animation.elementMoveFast.duration
                                easing.type: Easing.OutCubic
                            }
                        }

                        Rectangle {
                            id: cardTipBg
                            width: Math.min(266, Math.max(200, root.width - 16))
                            implicitWidth: width
                            implicitHeight: cardTipCol.implicitHeight + 16
                            height: implicitHeight
                            radius: 10
                            color: root.colTooltipSurface
                            border.width: 1
                            border.color: Qt.alpha(cardTipRoot.itemTierColor, 0.50)

                            ColumnLayout {
                                id: cardTipCol
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 8
                                spacing: 4

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 5
                                    MaterialSymbol {
                                        Layout.alignment: Qt.AlignVCenter
                                        text: cardTipRoot.itemData ? cardTipRoot.itemData.icon : "stars"
                                        iconSize: 15
                                        color: cardTipRoot.itemTierColor
                                    }
                                    StyledText {
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        text: cardTipRoot.itemData ? cardTipRoot.itemData.name : ""
                                        textFormat: Text.PlainText
                                        wrapMode: Text.WordWrap
                                        font.pixelSize: 11
                                        font.weight: Font.Bold
                                        color: root.colTooltipText
                                    }
                                    Rectangle {
                                        Layout.alignment: Qt.AlignVCenter
                                        height: 16
                                        implicitWidth: tipTierLbl.implicitWidth + 10
                                        radius: 8
                                        color: Qt.alpha(cardTipRoot.itemTierColor, 0.18)
                                        border.width: 1
                                        border.color: Qt.alpha(cardTipRoot.itemTierColor, 0.44)
                                        StyledText {
                                            id: tipTierLbl
                                            anchors.centerIn: parent
                                            horizontalAlignment: Text.AlignHCenter
                                            verticalAlignment: Text.AlignVCenter
                                            text: cardTipRoot.itemData ? root.tierLabel(cardTipRoot.itemData.tier) : ""
                                            font.pixelSize: 9
                                            font.weight: Font.DemiBold
                                            color: cardTipRoot.itemTierColor
                                        }
                                    }
                                }

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 6
                                    StyledText {
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        elide: Text.ElideRight
                                        text: cardTipRoot.itemData
                                            ? ("Lv." + cardTipRoot.itemData.level + " · " + cardTipRoot.itemData.price + " " + Translation.tr("Ocean Pearls"))
                                            : ""
                                        font.pixelSize: 10
                                        color: root.colTooltipMuted
                                    }
                                    Rectangle {
                                        visible: Boolean(cardTipRoot.itemData && cardTipRoot.itemData.season !== "all")
                                        height: 15
                                        implicitWidth: tipSeasonRow.implicitWidth + 8
                                        radius: 7.5
                                        color: cardTipRoot.itemData
                                            ? Qt.alpha(root.seasonColor(cardTipRoot.itemData.season), cardTipRoot.itemSeasonOk ? 0.20 : 0.10)
                                            : "transparent"
                                        border.width: 1
                                        border.color: cardTipRoot.itemData
                                            ? Qt.alpha(root.seasonColor(cardTipRoot.itemData.season), cardTipRoot.itemSeasonOk ? 0.55 : 0.25)
                                            : "transparent"
                                        Row {
                                            id: tipSeasonRow
                                            anchors.centerIn: parent
                                            spacing: 3
                                            MaterialSymbol {
                                                anchors.verticalCenter: parent.verticalCenter
                                                text: cardTipRoot.itemData ? root.seasonIcon(cardTipRoot.itemData.season) : "event"
                                                iconSize: 10
                                                color: cardTipRoot.itemData ? root.seasonColor(cardTipRoot.itemData.season) : root.colAccent
                                            }
                                            StyledText {
                                                anchors.verticalCenter: parent.verticalCenter
                                                text: cardTipRoot.itemData
                                                    ? (root.seasonLabel(cardTipRoot.itemData.season) + (cardTipRoot.itemSeasonOk ? "" : (" · " + Translation.tr("Off-season"))))
                                                    : ""
                                                font.pixelSize: 8
                                                font.weight: Font.DemiBold
                                                color: cardTipRoot.itemSeasonOk ? root.colTooltipText : root.colTooltipMuted
                                            }
                                        }
                                    }
                                }

                                StyledText {
                                    Layout.fillWidth: true
                                    text: cardTipRoot.itemData ? cardTipRoot.itemData.desc : ""
                                    textFormat: Text.PlainText
                                    wrapMode: Text.WordWrap
                                    font.pixelSize: 10
                                    color: root.colTooltipText
                                    opacity: 0.88
                                }

                                Rectangle {
                                    id: cardTipTierPerksBox
                                    objectName: "aquaWardrobeTipTierPerks"
                                    visible: Boolean(cardTipRoot.itemData && root.tierPerksList(cardTipRoot.itemData.tier).length > 0)
                                    Layout.fillWidth: true
                                    implicitHeight: cardTipTierPerksCol.implicitHeight + 8
                                    radius: 7
                                    color: Qt.alpha(cardTipRoot.itemTierColor, 0.12)
                                    border.width: 1
                                    border.color: Qt.alpha(cardTipRoot.itemTierColor, 0.28)

                                    ColumnLayout {
                                        id: cardTipTierPerksCol
                                        anchors.left: parent.left
                                        anchors.right: parent.right
                                        anchors.verticalCenter: parent.verticalCenter
                                        anchors.leftMargin: 6
                                        anchors.rightMargin: 6
                                        spacing: 2

                                        RowLayout {
                                            Layout.fillWidth: true
                                            spacing: 4
                                            MaterialSymbol {
                                                Layout.alignment: Qt.AlignVCenter
                                                text: cardTipRoot.itemData ? root.tierPerkIcon(cardTipRoot.itemData.tier) : "style"
                                                iconSize: 11
                                                color: cardTipRoot.itemTierColor
                                            }
                                            StyledText {
                                                Layout.fillWidth: true
                                                Layout.minimumWidth: 0
                                                text: cardTipRoot.itemData ? root.tierTagline(cardTipRoot.itemData.tier) : ""
                                                elide: Text.ElideRight
                                                font.pixelSize: 9
                                                font.weight: Font.Bold
                                                color: cardTipRoot.itemTierColor
                                            }
                                        }

                                        StyledText {
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            text: cardTipRoot.itemData ? root.tierPerksSummary(cardTipRoot.itemData.tier) : ""
                                            textFormat: Text.PlainText
                                            wrapMode: Text.WordWrap
                                            font.pixelSize: 9
                                            color: root.colTooltipText
                                            opacity: 0.86
                                        }
                                    }
                                }

                                StyledText {
                                    visible: Boolean(cardTipRoot.itemData && !cardTipRoot.itemOwned && !cardTipRoot.itemUnlockInfo.ok)
                                    Layout.fillWidth: true
                                    text: cardTipRoot.itemUnlockInfo.message ?? ""
                                    textFormat: Text.PlainText
                                    wrapMode: Text.WordWrap
                                    font.pixelSize: 9
                                    font.weight: Font.DemiBold
                                    color: root.colErrorInk
                                }

                                StyledText {
                                    visible: Boolean(cardTipRoot.itemData && (cardTipRoot.itemOwned || cardTipRoot.itemUnlockInfo.ok))
                                    Layout.fillWidth: true
                                    text: cardTipRoot.itemEquipped
                                        ? Translation.tr("Equipped")
                                        : (cardTipRoot.itemOwned
                                            ? (cardTipRoot.itemData?.category === "action" ? (Translation.tr("Perform") + " · +4 XP") : Translation.tr("Owned"))
                                            : Translation.tr("Ready to unlock"))
                                    font.pixelSize: 9
                                    font.weight: Font.DemiBold
                                    color: cardTipRoot.itemEquipped
                                        ? root.colAccent
                                        : (cardTipRoot.itemOwned ? root.colSuccess : root.colAccent)
                                }
                            }
                        }
                    }
                }
            }

            StyledText {
                anchors.centerIn: parent
                visible: root.filteredItems.length === 0
                text: Translation.tr("No matching items")
                font.pixelSize: Appearance.font.pixelSize.smaller
                color: root.colMutedInk
            }
        }

        // ==================== COMPACT DISMISSIBLE NOTICE (0px WHEN EMPTY) ====================
        Rectangle {
            id: noticeBanner
            objectName: "aquaWardrobeNotice"
            visible: AquaGamification.lastNotice.length > 0
            Layout.fillWidth: true
            implicitHeight: noticeRow.implicitHeight + 8
            Layout.preferredHeight: visible ? implicitHeight : 0
            radius: 8
            color: Qt.alpha(Appearance.colors.colError, 0.14)
            border.width: 1
            border.color: Qt.alpha(Appearance.colors.colError, 0.35)

            RowLayout {
                id: noticeRow
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: 8
                anchors.rightMargin: 6
                spacing: 6

                MaterialSymbol {
                    Layout.alignment: Qt.AlignVCenter
                    text: "info"
                    iconSize: 13
                    color: root.colErrorInk
                }

                StyledText {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: AquaGamification.lastNotice
                    wrapMode: Text.WordWrap
                    font.pixelSize: 10
                    color: root.colErrorInk
                }

                RippleButton {
                    id: noticeDismissBtn
                    objectName: "aquaWardrobeNoticeDismissBtn"
                    Layout.preferredWidth: 18
                    Layout.preferredHeight: 18
                    implicitWidth: 18
                    implicitHeight: 18
                    buttonRadius: 9
                    focusPolicy: Qt.NoFocus
                    colBackground: "transparent"
                    colBackgroundHover: Qt.alpha(root.colErrorInk, 0.20)
                    onClicked: AquaGamification.lastNotice = ""
                    contentItem: Item {
                        MaterialSymbol {
                            anchors.centerIn: parent
                            text: "close"
                            iconSize: 11
                            color: root.colErrorInk
                        }
                    }
                }
            }
        }
    }
}
