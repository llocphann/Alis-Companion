pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import qs.services
import "../../../services"
import qs.modules.common
import qs.modules.common.functions
import qs.modules.common.widgets
import qs.modules.abyss.looks

Item {
    id: root
    objectName: "aquaSwarmPane"
    property Item actor: null
    property bool embeddedMode: false
    property string activeSubTab: "board"
    property string selectedNodeId: "coordinator"
    property string newMemberRole: "researcher"
    signal closeRequested()
    signal prefillChatRequested(string text)

    readonly property bool hovered: root.visible && swarmHover.hovered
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
    readonly property color colInkMuted: root.isLightSurface
        ? ColorUtils.applyAlpha(Appearance.colors.colOnLayer1, 0.72)
        : AbyssStyle.textColorMuted
    readonly property color colBorderSubtle: Qt.alpha(root.colInk, root.isLightSurface ? 0.14 : 0.08)
    readonly property color colBorderMedium: Qt.alpha(root.colInk, root.isLightSurface ? 0.22 : 0.14)
    readonly property color colBoxSubtle: ColorUtils.applyAlpha(
        ColorUtils.tonalStep(root.colTonalBase, root.tonalDir * 0.018, 1.04),
        0.90
    )
    readonly property color colBoxLayer: ColorUtils.applyAlpha(
        ColorUtils.tonalStep(root.colTonalBase, root.tonalDir * 0.026, 1.05),
        0.92
    )
    readonly property color colBoxElevated: ColorUtils.applyAlpha(
        ColorUtils.tonalStep(root.colTonalBase, root.tonalDir * 0.046, 1.08),
        0.94
    )
    readonly property color colChipSurface: ColorUtils.applyAlpha(
        ColorUtils.tonalStep(root.colTonalBase, root.tonalDir * 0.056, 1.09),
        0.95
    )
    readonly property color colNodeCardSurface: ColorUtils.applyAlpha(
        ColorUtils.tonalStep(root.colTonalBase, root.tonalDir * 0.036, 1.06),
        0.96
    )
    readonly property color colAccentInk: root.isLightSurface
        ? ColorUtils.ensureReadable(Appearance.colors.colPrimary, root.colBoxSubtle, 4.5)
        : AbyssStyle.accent
    readonly property color colDone: root.isLightSurface
        ? Qt.rgba(0.08, 0.50, 0.30, 1.0)
        : Qt.rgba(0.32, 0.84, 0.58, 1.0)
    readonly property color colFinding: root.isLightSurface
        ? Qt.rgba(0.11, 0.42, 0.74, 1.0)
        : Qt.rgba(0.45, 0.72, 0.96, 1.0)
    readonly property color colErrorInk: root.isLightSurface
        ? ColorUtils.ensureReadable(Appearance.colors.colError, root.colBoxSubtle, 4.5)
        : Appearance.colors.colError
    readonly property bool hasActiveInputFocus: false
    readonly property string swarmId: String(AquaMind.swarmState?.swarmId ?? "swarm_idle")
    readonly property string swarmStatus: String(AquaMind.swarmState?.status ?? "idle")
    readonly property string swarmTitle: String(AquaMind.swarmState?.title ?? "Companion Swarm")
    readonly property string swarmGoal: String(AquaMind.swarmState?.goal ?? "")
    readonly property var boardItems: AquaMind.swarmBoard
    readonly property var memberItems: AquaMind.swarmMembers
    readonly property var graphNodes: Array.isArray(AquaMind.swarmGraph?.nodes) ? AquaMind.swarmGraph.nodes : []
    readonly property var graphEdges: Array.isArray(AquaMind.swarmGraph?.edges) ? AquaMind.swarmGraph.edges : []

    readonly property var selectedNodeObj: {
        const list = root.graphNodes;
        for (let i = 0; i < list.length; ++i) {
            if (String(list[i]?.id ?? "") === root.selectedNodeId)
                return list[i];
        }
        return list.length > 0 ? list[0] : null;
    }
    readonly property string effectiveSelectedNodeId: String(root.selectedNodeObj?.id ?? "")

    readonly property var roleOptions: [
        { key: "researcher", label: "Researcher", title: "Discovery Researcher", readOnly: true, icon: "travel_explore" },
        { key: "planner", label: "Planner", title: "Architecture Planner", readOnly: true, icon: "architecture" },
        { key: "coder", label: "Coder", title: "Code Implementer", readOnly: false, icon: "code" },
        { key: "executor", label: "Executor", title: "Desktop Executor", readOnly: false, icon: "terminal" },
        { key: "verifier", label: "Verifier", title: "Quality Verifier", readOnly: true, icon: "verified" }
    ]

    function statusColor(st): color {
        const s = String(st ?? "waiting").toLowerCase();
        if (s === "working" || s === "running")
            return root.colAccentInk;
        if (s === "done" || s === "completed")
            return root.colDone;
        if (s === "stopped" || s === "error")
            return root.colErrorInk;
        return root.colInkMuted;
    }

    function roleIcon(roleKey): string {
        const r = String(roleKey ?? "").toLowerCase();
        if (r === "coordinator")
            return "hub";
        if (r === "researcher")
            return "travel_explore";
        if (r === "planner")
            return "architecture";
        if (r === "coder")
            return "code";
        if (r === "executor")
            return "terminal";
        if (r === "verifier")
            return "verified";
        if (r === "user")
            return "person";
        return "smart_toy";
    }

    function kindBadgeColor(kind): color {
        const k = String(kind ?? "finding").toLowerCase();
        if (k === "synthesis" || k === "brief")
            return root.colAccentInk;
        if (k === "verdict")
            return root.colDone;
        if (k === "finding")
            return root.colFinding;
        if (k === "status")
            return root.colInkMuted;
        return root.colAccentInk;
    }

    function cleanPlainBody(rawText): string {
        let s = String(rawText ?? "");
        s = s.replace(/\*\*([\s\S]+?)\*\*/g, "$1");
        s = s.replace(/`([^`]+)`/g, "$1");
        return s.trim();
    }

    function briefHeaderBody(rawText): string {
        const cleaned = root.cleanPlainBody(rawText);
        const idx = cleaned.indexOf("\nAssignments:");
        if (idx >= 0)
            return cleaned.slice(0, idx).trim();
        return cleaned;
    }

    function formatMetrics(toolCount, elapsedMs): string {
        const tc = Math.max(0, Number(toolCount ?? 0));
        const ms = Math.max(0, Number(elapsedMs ?? 0));
        const parts = [];
        if (tc > 0)
            parts.push(tc + (tc === 1 ? " tool" : " tools"));
        if (ms > 0)
            parts.push(ms >= 1000 ? ((ms / 1000).toFixed(1) + "s") : (Math.round(ms) + "ms"));
        return parts.join(" · ");
    }

    // -------------------------------------------------------------------------
    // Layered Vertical DAG Layout Engine (compact occupied tiers, zero overlap)
    // -------------------------------------------------------------------------
    readonly property var graphLayout: {
        const nodes = root.graphNodes;
        const edges = root.graphEdges;
        const cardW = 138;
        const cardH = 60;
        const gapX = 14;
        const gapY = 42;
        const padLeft = 14;
        const padTop = 14;
        const padBottom = 14;

        if (!Array.isArray(nodes) || nodes.length === 0) {
            return {
                positions: ({}),
                tiers: [],
                worldW: cardW + padLeft * 2,
                worldH: cardH + padTop + padBottom,
                returnLaneBaseX: padLeft + cardW + 22,
                bottomBusBaseY: padTop + cardH + 16,
                hasReturnEdge: false,
                usesBottomReturnBus: false,
                validEdgeCount: 0
            };
        }

        // Group nodes by layer (0..3) and compact to dense occupied tiers
        const buckets = {};
        for (let i = 0; i < nodes.length; ++i) {
            const n = nodes[i];
            if (!n || !n.id)
                continue;
            const rawLyr = Number(n.layer);
            const lyr = isNaN(rawLyr) ? 0 : Math.max(0, Math.min(3, Math.round(rawLyr)));
            if (!buckets[lyr])
                buckets[lyr] = [];
            buckets[lyr].push(n);
        }
        const sortedLayers = Object.keys(buckets).map(k => Number(k)).sort((a, b) => a - b);
        const tiers = [];
        let maxTierNodes = 1;
        for (let t = 0; t < sortedLayers.length; ++t) {
            const list = buckets[sortedLayers[t]].slice().sort((a, b) => {
                const sa = Number(a?.slot ?? 0);
                const sb = Number(b?.slot ?? 0);
                return (isNaN(sa) ? 0 : sa) - (isNaN(sb) ? 0 : sb);
            });
            tiers.push(list);
            if (list.length > maxTierNodes)
                maxTierNodes = list.length;
        }

        const tierCount = Math.max(1, tiers.length);
        const contentW = maxTierNodes * cardW + Math.max(0, maxTierNodes - 1) * gapX;

        const positions = {};
        for (let t = 0; t < tiers.length; ++t) {
            const row = tiers[t];
            const k = row.length;
            const rowW = k * cardW + Math.max(0, k - 1) * gapX;
            const rowStartX = padLeft + Math.round((contentW - rowW) * 0.5);
            const yPos = padTop + t * (cardH + gapY);
            for (let s = 0; s < k; ++s) {
                const nid = String(row[s].id);
                positions[nid] = {
                    x: rowStartX + s * (cardW + gapX),
                    y: yPos,
                    w: cardW,
                    h: cardH,
                    tier: t,
                    slot: s,
                    tierSize: k,
                    tierCount: tierCount
                };
            }
        }

        let returnCount = 0;
        let usesBottomReturnBus = false;
        let validEdgeCount = 0;
        if (Array.isArray(edges)) {
            for (let j = 0; j < edges.length; ++j) {
                const e = edges[j];
                const srcPos = positions[String(e?.from ?? "")];
                const dstPos = positions[String(e?.to ?? "")];
                if (!srcPos || !dstPos)
                    continue;
                validEdgeCount++;
                if (String(e?.kind ?? "") === "reports" || dstPos.tier <= srcPos.tier) {
                    returnCount++;
                    if (srcPos.slot < (srcPos.tierSize - 1))
                        usesBottomReturnBus = true;
                }
            }
        }
        if (returnCount > 1)
            usesBottomReturnBus = true;

        const hasReturnEdge = returnCount > 0;
        // Bounded right channel: 1 trunk (or 2 gentle lanes for 2 return edges) never overflows worldW
        const extraRightLanes = returnCount === 2 ? 1 : 0;
        const padRight = hasReturnEdge ? (48 + extraRightLanes * 10) : 14;
        const bottomBusBaseY = padTop + tierCount * cardH + Math.max(0, tierCount - 1) * gapY + 16;
        const effPadBottom = usesBottomReturnBus ? 34 : padBottom;
        const worldW = padLeft + contentW + padRight;
        const worldH = padTop + tierCount * cardH + Math.max(0, tierCount - 1) * gapY + effPadBottom;
        return {
            positions: positions,
            tiers: tiers,
            worldW: worldW,
            worldH: worldH,
            returnLaneBaseX: padLeft + contentW + 24,
            bottomBusBaseY: bottomBusBaseY,
            hasReturnEdge: hasReturnEdge,
            usesBottomReturnBus: usesBottomReturnBus,
            validEdgeCount: validEdgeCount
        };
    }

    function nodeGeometry(nodeItem, stageW, stageH): var {
        const nid = String(nodeItem?.id ?? "");
        const pos = root.graphLayout?.positions?.[nid];
        if (pos)
            return pos;
        return { x: 14, y: 14, w: 138, h: 60, tier: 0, slot: 0, tierSize: 1, tierCount: 1 };
    }

    property real userZoom: 1.0
    property real userPanX: 0
    property real userPanY: 0
    readonly property real graphHudTop: 34
    readonly property real graphFitScale: {
        const sw = Math.max(60, graphStage.width - 12);
        const sh = Math.max(60, graphStage.height - root.graphHudTop - 10);
        const lw = Math.max(1, Number(root.graphLayout?.worldW ?? 166));
        const lh = Math.max(1, Number(root.graphLayout?.worldH ?? 88));
        return Math.max(0.24, Math.min(1.0, Math.min(sw / lw, sh / lh)));
    }
    readonly property real graphScale: Math.max(0.24, Math.min(2.2, root.graphFitScale * root.userZoom))
    readonly property real graphBaseOriginX: (graphStage.width - Number(root.graphLayout?.worldW ?? 0) * root.graphScale) * 0.5
    readonly property real graphBaseOriginY: root.graphHudTop + ((graphStage.height - root.graphHudTop) - Number(root.graphLayout?.worldH ?? 0) * root.graphScale) * 0.5
    readonly property real graphOriginX: Math.round(root.graphBaseOriginX + root.userPanX)
    readonly property real graphOriginY: Math.round(root.graphBaseOriginY + root.userPanY)
    readonly property bool hasActiveGraphEdge: {
        const edges = root.graphEdges;
        for (let i = 0; i < edges.length; ++i) {
            if (edges[i]?.active === true)
                return true;
        }
        return false;
    }
    property real edgeFlowPhase: 0.0

    function clampGraphPan(): void {
        if (!graphStage || graphStage.width <= 20 || graphStage.height <= 20)
            return;
        const scaledW = Number(root.graphLayout?.worldW ?? 166) * root.graphScale;
        const scaledH = Number(root.graphLayout?.worldH ?? 88) * root.graphScale;
        const viewW = graphStage.width;
        const viewH = Math.max(40, graphStage.height - root.graphHudTop);
        const keepX = Math.max(48, Math.min(scaledW * 0.55, viewW * 0.45));
        const keepY = Math.max(40, Math.min(scaledH * 0.55, viewH * 0.45));
        const minOriginX = keepX - scaledW;
        const maxOriginX = viewW - keepX;
        const minOriginY = root.graphHudTop + keepY - scaledH;
        const maxOriginY = graphStage.height - keepY;
        const clampedOriginX = Math.max(minOriginX, Math.min(maxOriginX, root.graphBaseOriginX + root.userPanX));
        const clampedOriginY = Math.max(minOriginY, Math.min(maxOriginY, root.graphBaseOriginY + root.userPanY));
        root.userPanX = Math.round(clampedOriginX - root.graphBaseOriginX);
        root.userPanY = Math.round(clampedOriginY - root.graphBaseOriginY);
    }

    function panGraphBy(dx, dy): void {
        root.userPanX += Number(dx || 0);
        root.userPanY += Number(dy || 0);
        root.clampGraphPan();
    }

    function resetGraphView(): void {
        root.userZoom = 1.0;
        root.userPanX = 0;
        root.userPanY = 0;
    }

    function zoomGraphAt(factor, anchorX, anchorY): void {
        const oldScale = root.graphScale;
        const oldOriginX = root.graphBaseOriginX + root.userPanX;
        const oldOriginY = root.graphBaseOriginY + root.userPanY;
        const ax = Number(anchorX);
        const ay = Number(anchorY);
        const worldX = oldScale > 0.01 ? ((ax - oldOriginX) / oldScale) : 0;
        const worldY = oldScale > 0.01 ? ((ay - oldOriginY) / oldScale) : 0;
        const maxUserZ = Math.max(1.75, Math.min(4.0, 2.2 / Math.max(0.24, root.graphFitScale)));
        const nextZ = Math.max(0.55, Math.min(maxUserZ, root.userZoom * Number(factor || 1)));
        root.userZoom = Math.round(nextZ * 100) / 100;
        const newScale = root.graphScale;
        const targetOriginX = ax - worldX * newScale;
        const targetOriginY = ay - worldY * newScale;
        root.userPanX = Math.round(targetOriginX - root.graphBaseOriginX);
        root.userPanY = Math.round(targetOriginY - root.graphBaseOriginY);
        root.clampGraphPan();
    }

    function zoomGraphBy(factor): void {
        const cx = graphStage ? graphStage.width * 0.5 : 160;
        const cy = graphStage ? (root.graphHudTop + (graphStage.height - root.graphHudTop) * 0.5) : 200;
        root.zoomGraphAt(factor, cx, cy);
    }

    NumberAnimation on edgeFlowPhase {
        from: 0.0
        to: 1.0
        duration: 1700
        loops: Animation.Infinite
        running: root.visible && root.activeSubTab === "graph" && Appearance.animationsEnabled && root.hasActiveGraphEdge
    }

    function focusComposer(): void {
        root.forceActiveFocus();
    }

    function submitNewMember(): void {
        AquaMind.addSwarmMember(root.newMemberRole, "", false);
    }

    function mentionMemberOnBoard(memberId): void {
        const mid = String(memberId ?? "").trim();
        if (!mid)
            return;
        root.activeSubTab = "board";
        root.prefillChatRequested("/swarm @" + mid + " ");
    }

    function retryNodeOnBoard(memberId, taskText): void {
        const mid = String(memberId ?? "").trim();
        if (!mid)
            return;
        const cleanTask = String(taskText ?? "").trim().slice(0, 180);
        root.activeSubTab = "board";
        root.prefillChatRequested("/swarm @" + mid + " Retry" + (cleanTask ? (": " + cleanTask) : ""));
    }

    function requestGraphRepaint(): void {
        if (root.activeSubTab === "graph" && dagCanvas && dagCanvas.width > 10 && dagCanvas.height > 10)
            dagCanvas.requestPaint();
    }

    property bool swarmPaused: false
    property bool _destroyed: false
    Component.onDestruction: _destroyed = true

    Component.onCompleted: {
        AquaMind.refreshSwarmState();
    }

    onSwarmIdChanged: root.resetGraphView()
    onSwarmStatusChanged: {
        if (root.swarmStatus === "running" || root.swarmStatus === "idle")
            root.swarmPaused = false;
    }
    onActiveSubTabChanged: root.requestGraphRepaint()
    onGraphNodesChanged: {
        const list = root.graphNodes;
        let found = false;
        for (let i = 0; i < list.length; ++i) {
            if (String(list[i]?.id ?? "") === root.selectedNodeId) {
                found = true;
                break;
            }
        }
        if (!found && list.length > 0) {
            const fallbackId = String(list[0]?.id ?? "coordinator");
            if (fallbackId.length > 0 && root.selectedNodeId !== fallbackId)
                root.selectedNodeId = fallbackId;
        }
        root.clampGraphPan();
        root.requestGraphRepaint();
    }
    onEffectiveSelectedNodeIdChanged: root.requestGraphRepaint()
    onGraphEdgesChanged: root.requestGraphRepaint()
    onSelectedNodeIdChanged: root.requestGraphRepaint()
    onGraphOriginXChanged: root.requestGraphRepaint()
    onGraphOriginYChanged: root.requestGraphRepaint()
    onGraphScaleChanged: root.requestGraphRepaint()
    onEdgeFlowPhaseChanged: root.requestGraphRepaint()
    onColTonalBaseChanged: root.requestGraphRepaint()
    onColInkChanged: root.requestGraphRepaint()
    onColAccentInkChanged: root.requestGraphRepaint()
    onIsLightSurfaceChanged: root.requestGraphRepaint()

    Connections {
        target: AbyssStyle
        function onAccentChanged(): void {
            root.requestGraphRepaint();
        }
    }

    HoverHandler {
        id: swarmHover
        blocking: false
    }

    // Reusable symmetrically centered Specialist Role Chip
    component RoleChipButton: RippleButton {
        id: chipBtn
        required property var modelData
        property real uniformWidth: 0
        property real maxCompactWidth: 100
        objectName: "aquaSwarmRoleChip-" + String(modelData?.key ?? "")
        readonly property bool chosen: root.newMemberRole === String(modelData?.key ?? "")
        readonly property bool compactChip: (uniformWidth > 0 && uniformWidth < 88) || (uniformWidth <= 0 && maxCompactWidth < 88)
        readonly property real naturalWidth: Math.max(58, Math.min(maxCompactWidth, chipContentRow.implicitWidth + (compactChip ? 8 : 14)))
        readonly property color colActiveIcon: ColorUtils.ensureReadable(
            root.colAccentInk,
            ColorUtils.compositeOver(chipBtn.colBackgroundToggled, root.colBoxSubtle),
            4.5
        )
        implicitHeight: 26
        height: 26
        implicitWidth: uniformWidth > 0 ? uniformWidth : naturalWidth
        width: implicitWidth
        leftPadding: 0
        rightPadding: 0
        topPadding: 0
        bottomPadding: 0
        buttonRadius: 13
        focusPolicy: Qt.NoFocus
        toggled: chosen
        colBackground: root.colChipSurface
        colBackgroundHover: Qt.alpha(root.colAccentInk, 0.16)
        colBackgroundToggled: Qt.alpha(root.colAccentInk, root.isLightSurface ? 0.22 : 0.28)
        colBackgroundToggledHover: Qt.alpha(root.colAccentInk, root.isLightSurface ? 0.30 : 0.36)
        onClicked: root.newMemberRole = String(modelData?.key ?? "researcher")

        StyledToolTip {
            extraVisibleCondition: chipBtn.buttonHovered
            text: String(chipBtn.modelData?.title ?? chipBtn.modelData?.label ?? "")
                + " (" + (chipBtn.modelData?.readOnly !== false ? "Read-Only" : "Read-Write") + ")"
        }

        contentItem: Item {
            id: chipContent
            clip: true

            Rectangle {
                anchors.fill: parent
                radius: chipBtn.buttonRadius
                color: "transparent"
                border.width: 1
                border.color: chipBtn.chosen
                    ? Qt.alpha(root.colAccentInk, 0.72)
                    : root.colBorderSubtle
            }

            Row {
                id: chipContentRow
                anchors.centerIn: parent
                spacing: chipBtn.compactChip ? 3 : 4

                MaterialSymbol {
                    id: chipIcon
                    anchors.verticalCenter: parent.verticalCenter
                    text: String(chipBtn.modelData?.icon ?? "smart_toy")
                    iconSize: chipBtn.compactChip ? 11 : 13
                    color: chipBtn.chosen ? chipBtn.colActiveIcon : root.colInkMuted
                }

                StyledText {
                    id: chipLabel
                    objectName: "aquaSwarmRoleChipLabel-" + String(chipBtn.modelData?.key ?? "")
                    anchors.verticalCenter: parent.verticalCenter
                    verticalAlignment: Text.AlignVCenter
                    horizontalAlignment: Text.AlignHCenter
                    width: Math.min(implicitWidth, Math.max(0, chipContent.width - chipIcon.width - chipContentRow.spacing - (chipBtn.compactChip ? 6 : 12)))
                    text: String(chipBtn.modelData?.label ?? "")
                    elide: Text.ElideRight
                    maximumLineCount: 1
                    font.pixelSize: Appearance.font.pixelSize.smallest - 1
                    font.weight: chipBtn.chosen ? Font.DemiBold : Font.Normal
                    color: chipBtn.chosen ? root.colInk : root.colInkMuted
                }
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 7

        // Top Mission Header + Sub-tabs (Board | Members | Graph) — responsive for Chatbox Right Sidebar
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: headerInnerCol.implicitHeight + 12
            implicitHeight: headerInnerCol.implicitHeight + 12
            radius: 12
            color: root.colBoxSubtle
            border.width: 1
            border.color: root.colBorderSubtle

            ColumnLayout {
                id: headerInnerCol
                anchors.fill: parent
                anchors.margins: 6
                spacing: 5

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6

                    Rectangle {
                        Layout.preferredHeight: 20
                        Layout.preferredWidth: statusRow.implicitWidth + 10
                        radius: 10
                        color: Qt.alpha(root.statusColor(root.swarmStatus), 0.16)
                        border.width: 1
                        border.color: Qt.alpha(root.statusColor(root.swarmStatus), 0.36)
                        Row {
                            id: statusRow
                            anchors.centerIn: parent
                            spacing: 4
                            Rectangle {
                                anchors.verticalCenter: parent.verticalCenter
                                width: 6
                                height: 6
                                radius: 3
                                color: root.statusColor(root.swarmStatus)
                            }
                            StyledText {
                                anchors.verticalCenter: parent.verticalCenter
                                text: root.swarmStatus.toUpperCase()
                                font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                font.weight: Font.Bold
                                color: root.statusColor(root.swarmStatus)
                            }
                        }
                    }

                    StyledText {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: root.swarmGoal.length > 0 ? root.swarmTitle : "Swarm"
                        elide: Text.ElideRight
                        font.pixelSize: Appearance.font.pixelSize.smaller
                        font.weight: Font.DemiBold
                        color: root.colInk
                    }

                    RippleButton {
                        id: pauseResumeSwarmBtn
                        objectName: "aquaSwarmPauseResumeButton"
                        visible: !AquaMind.swarmBusy && (root.swarmPaused || root.swarmStatus === "stopped")
                        Layout.preferredWidth: 24
                        Layout.preferredHeight: 24
                        implicitWidth: 24
                        implicitHeight: 24
                        leftPadding: 0
                        rightPadding: 0
                        topPadding: 0
                        bottomPadding: 0
                        buttonRadius: 12
                        focusPolicy: Qt.NoFocus
                        colBackground: Qt.alpha(root.colAccentInk, 0.16)
                        colBackgroundHover: Qt.alpha(root.colAccentInk, 0.28)
                        onClicked: {
                            root.swarmPaused = false;
                            const g = root.swarmGoal.trim();
                            root.prefillChatRequested(g ? ("/swarm " + g) : "/swarm ");
                        }
                        StyledToolTip {
                            extraVisibleCondition: pauseResumeSwarmBtn.buttonHovered
                            text: "Resume /swarm"
                        }
                        contentItem: Item {
                            MaterialSymbol {
                                anchors.centerIn: parent
                                text: "play_circle"
                                iconSize: 14
                                color: root.colAccentInk
                            }
                        }
                    }

                    RippleButton {
                        id: stopSwarmBtn
                        objectName: "aquaSwarmStopButton"
                        visible: AquaMind.swarmBusy
                        Layout.preferredWidth: 24
                        Layout.preferredHeight: 24
                        implicitWidth: 24
                        implicitHeight: 24
                        leftPadding: 0
                        rightPadding: 0
                        topPadding: 0
                        bottomPadding: 0
                        buttonRadius: 12
                        colBackground: Qt.alpha(root.colErrorInk, 0.16)
                        colBackgroundHover: Qt.alpha(root.colErrorInk, 0.28)
                        onClicked: AquaMind.stopSwarm()
                        StyledToolTip {
                            extraVisibleCondition: stopSwarmBtn.buttonHovered
                            text: "Stop /swarm"
                        }
                        contentItem: Item {
                            MaterialSymbol {
                                anchors.centerIn: parent
                                text: "stop_circle"
                                iconSize: 14
                                color: root.colErrorInk
                            }
                        }
                    }

                    RippleButton {
                        id: clearSwarmBtn
                        objectName: "aquaSwarmClearButton"
                        visible: !AquaMind.swarmBusy && (root.boardItems.length > 0 || root.memberItems.length > 1)
                        Layout.preferredWidth: 24
                        Layout.preferredHeight: 24
                        implicitWidth: 24
                        implicitHeight: 24
                        leftPadding: 0
                        rightPadding: 0
                        topPadding: 0
                        bottomPadding: 0
                        buttonRadius: 12
                        colBackground: root.colBoxLayer
                        colBackgroundHover: Qt.alpha(root.colAccentInk, 0.16)
                        onClicked: {
                            root.swarmPaused = false;
                            root.selectedNodeId = "coordinator";
                            root.resetGraphView();
                            AquaMind.clearSwarm();
                        }
                        StyledToolTip {
                            extraVisibleCondition: clearSwarmBtn.buttonHovered
                            text: "Reset board & workers"
                        }
                        contentItem: Item {
                            MaterialSymbol {
                                anchors.centerIn: parent
                                text: "restart_alt"
                                iconSize: 14
                                color: root.colInkMuted
                            }
                        }
                    }
                }

                // Sub-tabs: Board | Members | Graph
                Rectangle {
                    objectName: "aquaSwarmSubTabs"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 26
                    implicitHeight: 26
                    radius: 13
                    color: root.colBoxLayer
                    border.width: 1
                    border.color: root.colBorderSubtle

                    RowLayout {
                        id: subTabRow
                        anchors.fill: parent
                        anchors.margins: 2
                        spacing: 2

                        Repeater {
                            model: [
                                { key: "board", label: "Board", icon: "forum", count: root.boardItems.length, obj: "aquaSwarmBoardTab" },
                                { key: "members", label: "Members", icon: "groups", count: root.memberItems.length, obj: "aquaSwarmMembersTab" },
                                { key: "graph", label: "Graph", icon: "account_tree", count: Number(root.graphLayout?.validEdgeCount ?? 0), obj: "aquaSwarmGraphTab" }
                            ]
                            RippleButton {
                                id: subTabBtn
                                required property var modelData
                                objectName: modelData.obj
                                readonly property bool active: root.activeSubTab === modelData.key
                                readonly property string displayText: modelData.count > 0 ? (modelData.label + " " + modelData.count) : modelData.label
                                readonly property color colActiveIcon: ColorUtils.ensureReadable(
                                    root.colAccentInk,
                                    ColorUtils.compositeOver(subTabBtn.colBackgroundToggled, root.colBoxLayer),
                                    4.5
                                )
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.preferredWidth: Math.max(1, subTabNaturalWidth)
                                Layout.fillHeight: true
                                readonly property real subTabNaturalWidth: 13 + 3 + subTabLabel.implicitWidth + 8
                                implicitHeight: 22
                                implicitWidth: subTabNaturalWidth
                                leftPadding: 0
                                rightPadding: 0
                                topPadding: 0
                                bottomPadding: 0
                                buttonRadius: 11
                                toggled: active
                                colBackground: "transparent"
                                colBackgroundHover: Qt.alpha(root.colAccentInk, 0.12)
                                colBackgroundToggled: Qt.alpha(root.colAccentInk, root.isLightSurface ? 0.22 : 0.24)
                                colBackgroundToggledHover: Qt.alpha(root.colAccentInk, root.isLightSurface ? 0.30 : 0.32)
                                onClicked: {
                                    root.activeSubTab = modelData.key;
                                    if (modelData.key === "graph")
                                        root.requestGraphRepaint();
                                }
                                StyledToolTip {
                                    extraVisibleCondition: subTabBtn.buttonHovered && subTabLabel.truncated
                                    text: subTabBtn.displayText
                                }
                                contentItem: Item {
                                    id: subTabContent
                                    clip: true
                                    Row {
                                        id: subTabInner
                                        anchors.centerIn: parent
                                        spacing: subTabContent.width < 84 ? 2 : 3
                                        MaterialSymbol {
                                            id: subTabIcon
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: subTabBtn.modelData.icon
                                            iconSize: subTabContent.width < 84 ? 12 : 13
                                            color: subTabBtn.active ? subTabBtn.colActiveIcon : root.colInkMuted
                                        }
                                        StyledText {
                                            id: subTabLabel
                                            anchors.verticalCenter: parent.verticalCenter
                                            width: Math.min(implicitWidth, Math.max(0, subTabContent.width - subTabIcon.width - subTabInner.spacing - 6))
                                            text: subTabBtn.displayText
                                            elide: Text.ElideRight
                                            maximumLineCount: 1
                                            font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                            font.weight: subTabBtn.active ? Font.DemiBold : Font.Normal
                                            color: subTabBtn.active ? root.colInk : root.colInkMuted
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // =========================================================
        // TAB 1: BOARD (Shared chronological message board)
        // =========================================================
        ColumnLayout {
            visible: root.activeSubTab === "board"
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 6

            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true

                // Empty Board Starter View
                ColumnLayout {
                    anchors.centerIn: parent
                    width: Math.min(parent.width - 24, 420)
                    visible: root.boardItems.length === 0
                    spacing: 8

                    MaterialSymbol {
                        Layout.alignment: Qt.AlignHCenter
                        text: "hub"
                        iconSize: 24
                        color: root.colAccentInk
                    }
                    StyledText {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        text: "Swarm Board"
                        font.pixelSize: Appearance.font.pixelSize.small
                        font.weight: Font.DemiBold
                        color: root.colInk
                    }
                    StyledText {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        text: "/swarm <goal> in chat, or pick a preset:"
                        font.pixelSize: Appearance.font.pixelSize.smallest
                        color: Appearance.colors.colSubtext
                    }
                    GridLayout {
                        Layout.alignment: Qt.AlignHCenter
                        Layout.maximumWidth: Math.min(parent.width, 320)
                        columns: parent.width >= 268 ? 2 : 1
                        columnSpacing: 6
                        rowSpacing: 6
                        Repeater {
                            model: [
                                "Audit shell health",
                                "Inspect git diff & tests"
                            ]
                            RippleButton {
                                id: swarmPresetBtn
                                required property string modelData
                                Layout.preferredHeight: 26
                                Layout.preferredWidth: Math.min(280, starterText.implicitWidth + 24)
                                Layout.alignment: Qt.AlignHCenter
                                implicitHeight: 26
                                implicitWidth: Math.min(280, starterText.implicitWidth + 24)
                                leftPadding: 0
                                rightPadding: 0
                                topPadding: 0
                                bottomPadding: 0
                                buttonRadius: 13
                                colBackground: Qt.alpha(root.colAccentInk, 0.12)
                                colBackgroundHover: Qt.alpha(root.colAccentInk, 0.22)
                                onClicked: AquaMind.startSwarm(modelData)
                                contentItem: Item {
                                    clip: true
                                    StyledText {
                                        id: starterText
                                        anchors.centerIn: parent
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        width: Math.min(implicitWidth, Math.max(40, swarmPresetBtn.width - 16))
                                        elide: Text.ElideRight
                                        text: modelData
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                        color: root.colAccentInk
                                    }
                                }
                            }
                        }
                    }
                }

                ListView {
                    id: boardListView
                    objectName: "aquaSwarmBoardList"
                    anchors.fill: parent
                    visible: root.boardItems.length > 0
                    clip: true
                    spacing: 6
                    boundsBehavior: Flickable.StopAtBounds
                    model: root.boardItems
                    onCountChanged: {
                        if (boardListView.atYEnd || boardListView.contentHeight <= boardListView.height) {
                            Qt.callLater(() => {
                                if (!root._destroyed && boardListView)
                                    boardListView.positionViewAtEnd();
                            });
                        }
                    }

                    delegate: Rectangle {
                        id: postCard
                        required property var modelData
                        required property int index
                        objectName: "aquaSwarmBoardPost-" + String(modelData?.seq ?? index)
                        width: boardListView.width
                        implicitHeight: postCol.implicitHeight + 14
                        height: implicitHeight
                        radius: 10
                        readonly property string postKind: String(modelData?.kind ?? "finding")
                        readonly property bool isSynthesis: postKind === "synthesis"
                        readonly property bool isUser: postKind === "user"
                        readonly property var postAssignments: (modelData && modelData.assignments && modelData.assignments.length > 0) ? modelData.assignments : []
                        readonly property color badgeColor: root.kindBadgeColor(postKind)
                        color: isSynthesis
                            ? ColorUtils.mix(root.colAccentInk, root.colBoxSubtle, 0.14)
                            : (isUser ? root.colBoxElevated : root.colBoxSubtle)
                        border.width: 1
                        border.color: isSynthesis ? Qt.alpha(root.colAccentInk, 0.36) : root.colBorderSubtle

                        ColumnLayout {
                            id: postCol
                            x: 9
                            y: 7
                            width: parent.width - 18
                            spacing: 5

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 5

                                MaterialSymbol {
                                    Layout.alignment: Qt.AlignVCenter
                                    text: root.roleIcon(postCard.modelData?.role ?? postCard.modelData?.sender)
                                    iconSize: 13
                                    color: postCard.badgeColor
                                }

                                StyledText {
                                    Layout.alignment: Qt.AlignVCenter
                                    text: "#" + String(postCard.modelData?.seq ?? (postCard.index + 1))
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                    font.weight: Font.Bold
                                    color: root.colAccentInk
                                }

                                StyledText {
                                    Layout.alignment: Qt.AlignVCenter
                                    text: "@" + String(postCard.modelData?.sender ?? "coordinator")
                                    font.pixelSize: Appearance.font.pixelSize.smallest
                                    font.weight: Font.DemiBold
                                    color: root.colInk
                                }

                                StyledText {
                                    Layout.alignment: Qt.AlignVCenter
                                    text: "· " + String(postCard.modelData?.senderTitle ?? "")
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                    color: Appearance.colors.colSubtext
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                }

                                Rectangle {
                                    Layout.alignment: Qt.AlignVCenter
                                    implicitHeight: 16
                                    implicitWidth: kindLabel.implicitWidth + 10
                                    radius: 8
                                    color: Qt.alpha(postCard.badgeColor, 0.15)
                                    StyledText {
                                        id: kindLabel
                                        anchors.centerIn: parent
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        text: postCard.postKind.toUpperCase()
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                        font.weight: Font.DemiBold
                                        color: postCard.badgeColor
                                    }
                                }
                            }

                            StyledText {
                                Layout.fillWidth: true
                                text: postCard.postAssignments.length > 0
                                    ? root.briefHeaderBody(postCard.modelData?.text ?? "")
                                    : root.cleanPlainBody(postCard.modelData?.text ?? "")
                                textFormat: Text.PlainText
                                wrapMode: Text.WordWrap
                                font.pixelSize: Appearance.font.pixelSize.smaller
                                color: root.colInk
                            }

                            // Consolidated worker assignments list inside the single kickoff Brief card
                            Rectangle {
                                visible: postCard.postAssignments.length > 0
                                Layout.fillWidth: true
                                implicitHeight: assignCol.implicitHeight + 10
                                radius: 8
                                color: root.colBoxLayer
                                border.width: 1
                                border.color: root.colBorderSubtle

                                ColumnLayout {
                                    id: assignCol
                                    x: 8
                                    y: 5
                                    width: parent.width - 16
                                    spacing: 4

                                    Repeater {
                                        model: postCard.postAssignments
                                        RowLayout {
                                            id: assignRow
                                            required property var modelData
                                            Layout.fillWidth: true
                                            spacing: 5

                                            MaterialSymbol {
                                                Layout.alignment: Qt.AlignTop
                                                Layout.topMargin: 2
                                                text: String(assignRow.modelData?.icon ?? root.roleIcon(assignRow.modelData?.role))
                                                iconSize: 12
                                                color: root.colAccentInk
                                            }

                                            StyledText {
                                                Layout.fillWidth: true
                                                Layout.minimumWidth: 0
                                                text: "@" + String(assignRow.modelData?.id ?? "") + " · " + root.cleanPlainBody(assignRow.modelData?.task ?? "")
                                                textFormat: Text.PlainText
                                                wrapMode: Text.WordWrap
                                                font.pixelSize: Appearance.font.pixelSize.smallest
                                                color: Appearance.colors.colSubtext
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // =========================================================
        // TAB 2: MEMBERS (Roster, Status, Isolation & Add Worker)
        // =========================================================
        ColumnLayout {
            visible: root.activeSubTab === "members"
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 6

            ListView {
                id: membersListView
                objectName: "aquaSwarmMembersList"
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 6
                boundsBehavior: Flickable.StopAtBounds
                model: root.memberItems

                delegate: Rectangle {
                    id: memberCard
                    required property var modelData
                    required property int index
                    readonly property string memberId: String(modelData?.id ?? "")
                    readonly property string memberStatus: String(modelData?.status ?? "waiting")
                    readonly property bool isCoord: memberId === "coordinator"
                    readonly property bool isErr: memberStatus === "error" || memberStatus === "stopped"
                    readonly property string metricsText: root.formatMetrics(modelData?.toolCount, modelData?.elapsedMs)
                    objectName: "aquaSwarmMemberCard-" + memberId
                    width: membersListView.width
                    implicitHeight: memberCol.implicitHeight + 14
                    height: implicitHeight
                    radius: 11
                    color: memberStatus === "working"
                        ? ColorUtils.mix(root.colAccentInk, root.colBoxSubtle, 0.15)
                        : (isErr ? ColorUtils.mix(root.colErrorInk, root.colBoxSubtle, 0.10) : root.colBoxSubtle)
                    border.width: 1
                    border.color: memberStatus === "working"
                        ? Qt.alpha(root.colAccentInk, 0.45)
                        : (isErr ? Qt.alpha(root.colErrorInk, 0.42) : root.colBorderSubtle)

                    ColumnLayout {
                        id: memberCol
                        x: 10
                        y: 7
                        width: parent.width - 20
                        spacing: 3

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 5

                            MaterialSymbol {
                                Layout.alignment: Qt.AlignVCenter
                                text: String(memberCard.modelData?.icon ?? root.roleIcon(memberCard.modelData?.role))
                                iconSize: 15
                                color: root.statusColor(memberCard.memberStatus)
                            }

                            StyledText {
                                Layout.alignment: Qt.AlignVCenter
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: "@" + memberCard.memberId
                                elide: Text.ElideRight
                                font.pixelSize: Appearance.font.pixelSize.smaller
                                font.weight: Font.Bold
                                color: root.colInk
                            }

                            Rectangle {
                                Layout.alignment: Qt.AlignVCenter
                                implicitHeight: 18
                                implicitWidth: roLabel.implicitWidth + 8
                                radius: 9
                                color: root.colBoxElevated
                                StyledText {
                                    id: roLabel
                                    anchors.centerIn: parent
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: memberCard.modelData?.readOnly !== false ? "RO" : "RW"
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                    font.weight: Font.DemiBold
                                    color: Appearance.colors.colSubtext
                                }
                            }

                            Rectangle {
                                Layout.alignment: Qt.AlignVCenter
                                implicitHeight: 18
                                implicitWidth: mStatusText.implicitWidth + 10
                                radius: 9
                                color: Qt.alpha(root.statusColor(memberCard.memberStatus), 0.16)
                                StyledText {
                                    id: mStatusText
                                    anchors.centerIn: parent
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: memberCard.memberStatus.toUpperCase()
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                    font.weight: Font.Bold
                                    color: root.statusColor(memberCard.memberStatus)
                                }
                            }

                            RippleButton {
                                id: mentionBtn
                                visible: !memberCard.isCoord
                                Layout.alignment: Qt.AlignVCenter
                                implicitWidth: 22
                                implicitHeight: 22
                                width: 22
                                height: 22
                                leftPadding: 0
                                rightPadding: 0
                                topPadding: 0
                                bottomPadding: 0
                                buttonRadius: 11
                                colBackground: Qt.alpha(root.colAccentInk, 0.12)
                                colBackgroundHover: Qt.alpha(root.colAccentInk, 0.24)
                                onClicked: root.mentionMemberOnBoard(memberCard.memberId)
                                StyledToolTip {
                                    extraVisibleCondition: mentionBtn.buttonHovered
                                    text: "Mention @" + memberCard.memberId
                                }
                                contentItem: Item {
                                    MaterialSymbol {
                                        anchors.centerIn: parent
                                        text: "alternate_email"
                                        iconSize: 13
                                        color: root.colAccentInk
                                    }
                                }
                            }

                            RippleButton {
                                id: removeMemberBtn
                                objectName: "aquaSwarmRemoveMember-" + memberCard.memberId
                                visible: !memberCard.isCoord && memberCard.memberStatus !== "working"
                                Layout.alignment: Qt.AlignVCenter
                                implicitWidth: 22
                                implicitHeight: 22
                                width: 22
                                height: 22
                                leftPadding: 0
                                rightPadding: 0
                                topPadding: 0
                                bottomPadding: 0
                                buttonRadius: 11
                                colBackground: root.colBoxLayer
                                colBackgroundHover: Qt.alpha(root.colErrorInk, 0.20)
                                onClicked: AquaMind.removeSwarmMember(memberCard.memberId)
                                StyledToolTip {
                                    extraVisibleCondition: removeMemberBtn.buttonHovered
                                    text: "Remove @" + memberCard.memberId
                                }
                                contentItem: Item {
                                    MaterialSymbol {
                                        anchors.centerIn: parent
                                        text: "close"
                                        iconSize: 13
                                        color: root.colInkMuted
                                    }
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            visible: String(memberCard.modelData?.title ?? "").length > 0 || memberCard.metricsText.length > 0

                            StyledText {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: String(memberCard.modelData?.title ?? "")
                                elide: Text.ElideRight
                                font.pixelSize: Appearance.font.pixelSize.smallest
                                color: Appearance.colors.colSubtext
                            }

                            StyledText {
                                visible: memberCard.metricsText.length > 0
                                text: memberCard.metricsText
                                font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                color: root.colInkMuted
                            }
                        }

                        StyledText {
                            Layout.fillWidth: true
                            visible: String(memberCard.modelData?.task ?? "").length > 0
                            text: "Brief: " + root.cleanPlainBody(memberCard.modelData?.task ?? "")
                            textFormat: Text.PlainText
                            wrapMode: Text.WordWrap
                            maximumLineCount: 2
                            elide: Text.ElideRight
                            font.pixelSize: Appearance.font.pixelSize.smallest
                            color: Appearance.colors.colSubtext
                        }

                        StyledText {
                            Layout.fillWidth: true
                            visible: String(memberCard.modelData?.summary ?? "").length > 0
                            text: root.cleanPlainBody(memberCard.modelData?.summary ?? "")
                            textFormat: Text.PlainText
                            wrapMode: Text.WordWrap
                            maximumLineCount: 2
                            elide: Text.ElideRight
                            font.pixelSize: Appearance.font.pixelSize.smallest
                            color: root.colInk
                        }
                    }
                }
            }

            // Add Specialist Worker Dock (symmetric, centered uniform role pill selector across 264px..600px+)
            Rectangle {
                objectName: "aquaSwarmRoleSelector"
                Layout.fillWidth: true
                implicitHeight: addWorkerCol.implicitHeight + 16
                radius: 12
                color: root.colBoxSubtle
                border.width: 1
                border.color: root.colBorderSubtle

                ColumnLayout {
                    id: addWorkerCol
                    x: 6
                    y: 8
                    width: parent.width - 12
                    spacing: 6

                    readonly property real fontScale: Math.max(0.85, Number(Appearance.fontSizeScale || 1.0))
                    readonly property bool singleRowMode: width >= Math.round(456 * fontScale)
                    readonly property bool uniformWidthMode: width >= Math.round(244 * fontScale)
                    readonly property real chipSpacing: width >= 286 ? 5 : 3
                    readonly property real uniformChipW: singleRowMode
                        ? Math.floor((width - chipSpacing * 4) / 5)
                        : (uniformWidthMode ? Math.floor((width - chipSpacing * 2) / 3) : 0)
                    readonly property real maxCompactChipW: Math.max(64, Math.floor((width - chipSpacing * 2) * 0.42))

                    Item {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 26
                        implicitHeight: 26

                        Row {
                            id: roleTopRow
                            objectName: "aquaSwarmRoleRowTop"
                            anchors.centerIn: parent
                            spacing: addWorkerCol.chipSpacing

                            Repeater {
                                model: addWorkerCol.singleRowMode ? root.roleOptions : root.roleOptions.slice(0, 3)
                                RoleChipButton {
                                    uniformWidth: addWorkerCol.uniformChipW
                                    maxCompactWidth: addWorkerCol.maxCompactChipW
                                }
                            }
                        }
                    }

                    Item {
                        visible: !addWorkerCol.singleRowMode
                        Layout.fillWidth: true
                        Layout.preferredHeight: 26
                        implicitHeight: 26

                        Row {
                            id: roleBottomRow
                            objectName: "aquaSwarmRoleRowBottom"
                            anchors.centerIn: parent
                            spacing: addWorkerCol.chipSpacing

                            Repeater {
                                model: addWorkerCol.singleRowMode ? [] : root.roleOptions.slice(3)
                                RoleChipButton {
                                    uniformWidth: addWorkerCol.uniformChipW
                                    maxCompactWidth: addWorkerCol.maxCompactChipW
                                }
                            }
                        }
                    }

                    RippleButton {
                        id: addMemberBtn
                        objectName: "aquaSwarmAddMemberButton"
                        Layout.fillWidth: true
                        Layout.preferredHeight: 28
                        implicitHeight: 28
                        implicitWidth: addBtnRow.implicitWidth + 16
                        leftPadding: 0
                        rightPadding: 0
                        topPadding: 0
                        bottomPadding: 0
                        buttonRadius: 9
                        enabled: !AquaMind.swarmBusy
                        colBackground: Qt.alpha(root.colAccentInk, 0.16)
                        colBackgroundHover: Qt.alpha(root.colAccentInk, 0.28)
                        onClicked: root.submitNewMember()
                        StyledToolTip {
                            extraVisibleCondition: addMemberBtn.buttonHovered && !addMemberBtn.enabled
                            text: "Wait for active swarm run to finish"
                        }
                        contentItem: Item {
                            Rectangle {
                                anchors.fill: parent
                                radius: 9
                                color: "transparent"
                                border.width: 1
                                border.color: Qt.alpha(root.colAccentInk, 0.34)
                            }
                            Row {
                                id: addBtnRow
                                anchors.centerIn: parent
                                spacing: 5
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "person_add"
                                    iconSize: 13
                                    color: root.colAccentInk
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: "Add " + root.newMemberRole.charAt(0).toUpperCase() + root.newMemberRole.slice(1) + " Worker"
                                    font.pixelSize: Appearance.font.pixelSize.smallest
                                    font.weight: Font.DemiBold
                                    color: root.colAccentInk
                                }
                            }
                        }
                    }
                }
            }
        }

        // =========================================================
        // TAB 3: GRAPH (Interactive Layered DAG & Node Inspector)
        // =========================================================
        ColumnLayout {
            visible: root.activeSubTab === "graph"
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 6

            Rectangle {
                id: graphStage
                objectName: "aquaSwarmGraphStage"
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 12
                clip: true
                color: root.colBoxSubtle
                border.width: 1
                border.color: root.colBorderSubtle

                onWidthChanged: {
                    root.clampGraphPan();
                    root.requestGraphRepaint();
                }
                onHeightChanged: {
                    root.clampGraphPan();
                    root.requestGraphRepaint();
                }

                WheelHandler {
                    target: null
                    acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                    onWheel: wheel => {
                        if (wheel.angleDelta.y !== 0) {
                            root.zoomGraphAt(
                                wheel.angleDelta.y > 0 ? 1.12 : 0.89,
                                wheel.x,
                                wheel.y
                            );
                            wheel.accepted = true;
                        }
                    }
                }

                Canvas {
                    id: dagCanvas
                    objectName: "aquaSwarmGraphCanvas"
                    anchors.fill: parent
                    onVisibleChanged: {
                        if (visible)
                            root.requestGraphRepaint();
                    }

                    function samplePolyline(pts, t): var {
                        if (!pts || pts.length === 0)
                            return { x: 0, y: 0 };
                        if (pts.length === 1)
                            return pts[0];
                        let totalLen = 0;
                        const segLens = [];
                        for (let i = 0; i < pts.length - 1; ++i) {
                            const dx = pts[i + 1].x - pts[i].x;
                            const dy = pts[i + 1].y - pts[i].y;
                            const len = Math.hypot(dx, dy);
                            segLens.push(len);
                            totalLen += len;
                        }
                        if (totalLen <= 0.001)
                            return pts[0];
                        let dist = Math.max(0, Math.min(1, t)) * totalLen;
                        for (let i = 0; i < segLens.length; ++i) {
                            if (dist <= segLens[i] || i === segLens.length - 1) {
                                const frac = segLens[i] > 0.001 ? (dist / segLens[i]) : 0;
                                return {
                                    x: pts[i].x + (pts[i + 1].x - pts[i].x) * frac,
                                    y: pts[i].y + (pts[i + 1].y - pts[i].y) * frac
                                };
                            }
                            dist -= segLens[i];
                        }
                        return pts[pts.length - 1];
                    }

                    function traceRoundedPolyline(ctx, pts, radius): void {
                        if (!pts || pts.length < 2)
                            return;
                        ctx.beginPath();
                        ctx.moveTo(pts[0].x, pts[0].y);
                        for (let i = 1; i < pts.length - 1; ++i) {
                            const prev = pts[i - 1];
                            const curr = pts[i];
                            const next = pts[i + 1];
                            const d1 = Math.hypot(curr.x - prev.x, curr.y - prev.y);
                            const d2 = Math.hypot(next.x - curr.x, next.y - curr.y);
                            const r = Math.min(radius, d1 * 0.45, d2 * 0.45);
                            if (r > 0.5 && d1 > 0.5 && d2 > 0.5) {
                                const p1x = curr.x - ((curr.x - prev.x) / d1) * r;
                                const p1y = curr.y - ((curr.y - prev.y) / d1) * r;
                                const p2x = curr.x + ((next.x - curr.x) / d2) * r;
                                const p2y = curr.y + ((next.y - curr.y) / d2) * r;
                                ctx.lineTo(p1x, p1y);
                                ctx.quadraticCurveTo(curr.x, curr.y, p2x, p2y);
                            } else {
                                ctx.lineTo(curr.x, curr.y);
                            }
                        }
                        ctx.lineTo(pts[pts.length - 1].x, pts[pts.length - 1].y);
                    }

                    function drawPillLabel(ctx, cx, cy, pw, ph, labelText, strokeColor, textColor): void {
                        if (!labelText)
                            return;
                        ctx.save();
                        ctx.font = "600 9.5px sans-serif";
                        const rx = Math.round(cx - pw * 0.5);
                        const ry = Math.round(cy - ph * 0.5);
                        const r = 7;
                        ctx.beginPath();
                        ctx.moveTo(rx + r, ry);
                        ctx.lineTo(rx + pw - r, ry);
                        ctx.quadraticCurveTo(rx + pw, ry, rx + pw, ry + r);
                        ctx.lineTo(rx + pw, ry + ph - r);
                        ctx.quadraticCurveTo(rx + pw, ry + ph, rx + pw - r, ry + ph);
                        ctx.lineTo(rx + r, ry + ph);
                        ctx.quadraticCurveTo(rx, ry + ph, rx, ry + ph - r);
                        ctx.lineTo(rx, ry + r);
                        ctx.quadraticCurveTo(rx, ry, rx + r, ry);
                        ctx.closePath();
                        ctx.fillStyle = root.colBoxLayer;
                        ctx.fill();
                        ctx.lineWidth = 1;
                        ctx.strokeStyle = strokeColor;
                        ctx.stroke();
                        ctx.fillStyle = textColor;
                        ctx.textAlign = "center";
                        ctx.textBaseline = "middle";
                        ctx.fillText(labelText, cx, cy + 0.5);
                        ctx.restore();
                    }

                    onPaint: {
                        const ctx = getContext("2d");
                        ctx.clearRect(0, 0, width, height);
                        if (width <= 10 || height <= 10)
                            return;

                        const scale = root.graphScale;
                        const ox = root.graphOriginX;
                        const oy = root.graphOriginY;

                        // 1. Subtle architectural dot grid (readable on dark & light surfaces)
                        const gridStep = Math.max(14, Math.round(22 * scale));
                        const startGX = ((ox % gridStep) + gridStep) % gridStep;
                        const startGY = ((oy % gridStep) + gridStep) % gridStep;
                        ctx.save();
                        ctx.fillStyle = Qt.alpha(root.colInk, root.isLightSurface ? 0.14 : 0.085);
                        for (let gx = startGX; gx < width; gx += gridStep) {
                            for (let gy = startGY; gy < height; gy += gridStep) {
                                ctx.fillRect(gx - 0.75, gy - 0.75, 1.5, 1.5);
                            }
                        }
                        ctx.restore();

                        const layout = root.graphLayout;
                        const posMap = layout?.positions ?? ({});
                        const edges = root.graphEdges;
                        const nodes = root.graphNodes;
                        if (!Array.isArray(edges) || edges.length === 0)
                            return;

                        const nodeStatusMap = {};
                        const nodeRects = [];
                        for (let ni = 0; ni < nodes.length; ++ni) {
                            const nd = nodes[ni];
                            if (!nd || !nd.id)
                                continue;
                            const nid = String(nd.id);
                            nodeStatusMap[nid] = String(nd.status ?? "waiting").toLowerCase();
                            const p = posMap[nid];
                            if (p) {
                                nodeRects.push({
                                    x: ox + p.x * scale,
                                    y: oy + p.y * scale,
                                    w: p.w * scale,
                                    h: p.h * scale
                                });
                            }
                        }

                        const selId = root.effectiveSelectedNodeId;
                        const forwardEdges = [];
                        const returnEdges = [];
                        const outGroups = {};
                        const inGroups = {};

                        for (let j = 0; j < edges.length; ++j) {
                            const edge = edges[j];
                            const srcId = String(edge?.from ?? "");
                            const dstId = String(edge?.to ?? "");
                            const src = posMap[srcId];
                            const dst = posMap[dstId];
                            if (!src || !dst)
                                continue;
                            const isBackReport = String(edge?.kind ?? "") === "reports" || dst.tier <= src.tier;
                            const rec = { edge: edge, srcId: srcId, dstId: dstId, src: src, dst: dst, isBack: isBackReport };
                            if (isBackReport) {
                                returnEdges.push(rec);
                            } else {
                                forwardEdges.push(rec);
                                if (!outGroups[srcId])
                                    outGroups[srcId] = [];
                                outGroups[srcId].push(rec);
                                if (!inGroups[dstId])
                                    inGroups[dstId] = [];
                                inGroups[dstId].push(rec);
                            }
                        }

                        // Sort fan-out / fan-in ports left-to-right to avoid crossing port swaps & stacked arrowheads
                        const outSlotMap = {};
                        const outKeys = Object.keys(outGroups);
                        for (let ok = 0; ok < outKeys.length; ++ok) {
                            const grp = outGroups[outKeys[ok]];
                            grp.sort((a, b) => (a.dst.x - b.dst.x) || (a.dst.y - b.dst.y));
                            for (let idx = 0; idx < grp.length; ++idx)
                                outSlotMap[grp[idx].srcId + "->" + grp[idx].dstId] = { idx: idx, count: grp.length };
                        }
                        const inSlotMap = {};
                        const inKeys = Object.keys(inGroups);
                        for (let ik = 0; ik < inKeys.length; ++ik) {
                            const grp = inGroups[inKeys[ik]];
                            grp.sort((a, b) => (a.src.x - b.src.x) || (a.src.y - b.src.y));
                            for (let idx = 0; idx < grp.length; ++idx)
                                inSlotMap[grp[idx].srcId + "->" + grp[idx].dstId] = { idx: idx, count: grp.length };
                        }

                        function edgePriority(rec): number {
                            if (rec.edge?.active === true)
                                return 3;
                            if (selId.length > 0 && (rec.srcId === selId || rec.dstId === selId))
                                return 2;
                            if (rec.edge?.completed === true)
                                return 1;
                            return 0;
                        }

                        // Paint idle edges first, active/selected edges last so highlights sit cleanly on top
                        forwardEdges.sort((a, b) => edgePriority(a) - edgePriority(b));
                        returnEdges.sort((a, b) => edgePriority(a) - edgePriority(b));

                        const pendingLabels = [];
                        const ah = Math.max(5.0, 6.6 * scale);
                        const aw = Math.max(3.1, 4.0 * scale);

                        function resolveEdgeVisual(rec): var {
                            const isActive = rec.edge.active === true;
                            const isCompleted = rec.edge.completed === true;
                            const isSelectedLink = selId.length > 0 && (rec.srcId === selId || rec.dstId === selId);
                            const dstErr = nodeStatusMap[rec.dstId] === "error" || nodeStatusMap[rec.srcId] === "error";
                            let strokeCol = Qt.alpha(
                                root.colInk,
                                root.isLightSurface ? (isSelectedLink ? 0.56 : 0.30) : (isSelectedLink ? 0.50 : 0.24)
                            );
                            let fgCol = isSelectedLink ? root.colInk : root.colInkMuted;
                            let lineW = isSelectedLink ? 1.8 : 1.4;
                            if (isActive) {
                                strokeCol = Qt.alpha(root.colAccentInk, 0.94);
                                fgCol = root.colAccentInk;
                                lineW = 2.2;
                            } else if (dstErr && !isCompleted) {
                                strokeCol = Qt.alpha(root.colErrorInk, isSelectedLink ? 0.90 : 0.68);
                                fgCol = root.colErrorInk;
                                lineW = isSelectedLink ? 2.0 : 1.7;
                            } else if (isCompleted) {
                                strokeCol = Qt.alpha(root.colDone, isSelectedLink ? 0.94 : 0.74);
                                fgCol = root.colDone;
                                lineW = isSelectedLink ? 2.1 : 1.8;
                            }
                            return {
                                isActive: isActive,
                                isCompleted: isCompleted,
                                isSelectedLink: isSelectedLink,
                                strokeCol: strokeCol,
                                fgCol: fgCol,
                                lineW: lineW
                            };
                        }

                        // 2. Forward top-to-bottom smooth S-curve Bezier edges
                        for (let f = 0; f < forwardEdges.length; ++f) {
                            const rec = forwardEdges[f];
                            const src = rec.src;
                            const dst = rec.dst;
                            const vis = resolveEdgeVisual(rec);
                            const key = rec.srcId + "->" + rec.dstId;
                            const oSlot = outSlotMap[key] || { idx: 0, count: 1 };
                            const iSlot = inSlotMap[key] || { idx: 0, count: 1 };
                            const outFrac = oSlot.count > 1 ? (0.32 + 0.36 * (oSlot.idx + 0.5) / oSlot.count) : 0.5;
                            const inFrac = iSlot.count > 1 ? (0.28 + 0.44 * (iSlot.idx + 0.5) / iSlot.count) : 0.5;

                            const sx = ox + (src.x + src.w * outFrac) * scale;
                            const sy = oy + (src.y + src.h) * scale;
                            const ex = ox + (dst.x + dst.w * inFrac) * scale;
                            const ey = oy + dst.y * scale - 2;
                            const dy = Math.max(16 * scale, Math.abs(ey - sy));
                            const c1x = sx;
                            const c1y = sy + dy * 0.52;
                            const c2x = ex;
                            const c2y = ey - dy * 0.52;

                            ctx.save();
                            ctx.lineCap = "round";
                            ctx.lineJoin = "round";

                            if (vis.isActive) {
                                ctx.beginPath();
                                ctx.moveTo(sx, sy);
                                ctx.bezierCurveTo(c1x, c1y, c2x, c2y, ex, ey);
                                ctx.strokeStyle = Qt.alpha(root.colAccentInk, 0.22);
                                ctx.lineWidth = vis.lineW + 3.4;
                                ctx.stroke();
                            }

                            ctx.beginPath();
                            ctx.moveTo(sx, sy);
                            ctx.bezierCurveTo(c1x, c1y, c2x, c2y, ex, ey);
                            ctx.strokeStyle = vis.strokeCol;
                            ctx.lineWidth = vis.lineW;
                            ctx.stroke();

                            // Source port dot
                            ctx.beginPath();
                            ctx.fillStyle = vis.strokeCol;
                            ctx.arc(sx, sy, Math.max(1.7, 2.2 * scale), 0, Math.PI * 2);
                            ctx.fill();

                            // Downward arrowhead kissing destination top border
                            ctx.beginPath();
                            ctx.fillStyle = vis.strokeCol;
                            ctx.moveTo(ex, ey + 1.5);
                            ctx.lineTo(ex - aw, ey - ah);
                            ctx.lineTo(ex + aw, ey - ah);
                            ctx.closePath();
                            ctx.fill();

                            // Live traveling pulse dot on active forward edge
                            if (vis.isActive) {
                                const t = root.edgeFlowPhase;
                                const u = 1.0 - t;
                                const px = u * u * u * sx + 3 * u * u * t * c1x + 3 * u * t * t * c2x + t * t * t * ex;
                                const py = u * u * u * sy + 3 * u * u * t * c1y + 3 * u * t * t * c2y + t * t * t * ey;
                                ctx.beginPath();
                                ctx.fillStyle = Qt.alpha(root.colAccentInk, 0.30);
                                ctx.arc(px, py, Math.max(4.2, 5.4 * scale), 0, Math.PI * 2);
                                ctx.fill();
                                ctx.beginPath();
                                ctx.fillStyle = root.colAccentInk;
                                ctx.arc(px, py, Math.max(2.2, 2.7 * scale), 0, Math.PI * 2);
                                ctx.fill();
                            }

                            const lbl = String(rec.edge?.label ?? "");
                            if (lbl && (vis.isActive || vis.isSelectedLink)) {
                                const t = Math.abs(sx - ex) < 10 ? 0.44 : 0.50;
                                const u = 1.0 - t;
                                const lx = u * u * u * sx + 3 * u * u * t * c1x + 3 * u * t * t * c2x + t * t * t * ex;
                                const ly = u * u * u * sy + 3 * u * u * t * c1y + 3 * u * t * t * c2y + t * t * t * ey;
                                pendingLabels.push({
                                    x: lx,
                                    y: ly,
                                    text: lbl,
                                    priority: vis.isActive ? 3 : 2,
                                    stroke: vis.strokeCol,
                                    fg: vis.fgCol
                                });
                            }
                            ctx.restore();
                        }

                        // 3. Outer return edges (never cross sibling cards; bounded right trunk + bottom collector bus)
                        const totalRet = returnEdges.length;
                        const useBottomBus = layout?.usesBottomReturnBus === true;
                        let topReturnLabelAdded = false;
                        for (let rIdx = 0; rIdx < totalRet; ++rIdx) {
                            const rec = returnEdges[rIdx];
                            const src = rec.src;
                            const dst = rec.dst;
                            const vis = resolveEdgeVisual(rec);
                            const twoLaneOffset = totalRet === 2 ? rIdx * 10 : 0;
                            const laneWorldX = Number(layout.returnLaneBaseX ?? (src.x + src.w + 22)) + twoLaneOffset;
                            const laneX = ox + laneWorldX * scale;
                            const ex = ox + (dst.x + dst.w) * scale + 2;
                            const eyFrac = totalRet === 2 ? (0.38 + rIdx * 0.24) : 0.5;
                            const ey = oy + (dst.y + dst.h * eyFrac) * scale;

                            let pts = [];
                            let startPortX = 0;
                            let startPortY = 0;
                            if (!useBottomBus && src.slot >= (src.tierSize - 1)) {
                                startPortX = ox + (src.x + src.w) * scale;
                                startPortY = oy + (src.y + src.h * 0.5) * scale;
                                pts = [
                                    { x: startPortX, y: startPortY },
                                    { x: laneX, y: startPortY },
                                    { x: laneX, y: ey },
                                    { x: ex, y: ey }
                                ];
                            } else {
                                // Drop cleanly out of bottom port into collector bus below the tier (zero sibling crossing!)
                                startPortX = ox + (src.x + src.w * 0.5) * scale;
                                startPortY = oy + (src.y + src.h) * scale;
                                const busYWorld = Number(layout.bottomBusBaseY ?? (src.y + src.h + 16))
                                    + (totalRet === 2 ? rIdx * 6 : 0);
                                const busY = oy + busYWorld * scale;
                                pts = [
                                    { x: startPortX, y: startPortY },
                                    { x: startPortX, y: busY },
                                    { x: laneX, y: busY },
                                    { x: laneX, y: ey },
                                    { x: ex, y: ey }
                                ];
                            }

                            ctx.save();
                            ctx.lineCap = "round";
                            ctx.lineJoin = "round";
                            const cornerR = Math.max(6, 12 * scale);

                            if (vis.isActive) {
                                traceRoundedPolyline(ctx, pts, cornerR);
                                ctx.strokeStyle = Qt.alpha(root.colAccentInk, 0.22);
                                ctx.lineWidth = vis.lineW + 3.4;
                                ctx.stroke();
                            }

                            traceRoundedPolyline(ctx, pts, cornerR);
                            if (!vis.isActive && !vis.isCompleted)
                                ctx.setLineDash([5, 4]);
                            ctx.strokeStyle = vis.strokeCol;
                            ctx.lineWidth = vis.lineW;
                            ctx.stroke();
                            ctx.setLineDash([]);

                            // Start port dot
                            ctx.beginPath();
                            ctx.fillStyle = vis.strokeCol;
                            ctx.arc(startPortX, startPortY, Math.max(1.7, 2.2 * scale), 0, Math.PI * 2);
                            ctx.fill();

                            // Left-pointing arrowhead into coordinator right edge
                            ctx.beginPath();
                            ctx.fillStyle = vis.strokeCol;
                            ctx.moveTo(ex - 1, ey);
                            ctx.lineTo(ex + ah, ey - aw);
                            ctx.lineTo(ex + ah, ey + aw);
                            ctx.closePath();
                            ctx.fill();

                            // Active traveling pulse dot smoothly riding the return polyline
                            if (vis.isActive) {
                                const pt = samplePolyline(pts, root.edgeFlowPhase);
                                ctx.beginPath();
                                ctx.fillStyle = Qt.alpha(root.colAccentInk, 0.30);
                                ctx.arc(pt.x, pt.y, Math.max(4.2, 5.4 * scale), 0, Math.PI * 2);
                                ctx.fill();
                                ctx.beginPath();
                                ctx.fillStyle = root.colAccentInk;
                                ctx.arc(pt.x, pt.y, Math.max(2.2, 2.7 * scale), 0, Math.PI * 2);
                                ctx.fill();
                            }

                            const lbl = String(rec.edge?.label ?? "");
                            // Highest-priority return edge is last in sorted returnEdges -> place single clean pill on outer trunk
                            const isTopReturn = (rIdx === totalRet - 1);
                            if (lbl && isTopReturn && !topReturnLabelAdded) {
                                topReturnLabelAdded = true;
                                const trunkBottomY = pts[pts.length - 3].y;
                                const trunkTopY = pts[pts.length - 2].y;
                                const spanY = trunkBottomY - trunkTopY;
                                pendingLabels.push({
                                    x: laneX,
                                    y: trunkTopY + spanY * 0.82,
                                    altYs: [trunkTopY + spanY * 0.18, trunkTopY + spanY * 0.52],
                                    text: lbl,
                                    priority: vis.isActive ? 3 : 1,
                                    stroke: vis.strokeCol,
                                    fg: vis.fgCol
                                });
                            }
                            ctx.restore();
                        }

                        // 4. Paint edge pill labels on top with exact measured-width & node-card collision avoidance
                        ctx.save();
                        ctx.font = "600 9.5px sans-serif";
                        pendingLabels.sort((a, b) => Number(b.priority ?? 0) - Number(a.priority ?? 0));
                        const placedLabels = [];
                        for (let k = 0; k < pendingLabels.length; ++k) {
                            const pl = pendingLabels[k];
                            const pw = Math.ceil(ctx.measureText(pl.text).width) + 12;
                            const ph = 15;
                            const cx = Math.max(pw * 0.5 + 4, Math.min(width - pw * 0.5 - 4, pl.x));
                            const candYs = [pl.y].concat(Array.isArray(pl.altYs) ? pl.altYs : []);
                            let chosenCy = -1;
                            for (let ci = 0; ci < candYs.length; ++ci) {
                                const cy = Math.max(root.graphHudTop + ph * 0.5 + 2, Math.min(height - ph * 0.5 - 4, candYs[ci]));
                                let collides = false;
                                for (let p = 0; p < placedLabels.length; ++p) {
                                    const prev = placedLabels[p];
                                    if (Math.abs(cx - prev.x) < (pw + prev.pw) * 0.5 + 8 && Math.abs(cy - prev.y) < ph + 5) {
                                        collides = true;
                                        break;
                                    }
                                }
                                if (!collides) {
                                    const rx = cx - pw * 0.5;
                                    const ry = cy - ph * 0.5;
                                    for (let nr = 0; nr < nodeRects.length; ++nr) {
                                        const box = nodeRects[nr];
                                        if (rx < box.x + box.w + 2 && rx + pw > box.x - 2
                                            && ry < box.y + box.h + 2 && ry + ph > box.y - 2) {
                                            collides = true;
                                            break;
                                        }
                                    }
                                }
                                if (!collides) {
                                    chosenCy = cy;
                                    break;
                                }
                            }
                            if (chosenCy < 0)
                                continue;
                            placedLabels.push({ x: cx, y: chosenCy, pw: pw, ph: ph });
                            drawPillLabel(ctx, cx, chosenCy, pw, ph, pl.text, pl.stroke, pl.fg);
                        }
                        ctx.restore();
                    }
                }

                // Drag-to-pan + double-click-to-fit background handler (bounded so graph stays visible)
                MouseArea {
                    id: graphPanArea
                    anchors.fill: parent
                    acceptedButtons: Qt.LeftButton
                    cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                    property real lastX: 0
                    property real lastY: 0
                    onPressed: mouse => {
                        lastX = mouse.x;
                        lastY = mouse.y;
                    }
                    onPositionChanged: mouse => {
                        if (!pressed)
                            return;
                        root.panGraphBy(mouse.x - lastX, mouse.y - lastY);
                        lastX = mouse.x;
                        lastY = mouse.y;
                    }
                    onDoubleClicked: root.resetGraphView()
                }

                // Scaled World-Space Node Viewport (exact alignment with dagCanvas edges)
                Item {
                    id: worldViewport
                    objectName: "aquaSwarmGraphViewport"
                    x: root.graphOriginX
                    y: root.graphOriginY
                    width: Number(root.graphLayout?.worldW ?? 166)
                    height: Number(root.graphLayout?.worldH ?? 88)
                    transformOrigin: Item.TopLeft
                    scale: root.graphScale

                    Repeater {
                        model: root.graphNodes
                        Rectangle {
                            id: dagNodeCard
                            required property var modelData
                            required property int index
                            readonly property string nodeId: String(modelData?.id ?? "")
                            readonly property string nodeStatus: String(modelData?.status ?? "waiting")
                            readonly property bool isSelected: root.effectiveSelectedNodeId === nodeId
                            readonly property bool isWorking: nodeStatus === "working"
                            readonly property bool isError: nodeStatus === "error" || nodeStatus === "stopped"
                            readonly property var geom: root.nodeGeometry(modelData, graphStage.width, graphStage.height)
                            objectName: "aquaSwarmGraphNode-" + nodeId
                            x: geom.x
                            y: geom.y
                            width: geom.w
                            height: geom.h
                            radius: 11
                            color: isSelected
                                ? ColorUtils.mix(root.colAccentInk, root.colNodeCardSurface, 0.22)
                                : (isWorking
                                    ? ColorUtils.mix(root.colAccentInk, root.colNodeCardSurface, 0.13)
                                    : (isError
                                        ? ColorUtils.mix(root.colErrorInk, root.colNodeCardSurface, 0.12)
                                        : root.colNodeCardSurface))
                            border.width: isSelected || isWorking || isError ? 1.6 : 1
                            border.color: isSelected
                                ? root.colAccentInk
                                : (isWorking
                                    ? Qt.alpha(root.colAccentInk, 0.72)
                                    : (isError
                                        ? Qt.alpha(root.colErrorInk, 0.65)
                                        : (nodeStatus === "done"
                                            ? Qt.alpha(root.colDone, 0.55)
                                            : root.colBorderMedium)))

                            ColumnLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 8
                                anchors.rightMargin: 8
                                anchors.topMargin: 6
                                anchors.bottomMargin: 6
                                spacing: 2

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 4

                                    MaterialSymbol {
                                        Layout.alignment: Qt.AlignVCenter
                                        text: String(dagNodeCard.modelData?.icon ?? root.roleIcon(dagNodeCard.modelData?.role))
                                        iconSize: 13
                                        color: root.statusColor(dagNodeCard.nodeStatus)
                                    }

                                    StyledText {
                                        id: nodeIdLabel
                                        objectName: "aquaSwarmGraphNodeLabel-" + dagNodeCard.nodeId
                                        Layout.alignment: Qt.AlignVCenter
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        text: String(dagNodeCard.modelData?.label || dagNodeCard.nodeId)
                                        elide: Text.ElideRight
                                        maximumLineCount: 1
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                        font.weight: Font.Bold
                                        color: root.colInk
                                    }

                                    Rectangle {
                                        Layout.alignment: Qt.AlignVCenter
                                        Layout.preferredWidth: 7
                                        Layout.preferredHeight: 7
                                        radius: 3.5
                                        color: root.statusColor(dagNodeCard.nodeStatus)
                                    }
                                }

                                StyledText {
                                    id: nodeTitleLabel
                                    objectName: "aquaSwarmGraphNodeTitle-" + dagNodeCard.nodeId
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    text: String(dagNodeCard.modelData?.title ?? "")
                                    elide: Text.ElideRight
                                    maximumLineCount: 1
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                    color: Appearance.colors.colSubtext
                                }

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 4

                                    Rectangle {
                                        Layout.alignment: Qt.AlignVCenter
                                        implicitHeight: 14
                                        implicitWidth: nodeStatusPillText.implicitWidth + 8
                                        radius: 7
                                        color: Qt.alpha(root.statusColor(dagNodeCard.nodeStatus), 0.16)
                                        StyledText {
                                            id: nodeStatusPillText
                                            anchors.centerIn: parent
                                            horizontalAlignment: Text.AlignHCenter
                                            verticalAlignment: Text.AlignVCenter
                                            text: dagNodeCard.nodeStatus.toUpperCase()
                                            font.pixelSize: Appearance.font.pixelSize.smallest - 3
                                            font.weight: Font.Bold
                                            color: root.statusColor(dagNodeCard.nodeStatus)
                                        }
                                    }

                                    Rectangle {
                                        Layout.alignment: Qt.AlignVCenter
                                        implicitHeight: 14
                                        implicitWidth: nodePermText.implicitWidth + 8
                                        radius: 7
                                        color: root.colChipSurface
                                        border.width: 1
                                        border.color: root.colBorderSubtle
                                        StyledText {
                                            id: nodePermText
                                            anchors.centerIn: parent
                                            horizontalAlignment: Text.AlignHCenter
                                            verticalAlignment: Text.AlignVCenter
                                            text: dagNodeCard.modelData?.readOnly !== false ? "RO" : "RW"
                                            font.pixelSize: Appearance.font.pixelSize.smallest - 3
                                            font.weight: Font.DemiBold
                                            color: Appearance.colors.colSubtext
                                        }
                                    }

                                    Item { Layout.fillWidth: true }

                                    StyledText {
                                        Layout.alignment: Qt.AlignVCenter
                                        visible: Number(dagNodeCard.modelData?.toolCount ?? 0) > 0
                                        text: String(dagNodeCard.modelData?.toolCount ?? 0) + "t"
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 3
                                        color: root.colInkMuted
                                    }
                                }
                            }

                            MouseArea {
                                id: nodeMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                acceptedButtons: Qt.LeftButton
                                cursorShape: dragging ? Qt.ClosedHandCursor : Qt.PointingHandCursor
                                property bool dragging: false
                                property real pressStageX: 0
                                property real pressStageY: 0
                                property real lastStageX: 0
                                property real lastStageY: 0
                                onPressed: mouse => {
                                    const pt = nodeMouse.mapToItem(graphStage, mouse.x, mouse.y);
                                    pressStageX = pt.x;
                                    pressStageY = pt.y;
                                    lastStageX = pt.x;
                                    lastStageY = pt.y;
                                    dragging = false;
                                }
                                onPositionChanged: mouse => {
                                    if (!pressed)
                                        return;
                                    const pt = nodeMouse.mapToItem(graphStage, mouse.x, mouse.y);
                                    if (!dragging && Math.hypot(pt.x - pressStageX, pt.y - pressStageY) >= 5)
                                        dragging = true;
                                    if (dragging) {
                                        root.panGraphBy(pt.x - lastStageX, pt.y - lastStageY);
                                        lastStageX = pt.x;
                                        lastStageY = pt.y;
                                    }
                                }
                                onReleased: {
                                    if (!dragging)
                                        root.selectedNodeId = dagNodeCard.nodeId;
                                    dragging = false;
                                }
                                onCanceled: dragging = false
                                onDoubleClicked: root.resetGraphView()
                            }

                            StyledToolTip {
                                extraVisibleCondition: nodeMouse.containsMouse && !nodeMouse.dragging
                                text: "@" + dagNodeCard.nodeId
                                    + (String(dagNodeCard.modelData?.title ?? "").length > 0 ? (" · " + String(dagNodeCard.modelData.title)) : "")
                                    + " (" + dagNodeCard.nodeStatus.toUpperCase() + ")"
                            }
                        }
                    }
                }

                // Top-left Compact Graph Topology Summary Pill
                Rectangle {
                    z: 4
                    anchors.top: parent.top
                    anchors.left: parent.left
                    anchors.topMargin: 7
                    anchors.leftMargin: 8
                    height: 22
                    width: graphMetaRow.implicitWidth + 14
                    radius: 11
                    color: root.colBoxLayer
                    border.width: 1
                    border.color: root.colBorderSubtle

                    Row {
                        id: graphMetaRow
                        anchors.centerIn: parent
                        spacing: 5

                        Rectangle {
                            anchors.verticalCenter: parent.verticalCenter
                            width: 6
                            height: 6
                            radius: 3
                            color: root.statusColor(root.swarmStatus)
                        }

                        StyledText {
                            anchors.verticalCenter: parent.verticalCenter
                            text: root.graphNodes.length
                                + (root.graphNodes.length === 1 ? " node" : " nodes")
                                + " · "
                                + Number(root.graphLayout?.validEdgeCount ?? 0)
                                + (Number(root.graphLayout?.validEdgeCount ?? 0) === 1 ? " link" : " links")
                            font.pixelSize: Appearance.font.pixelSize.smallest - 2
                            font.weight: Font.Medium
                            color: Appearance.colors.colSubtext
                        }
                    }
                }

                // Top-right Compact Graph Zoom & Fit Toolbar
                Rectangle {
                    z: 4
                    anchors.top: parent.top
                    anchors.right: parent.right
                    anchors.topMargin: 7
                    anchors.rightMargin: 8
                    height: 22
                    width: zoomBarRow.implicitWidth + 4
                    radius: 11
                    color: root.colBoxLayer
                    border.width: 1
                    border.color: root.colBorderSubtle

                    Row {
                        id: zoomBarRow
                        anchors.centerIn: parent
                        spacing: 1

                        RippleButton {
                            id: zoomOutBtn
                            objectName: "aquaSwarmGraphZoomOutBtn"
                            width: 20
                            height: 18
                            implicitWidth: 20
                            implicitHeight: 18
                            leftPadding: 0
                            rightPadding: 0
                            topPadding: 0
                            bottomPadding: 0
                            buttonRadius: 9
                            focusPolicy: Qt.NoFocus
                            colBackground: "transparent"
                            colBackgroundHover: Qt.alpha(root.colAccentInk, 0.18)
                            onClicked: root.zoomGraphBy(0.86)
                            StyledToolTip {
                                extraVisibleCondition: zoomOutBtn.buttonHovered
                                text: "Zoom out"
                            }
                            contentItem: Item {
                                MaterialSymbol {
                                    anchors.centerIn: parent
                                    text: "remove"
                                    iconSize: 12
                                    color: root.colInkMuted
                                }
                            }
                        }

                        RippleButton {
                            id: zoomFitBtn
                            objectName: "aquaSwarmGraphFitBtn"
                            width: Math.max(34, zoomPctText.implicitWidth + 10)
                            height: 18
                            implicitWidth: width
                            implicitHeight: 18
                            leftPadding: 0
                            rightPadding: 0
                            topPadding: 0
                            bottomPadding: 0
                            buttonRadius: 9
                            focusPolicy: Qt.NoFocus
                            colBackground: "transparent"
                            colBackgroundHover: Qt.alpha(root.colAccentInk, 0.18)
                            onClicked: root.resetGraphView()
                            StyledToolTip {
                                extraVisibleCondition: zoomFitBtn.buttonHovered
                                text: "Fit graph to view"
                            }
                            contentItem: Item {
                                StyledText {
                                    id: zoomPctText
                                    anchors.centerIn: parent
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: Math.round(root.graphScale * 100) + "%"
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                    font.weight: Font.DemiBold
                                    color: root.colInk
                                }
                            }
                        }

                        RippleButton {
                            id: zoomInBtn
                            objectName: "aquaSwarmGraphZoomInBtn"
                            width: 20
                            height: 18
                            implicitWidth: 20
                            implicitHeight: 18
                            leftPadding: 0
                            rightPadding: 0
                            topPadding: 0
                            bottomPadding: 0
                            buttonRadius: 9
                            focusPolicy: Qt.NoFocus
                            colBackground: "transparent"
                            colBackgroundHover: Qt.alpha(root.colAccentInk, 0.18)
                            onClicked: root.zoomGraphBy(1.16)
                            StyledToolTip {
                                extraVisibleCondition: zoomInBtn.buttonHovered
                                text: "Zoom in"
                            }
                            contentItem: Item {
                                MaterialSymbol {
                                    anchors.centerIn: parent
                                    text: "add"
                                    iconSize: 12
                                    color: root.colInkMuted
                                }
                            }
                        }
                    }
                }
            }

            // Selected Node Inspector Strip (responsive across 264px..600px+, zero horizontal overflow)
            Rectangle {
                id: graphInspector
                objectName: "aquaSwarmGraphInspector"
                Layout.fillWidth: true
                visible: root.selectedNodeObj !== null
                clip: true
                implicitHeight: inspectorCol.implicitHeight + 14
                radius: 11
                color: root.colBoxSubtle
                border.width: 1
                border.color: root.colBorderSubtle

                ColumnLayout {
                    id: inspectorCol
                    x: 10
                    y: 7
                    width: parent.width - 20
                    spacing: 4

                    readonly property string selId: String(root.selectedNodeObj?.id ?? "coordinator")
                    readonly property bool isWorker: selId.length > 0 && selId !== "coordinator"
                    readonly property bool compactInspector: width < 282
                    readonly property string selStatus: String(root.selectedNodeObj?.status ?? "waiting")
                    readonly property string selMetrics: root.formatMetrics(root.selectedNodeObj?.toolCount, root.selectedNodeObj?.elapsedMs)

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 5

                        MaterialSymbol {
                            Layout.alignment: Qt.AlignVCenter
                            text: String(root.selectedNodeObj?.icon ?? root.roleIcon(root.selectedNodeObj?.role))
                            iconSize: 14
                            color: root.statusColor(inspectorCol.selStatus)
                        }

                        StyledText {
                            Layout.alignment: Qt.AlignVCenter
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            text: "@" + inspectorCol.selId
                            elide: Text.ElideRight
                            maximumLineCount: 1
                            font.pixelSize: Appearance.font.pixelSize.smaller
                            font.weight: Font.Bold
                            color: root.colAccentInk
                        }

                        Rectangle {
                            Layout.alignment: Qt.AlignVCenter
                            implicitHeight: 16
                            implicitWidth: inspStatusLabel.implicitWidth + 8
                            radius: 8
                            color: Qt.alpha(root.statusColor(inspectorCol.selStatus), 0.16)
                            StyledText {
                                id: inspStatusLabel
                                anchors.centerIn: parent
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                                text: inspectorCol.selStatus.toUpperCase()
                                font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                font.weight: Font.Bold
                                color: root.statusColor(inspectorCol.selStatus)
                            }
                        }

                        RippleButton {
                            visible: inspectorCol.isWorker && !inspectorCol.compactInspector
                            objectName: visible ? "aquaSwarmRetryNodeButton" : ""
                            Layout.alignment: Qt.AlignVCenter
                            implicitHeight: 22
                            implicitWidth: retryWorkerLabel.implicitWidth + 14
                            width: implicitWidth
                            height: 22
                            leftPadding: 0
                            rightPadding: 0
                            topPadding: 0
                            bottomPadding: 0
                            buttonRadius: 11
                            focusPolicy: Qt.NoFocus
                            colBackground: root.colBoxLayer
                            colBackgroundHover: Qt.alpha(root.colAccentInk, 0.20)
                            onClicked: root.retryNodeOnBoard(
                                inspectorCol.selId,
                                String(root.selectedNodeObj?.task ?? "")
                            )
                            contentItem: Item {
                                StyledText {
                                    id: retryWorkerLabel
                                    anchors.centerIn: parent
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: "Retry"
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                    font.weight: Font.DemiBold
                                    color: root.colInk
                                }
                            }
                        }

                        RippleButton {
                            visible: inspectorCol.isWorker && !inspectorCol.compactInspector
                            objectName: visible ? "aquaSwarmMessageNodeButton" : ""
                            Layout.alignment: Qt.AlignVCenter
                            implicitHeight: 22
                            implicitWidth: msgWorkerLabel.implicitWidth + 16
                            width: implicitWidth
                            height: 22
                            leftPadding: 0
                            rightPadding: 0
                            topPadding: 0
                            bottomPadding: 0
                            buttonRadius: 11
                            focusPolicy: Qt.NoFocus
                            colBackground: Qt.alpha(root.colAccentInk, 0.16)
                            colBackgroundHover: Qt.alpha(root.colAccentInk, 0.26)
                            onClicked: root.mentionMemberOnBoard(inspectorCol.selId)
                            contentItem: Item {
                                StyledText {
                                    id: msgWorkerLabel
                                    anchors.centerIn: parent
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: "@Message"
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                    font.weight: Font.DemiBold
                                    color: root.colAccentInk
                                }
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        StyledText {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            text: String(root.selectedNodeObj?.title ?? "")
                                + " · " + (root.selectedNodeObj?.readOnly !== false ? "Read-Only" : "Read-Write")
                            elide: Text.ElideRight
                            maximumLineCount: 1
                            font.pixelSize: Appearance.font.pixelSize.smallest
                            color: Appearance.colors.colSubtext
                        }

                        StyledText {
                            visible: inspectorCol.selMetrics.length > 0
                            text: inspectorCol.selMetrics
                            font.pixelSize: Appearance.font.pixelSize.smallest - 1
                            color: root.colInkMuted
                        }
                    }

                    StyledText {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: root.cleanPlainBody(root.selectedNodeObj?.summary || root.selectedNodeObj?.task || "/swarm ready.")
                        textFormat: Text.PlainText
                        wrapMode: Text.WordWrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                        font.pixelSize: Appearance.font.pixelSize.smallest
                        color: root.colInk
                    }

                    // Compact action row at narrow widths (< 282px inner width) so Retry & @Message never clip
                    RowLayout {
                        visible: inspectorCol.isWorker && inspectorCol.compactInspector
                        Layout.fillWidth: true
                        spacing: 6

                        RippleButton {
                            visible: inspectorCol.isWorker && inspectorCol.compactInspector
                            objectName: visible ? "aquaSwarmRetryNodeButton" : ""
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            Layout.preferredHeight: 22
                            implicitHeight: 22
                            leftPadding: 0
                            rightPadding: 0
                            topPadding: 0
                            bottomPadding: 0
                            buttonRadius: 11
                            focusPolicy: Qt.NoFocus
                            colBackground: root.colBoxLayer
                            colBackgroundHover: Qt.alpha(root.colAccentInk, 0.20)
                            onClicked: root.retryNodeOnBoard(
                                inspectorCol.selId,
                                String(root.selectedNodeObj?.task ?? "")
                            )
                            contentItem: Item {
                                StyledText {
                                    anchors.centerIn: parent
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: "Retry"
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                    font.weight: Font.DemiBold
                                    color: root.colInk
                                }
                            }
                        }

                        RippleButton {
                            visible: inspectorCol.isWorker && inspectorCol.compactInspector
                            objectName: visible ? "aquaSwarmMessageNodeButton" : ""
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            Layout.preferredHeight: 22
                            implicitHeight: 22
                            leftPadding: 0
                            rightPadding: 0
                            topPadding: 0
                            bottomPadding: 0
                            buttonRadius: 11
                            focusPolicy: Qt.NoFocus
                            colBackground: Qt.alpha(root.colAccentInk, 0.16)
                            colBackgroundHover: Qt.alpha(root.colAccentInk, 0.26)
                            onClicked: root.mentionMemberOnBoard(inspectorCol.selId)
                            contentItem: Item {
                                StyledText {
                                    anchors.centerIn: parent
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: "@Message"
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                    font.weight: Font.DemiBold
                                    color: root.colAccentInk
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
