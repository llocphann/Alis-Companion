pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import Quickshell
import Quickshell.Wayland
import qs.services
import "../../../services"
import qs.modules.common
import qs.modules.common.functions
import qs.modules.common.widgets
import qs.modules.abyss.looks
import qs.modules.settings
import "CompanionCast.js" as Cast
import "a2ui"
import "a2ui/A2uiDataModel.js" as A2ui

// One question offers one choice row. Only explicit chat requests input focus.
Item {
    id: root
    objectName: embeddedMode ? "aquaCompanionEmbeddedCloud" : "aquaTalkCloud"
    property Item actor: null
    property real outputWidth: 420
    property real outputHeight: 680
    property real topSafeInset: 14
    property real bottomSafeInset: 14
    property bool desktopHasWindows: false
    property bool actorHoveredOverride: false
    readonly property bool actorCurrentlyHovered: Boolean(root.actor && root.actor.hovered) || root.actorHoveredOverride
    property bool mascotPointerOccluded: false
    property bool mascotRevealPinned: false
    property real _lastOcclusionDist: -1
    property double _lastOcclusionTripMs: 0
    property bool mascotDitherShaderError: false
    property bool _pendingFocusSidebarSearch: false
    property bool allowed: false
    property bool sidebarOpen: false
    property bool embeddedMode: false
    readonly property bool isMascotBubble: !root.embeddedMode && !root.editing && !AquaMind.contextOpen && !root.pocketOpen && !root.wardrobeOpen && AquaMind.source === "mascot" && AquaMind.text.length > 0
    function isBottomInputWindow(appId, title): bool {
        const a = String(appId ?? "").trim().toLowerCase();
        const t = String(title ?? "").trim().toLowerCase();
        if (/(?:discord|vesktop|webcord|telegram|ayugram|slack|element|signal|ferdium|beeper|caprine|whatsapp|zalo|messenger|teams|zulip|mattermost|cinny)/.test(a))
            return true;
        if (/(?:foot|kitty|alacritty|wezterm|ghostty|konsole|gnome-terminal|rio|xterm)/.test(a) || a === "st")
            return true;
        if (/(?:code|code-oss|vscodium|cursor|windsurf|antigravity|zed|neovide|jetbrains)/.test(a))
            return true;
        if (/(?:messenger|discord|slack|telegram|whatsapp|zalo|chatgpt|claude|gemini|perplexity|deepseek|grok|copilot|messages for web)/.test(t))
            return true;
        return false;
    }
    readonly property bool activeWindowHasBottomInput: {
        const niriWin = (typeof NiriService !== "undefined" && NiriService) ? NiriService.activeWindow : null;
        const wlTop = (typeof ToplevelManager !== "undefined" && ToplevelManager) ? ToplevelManager.activeToplevel : null;
        const app = String(niriWin?.app_id ?? wlTop?.appId ?? "");
        const title = String(niriWin?.title ?? wlTop?.title ?? "");
        return root.isBottomInputWindow(app, title);
    }
    readonly property string actorEdge: String(actor?.edge ?? "bottom")
    readonly property bool mascotOcclusionAvailable: root.isMascotBubble && AquaMind.ambientOcclusionFade && (root.desktopHasWindows || root.activeWindowHasBottomInput || AquaMind.ambientBubbleClickThrough)
    readonly property real mascotOcclusionTarget: {
        if (!root.isMascotBubble || root.mascotRevealPinned)
            return 0.0;
        if (root.mascotOcclusionAvailable && root.mascotPointerOccluded)
            return 0.86;
        if ((root.mascotOcclusionAvailable && root.activeWindowHasBottomInput) || AquaMind.ambientBubbleClickThrough)
            return 0.44;
        return 0.0;
    }
    property real mascotOcclusionProgress: root.mascotOcclusionTarget
    Behavior on mascotOcclusionProgress {
        enabled: Appearance.animationsEnabled && root.visible
        NumberAnimation {
            duration: 180
            easing.type: Easing.OutCubic
        }
    }
    readonly property bool mascotPassThrough: root.isMascotBubble && !root.mascotRevealPinned && (AquaMind.ambientBubbleClickThrough || (root.mascotOcclusionAvailable && (root.activeWindowHasBottomInput || root.mascotPointerOccluded)))
    readonly property bool mascotDitherShaderActive: root.isMascotBubble && root.mascotOcclusionProgress > 0.01 && Appearance.effectsEnabled && !root.mascotDitherShaderError && GraphicsInfo.api !== GraphicsInfo.Software && AbyssRenderPolicy.aquaQuality !== "performance"
    Timer {
        id: mascotRevealReleaseTimer
        interval: 650
        repeat: false
        onTriggered: if (!root.actorCurrentlyHovered && !root.cloudHovered)
            root.mascotRevealPinned = false
    }
    Timer {
        id: mascotOcclusionSafetyTimer
        interval: 4500
        repeat: false
        onTriggered: {
            root.mascotPointerOccluded = false;
            root._lastOcclusionDist = -1;
        }
    }
    function _syncMascotExpiryPause(): void {
        if (!root.editing && AquaMind.source === "mascot")
            AquaMind.pauseMascotExpiry(root.mascotRevealPinned || (!root.mascotPassThrough && root.cloudHovered));
    }
    function notifyOcclusionPointer(sceneX, sceneY): void {
        if (!root.visible || !root.mascotOcclusionAvailable || root.mascotRevealPinned || root.actorCurrentlyHovered)
            return;
        if (root.actor) {
            const al = root.actorVisualLeft - 4;
            const ar = root.actorVisualLeft + root.actorVisualWidth + 4;
            const at = root.actorVisualTop - 4;
            const ab = root.actorVisualBottom + 4;
            if (sceneX >= al && sceneX <= ar && sceneY >= at && sceneY <= ab)
                return;
        }
        const cx = Math.max(root.x, Math.min(sceneX, root.x + root.width));
        const cy = Math.max(root.y, Math.min(sceneY, root.y + root.height));
        const dist = Math.hypot(sceneX - cx, sceneY - cy);
        const now = Date.now();
        if (dist <= 8) {
            root.mascotPointerOccluded = true;
            root._lastOcclusionDist = dist;
            root._lastOcclusionTripMs = now;
            mascotOcclusionSafetyTimer.restart();
        } else if (dist <= 24) {
            if (!root.mascotPointerOccluded) {
                root.mascotPointerOccluded = true;
                root._lastOcclusionDist = dist;
                root._lastOcclusionTripMs = now;
                mascotOcclusionSafetyTimer.restart();
            } else if ((now - root._lastOcclusionTripMs) >= 220 && (root._lastOcclusionDist < 0 || dist > root._lastOcclusionDist + 2.5)) {
                root.mascotPointerOccluded = false;
                root._lastOcclusionDist = -1;
                mascotOcclusionSafetyTimer.stop();
            } else {
                root._lastOcclusionDist = dist;
            }
        } else {
            if (root.mascotPointerOccluded) {
                root.mascotPointerOccluded = false;
                mascotOcclusionSafetyTimer.stop();
            }
            root._lastOcclusionDist = -1;
        }
    }
    onActorCurrentlyHoveredChanged: {
        if (root.isMascotBubble && root.actorCurrentlyHovered) {
            root.mascotRevealPinned = true;
            root.mascotPointerOccluded = false;
            mascotRevealReleaseTimer.stop();
            mascotOcclusionSafetyTimer.stop();
        } else if (root.mascotRevealPinned && !root.cloudHovered) {
            mascotRevealReleaseTimer.interval = 650;
            mascotRevealReleaseTimer.restart();
        }
    }
    onMascotRevealPinnedChanged: root._syncMascotExpiryPause()
    onIsMascotBubbleChanged: {
        if (!isMascotBubble) {
            root.mascotPointerOccluded = false;
            root.mascotRevealPinned = false;
            root._lastOcclusionDist = -1;
            mascotRevealReleaseTimer.stop();
            mascotOcclusionSafetyTimer.stop();
        }
    }
    readonly property alias inputField: message
    readonly property bool hasSidebarInputFocus: chatSidebarLoader.active && Boolean(chatSidebarLoader.item?.hasActiveInputFocus)
    property bool wantsKeyboardFocus: false
    property bool swarmOpen: false
    property bool wardrobeOpen: false
    property bool _destroyed: false
    Component.onDestruction: _destroyed = true
    readonly property AquaSwarmPane activeSwarmPane: (root.visible && swarmPaneLoader.active) ? (swarmPaneLoader.item as AquaSwarmPane) : null
    readonly property bool hasSwarmInputFocus: Boolean(activeSwarmPane && activeSwarmPane.visible && activeSwarmPane.hasActiveInputFocus)
    readonly property AquaWardrobePane activeWardrobePane: (root.visible && wardrobePaneLoader.active) ? (wardrobePaneLoader.item as AquaWardrobePane) : null
    readonly property Item wardrobePaneItem: (activeWardrobePane && activeWardrobePane.visible) ? activeWardrobePane : null
    readonly property bool wardrobePaneHovered: Boolean(activeWardrobePane && activeWardrobePane.visible && activeWardrobePane.hovered)
    readonly property bool hasWardrobeInputFocus: Boolean(activeWardrobePane && activeWardrobePane.visible && activeWardrobePane.hasActiveInputFocus)
    property int focusedA2uiInputCount: 0
    readonly property bool hasA2uiInputFocus: focusedA2uiInputCount > 0
    readonly property bool hasActiveTextInputFocus: message.activeFocus || sudoPasswordField.activeFocus || editorTextArea.activeFocus || clarificationCustomField.activeFocus || chatWeightField.activeFocus || root.hasSidebarInputFocus || root.hasSwarmInputFocus || root.hasWardrobeInputFocus || root.hasA2uiInputFocus || root.anySelectableTextFocused || root.voiceStageActive
    readonly property bool keyboardFocusActive: root.visible && (root.wantsKeyboardFocus || root.hasActiveTextInputFocus)
    readonly property bool cloudHovered: root.visible && talkCloudHover.hovered
    readonly property AquaPocketPane activePocketPane: (root.visible && pocketPaneLoader.active) ? (pocketPaneLoader.item as AquaPocketPane) : null
    readonly property Item pocketPaneItem: (activePocketPane && activePocketPane.visible) ? activePocketPane : null
    readonly property bool pocketPaneHovered: Boolean(activePocketPane && activePocketPane.visible && activePocketPane.hovered)
    readonly property bool popupOpen: root.visible && !root.embeddedMode && (root.panelMode || root.editing || root.swarmOpen || root.pocketOpen || root.wardrobeOpen || AquaMind.conversationOpen || AquaMind.contextOpen || root.voiceStageActive || AquaMind.text.length > 0)
    PointHandler {
        id: talkCloudFocusTap
        acceptedButtons: Qt.AllButtons
        onActiveChanged: {
            if (active && root.visible && !root.embeddedMode) {
                if (!root.editing && AquaMind.source === "mascot") {
                    if ((mascotActionChipRow.visible && mascotActionChipBtn.hovered)
                            || (mascotHoverActions.visible && (mascotReplyBtn.hovered || mascotMuteAppBtn.hovered || mascotDismissBtn.hovered)))
                        return;
                    AquaMind.dismissMascotRemark();
                    return;
                }
                root.wantsKeyboardFocus = true;
                Qt.callLater(() => {
                    if (!root._destroyed && root.visible && !root.embeddedMode && !root.hasActiveTextInputFocus)
                        root.focusPrimaryInput();
                });
            }
        }
    }
    HoverHandler {
        id: talkCloudHover
        blocking: false
    }
    onCloudHoveredChanged: {
        if (root.isMascotBubble) {
            if (root.cloudHovered) {
                if (root.mascotRevealPinned) {
                    mascotRevealReleaseTimer.stop();
                } else if (root.mascotOcclusionAvailable) {
                    root.mascotPointerOccluded = true;
                    root._lastOcclusionDist = 0;
                    root._lastOcclusionTripMs = Date.now();
                    mascotOcclusionSafetyTimer.restart();
                }
            } else if (root.mascotRevealPinned && !root.actorCurrentlyHovered) {
                mascotRevealReleaseTimer.interval = 450;
                mascotRevealReleaseTimer.restart();
            }
        }
        root._syncMascotExpiryPause();
    }
    onHasSidebarInputFocusChanged: if (hasSidebarInputFocus)
        root.wantsKeyboardFocus = true
    onHasSwarmInputFocusChanged: if (hasSwarmInputFocus)
        root.wantsKeyboardFocus = true
    onHasA2uiInputFocusChanged: if (hasA2uiInputFocus)
        root.wantsKeyboardFocus = true
    function focusPrimaryInput(): void {
        root.wantsKeyboardFocus = true;
        if (root.hasSwarmInputFocus && root.activeSwarmPane) {
            root.activeSwarmPane.focusComposer();
        } else if (root.editing && !root.voiceStageActive && AquaMind.pendingSudoPassword && sudoPasswordField.visible && sudoPasswordField.enabled) {
            sudoPasswordField.forceActiveFocus();
        } else if (root.editing && !root.voiceStageActive && message.visible && message.enabled) {
            message.forceActiveFocus();
        } else {
            root.forceActiveFocus();
        }
    }
    function requestKeyboardFocus(): void {
        root.wantsKeyboardFocus = true;
        root.focusPrimaryInput();
    }
    function releaseKeyboardFocus(): void {
        root.wantsKeyboardFocus = false;
        if (message.activeFocus)
            message.focus = false;
        if (sudoPasswordField.activeFocus)
            sudoPasswordField.focus = false;
        if (editorTextArea.activeFocus)
            editorTextArea.focus = false;
        if (clarificationCustomField.activeFocus)
            clarificationCustomField.focus = false;
        if (chatWeightField.activeFocus)
            chatWeightField.focus = false;
        if (root.hasA2uiInputFocus) {
            root.focusedA2uiInputCount = 0;
            root.forceActiveFocus();
        }
        if (root.activeFocus)
            root.focus = false;
    }
    property string chatCheckInField: ""
    readonly property string activeChatCheckInField: {
        if (!root.editing || root.profileStage !== 0 || root.editorMode || root.voiceStageActive)
            return "";
        if (root.chatCheckInField === "mood" || root.chatCheckInField === "energy" || root.chatCheckInField === "weight")
            return root.chatCheckInField;
        return "";
    }
    readonly property var moodOptions: [
        { value: "terrible", label: Translation.tr("Awful") },
        { value: "bad", label: Translation.tr("Low") },
        { value: "okay", label: Translation.tr("Okay") },
        { value: "good", label: Translation.tr("Good") },
        { value: "great", label: Translation.tr("Great") }
    ]
    readonly property var energyOptions: [
        { value: "drained", label: Translation.tr("Drained") },
        { value: "low", label: Translation.tr("Low") },
        { value: "medium", label: Translation.tr("Mid") },
        { value: "high", label: Translation.tr("High") },
        { value: "peak", label: Translation.tr("Peak") }
    ]
    function formatCheckInLabel(field, value): string {
        const list = field === "energy" ? root.energyOptions : root.moodOptions;
        const match = list.find(item => item.value === String(value ?? "").toLowerCase());
        return match ? String(match.label) : String(value ?? "");
    }
    // 0 = closed, 1 = thinking effort, 2 = model picker.
    property int profileStage: 0
    property int lastProfileStage: 0
    property bool effortClosingHold: false
    // "primary", "action", or "thinking" inside model picker.
    property string modelPickerRole: "primary"
    Timer {
        id: effortCloseHoldTimer
        interval: 150
        repeat: false
        onTriggered: root.effortClosingHold = false
    }
    function triggerEffortSlideClose(): void {
        root.lastProfileStage = 1;
        if (AquaMind.liveModelAutoDetectAllowed) {
            root.effortClosingHold = true;
            effortCloseHoldTimer.restart();
        } else {
            root.effortClosingHold = false;
        }
        root.profileStage = 0;
        Qt.callLater(() => {
            if (!root._destroyed && root.editing && message)
                message.forceActiveFocus();
        });
    }
    onProfileStageChanged: {
        if (profileStage !== 0) {
            root.lastProfileStage = profileStage;
            root.effortClosingHold = false;
            effortCloseHoldTimer.stop();
            root.slashMenuDismissed = true;
        } else {
            root.modelPickerRole = "primary";
        }
    }
    property bool embeddedPocketOpen: false
    readonly property bool pocketOpen: (root.embeddedMode ? root.embeddedPocketOpen : AquaPocket.opened) && AquaPocket.permitted
    Connections {
        target: AquaPocket
        function onPermittedChanged(): void {
            if (!AquaPocket.permitted)
                root.embeddedPocketOpen = false;
        }
    }
    onPocketOpenChanged: {
        if (pocketOpen) {
            root.swarmOpen = false;
            root.wardrobeOpen = false;
        }
        if (pocketOpen && !embeddedMode) {
            sidebarOpen = false;
            if (AquaMind.editorPopupOpen)
                AquaMind.closeEditorPopup();
        }
    }
    onWardrobeOpenChanged: {
        if (wardrobeOpen) {
            root.swarmOpen = false;
            if (root.embeddedMode)
                root.embeddedPocketOpen = false;
            else
                AquaPocket.close();
            root.sidebarOpen = false;
            if (AquaMind.editorPopupOpen)
                AquaMind.closeEditorPopup();
        }
    }
    readonly property bool editing: (embeddedMode ? (parent?.objectName === "aquaCompanionChatView" ? Boolean(parent.hostSidebarOpen) : visible) : (visible && AquaMind.conversationOpen)) && !pocketOpen && !wardrobeOpen
    readonly property bool editorMode: root.editing && AquaMind.editorPopupOpen && AquaMind.editorFilePath.length > 0
    readonly property bool voiceStageActive: root.editing && (AquaMind.voiceModeOpen || AquaMind.voiceRecording || AquaMind.voiceTranscribing)
    readonly property real activeVoiceLevel: Math.max(0.0, Math.min(1.0, Number(AquaMind.voiceInputLevel) || 0.0))
    readonly property bool hasVoiceAudioInput: AquaMind.voiceRecording && !AquaMind.voiceTranscribing && root.activeVoiceLevel > 0.02
    readonly property color voiceAccentColor: AquaMind.voiceTranscribing ? (Appearance.colors.colTertiary ?? Appearance.colors.colPrimary) : Appearance.colors.colPrimary
    readonly property color voiceContainerColor: AquaMind.voiceTranscribing ? (Appearance.colors.colTertiaryContainer ?? Appearance.colors.colPrimaryContainer) : Appearance.colors.colPrimaryContainer
    readonly property color voiceOnAccentColor: AquaMind.voiceTranscribing ? (Appearance.colors.colOnTertiary ?? Appearance.colors.colOnPrimary) : Appearance.colors.colOnPrimary
    readonly property color voiceOnContainerColor: AquaMind.voiceTranscribing ? (Appearance.colors.colOnTertiaryContainer ?? Appearance.colors.colOnPrimaryContainer) : Appearance.colors.colOnPrimaryContainer
    readonly property color voiceLayer1Color: Appearance.colors.colLayer1.a < 0.85 ? (Appearance.colors.colLayer1Base ?? Appearance.colors.colLayer1) : Appearance.colors.colLayer1
    readonly property color voiceLayer2Color: Appearance.colors.colLayer2.a < 0.85 ? (Appearance.colors.colLayer2Base ?? Appearance.colors.colLayer2) : Appearance.colors.colLayer2
    readonly property color colTonalBase: ColorUtils.applyAlpha(
        Qt.color(Appearance.colors.colLayer1Base).valid
            ? Appearance.colors.colLayer1Base
            : Appearance.colors.colLayer0Base,
        1.0
    )
    readonly property real tonalDir: Qt.color(root.colTonalBase).hslLightness > 0.86 ? -1 : 1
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
    readonly property color colBoxHover: ColorUtils.applyAlpha(
        ColorUtils.tonalStep(root.colTonalBase, root.tonalDir * 0.068, 1.10),
        0.95
    )
    property real voiceWavePhase: 0.0
    Timer {
        id: voiceWaveAnimTimer
        interval: 55
        repeat: true
        running: root.visible && root.voiceStageActive && (root.hasVoiceAudioInput || AquaMind.voiceTranscribing)
        onTriggered: root.voiceWavePhase = (root.voiceWavePhase + 0.24) % (Math.PI * 64)
    }
    function formatVoiceTimer(sec): string {
        const s = Math.max(0, Math.floor(Number(sec) || 0));
        const m = Math.floor(s / 60);
        const r = s % 60;
        return (m < 10 ? "0" + m : String(m)) + ":" + (r < 10 ? "0" + r : String(r));
    }
    function _extractDroppedUrls(event): var {
        if (!event)
            return [];
        if (event.hasUrls && event.urls && event.urls.length > 0)
            return Array.from(event.urls, u => String(u)).filter(Boolean);
        if (event.source && Array.isArray(event.source.dragUrls) && event.source.dragUrls.length > 0)
            return event.source.dragUrls.map(u => String(u)).filter(Boolean);
        return [];
    }
    function _extractDroppedFileUrlsForPocket(event): var {
        if (!event)
            return [];
        if (event.source && Array.isArray(event.source.dragFileUrls))
            return event.source.dragFileUrls.map(u => String(u)).filter(Boolean);
        return root._extractDroppedUrls(event);
    }
    function _acceptsFileDrag(event, maxCount = 32): bool {
        if (!event || (event.supportedActions & Qt.CopyAction) === 0)
            return false;
        const urls = root._extractDroppedUrls(event);
        if (urls.length > 0 && urls.length <= maxCount)
            return true;
        return Boolean(event.hasText && String(event.text ?? "").trim().length > 0);
    }
    function _acceptsPocketTabDrag(event): bool {
        if (!AquaPocket.permitted || !AquaPocket.canSelect || !event || (event.supportedActions & Qt.CopyAction) === 0)
            return false;
        const urls = root._extractDroppedFileUrlsForPocket(event);
        return urls.length > 0 && urls.length <= 32;
    }
    function _attachDroppedEventToChat(drop): bool {
        if (!drop || (drop.supportedActions & Qt.CopyAction) === 0)
            return false;
        let handled = false;
        const urls = root._extractDroppedUrls(drop);
        for (let i = 0; i < urls.length; ++i) {
            const u = urls[i];
            if (AquaMind.attachImage(u) || AquaMind.attachFile(u))
                handled = true;
        }
        if (!handled && drop.hasText && drop.text) {
            const lines = String(drop.text).split(/\r?\n/);
            for (let j = 0; j < lines.length; ++j) {
                const ln = String(lines[j] ?? "").trim();
                if (ln && (AquaMind.attachImage(ln) || AquaMind.attachFile(ln)))
                    handled = true;
            }
        }
        if (handled) {
            drop.accept(Qt.CopyAction);
            if (root.pocketOpen) {
                if (root.embeddedMode)
                    root.embeddedPocketOpen = false;
                else
                    AquaMind.openChat();
            }
            if (root.wardrobeOpen) {
                root.wardrobeOpen = false;
                if (!root.embeddedMode)
                    AquaMind.openChat();
            }
            Qt.callLater(() => {
                if (root.editing && !root.voiceStageActive && message.visible && message.enabled)
                    message.forceActiveFocus();
            });
        }
        return handled;
    }
    function _saveDroppedEventToPocket(drop): bool {
        if (!root._acceptsPocketTabDrag(drop))
            return false;
        const urls = root._extractDroppedFileUrlsForPocket(drop).slice(0, 32);
        const ok = urls.length <= 8
            ? AquaPocket.addFiles(urls, "drop", !root.embeddedMode)
            : AquaPocket.addFilesBatched(urls, "drop", !root.embeddedMode);
        if (ok) {
            drop.accept(Qt.CopyAction);
            root.openPocket();
        }
        return ok;
    }
    function voiceBarHeight(index, total, phase, recording, transcribing, inputLevel = 0.0, bands = null): real {
        const count = Math.max(2, Number(total) || 32);
        const norm = index / Math.max(1, count - 1);
        const envelope = Math.sin(norm * Math.PI);
        if (transcribing) {
            const shimmer = 0.5 + 0.5 * Math.sin(phase * 3.0 - index * 0.35);
            return Math.round(4 + (3 + 11 * shimmer) * (0.35 + 0.65 * envelope));
        }
        const level = Math.max(0.0, Math.min(1.0, Number(inputLevel) || 0.0));
        if (!recording || level <= 0.02) {
            return 4;
        }
        if (Array.isArray(bands) && bands.length >= 8) {
            const distFromCenter = Math.abs(norm - 0.5) * 2.0;
            const bandPos = Math.max(0.0, Math.min(7.0, distFromCenter * 7.0));
            const lo = Math.floor(bandPos);
            const hi = Math.min(7, lo + 1);
            const frac = bandPos - lo;
            const bVal = (Number(bands[lo]) || 0.0) * (1.0 - frac) + (Number(bands[hi]) || 0.0) * frac;
            const ripple = 0.88 + 0.12 * Math.sin(phase * 1.8 + index * 0.65);
            const drive = Math.max(0.10, Math.min(1.0, (bVal * 0.78 + level * 0.32) * ripple));
            return Math.round(4 + 20 * drive * (0.28 + 0.72 * envelope));
        }
        const w1 = Math.sin(phase * 2.5 + index * 0.48);
        const w2 = Math.cos(phase * 1.7 - index * 0.73);
        const w3 = Math.sin(phase * 3.8 + index * 1.19);
        const energy = Math.max(0.12, Math.min(1.0, 0.54 + 0.26 * w1 + 0.16 * w2 + 0.12 * w3));
        return Math.round(4 + 19 * level * energy * (0.30 + 0.70 * envelope));
    }
    onVoiceStageActiveChanged: {
        if (voiceStageActive) {
            root.profileStage = 0;
            root.slashMenuDismissed = true;
            Qt.callLater(() => {
                if (root.voiceStageActive)
                    root.forceActiveFocus();
            });
        } else if (root.editing) {
            Qt.callLater(() => {
                if (root.editing && !root.voiceStageActive)
                    message.forceActiveFocus();
            });
        }
    }
    property real editorExpandProgress: root.editorMode ? 1.0 : 0.0
    Behavior on editorExpandProgress {
        enabled: Appearance.animationsEnabled && root.visible
        NumberAnimation {
            duration: 240
            easing.type: Easing.OutCubic
        }
    }
    property real swarmExpandProgress: root.swarmOpen ? 1.0 : 0.0
    Behavior on swarmExpandProgress {
        enabled: Appearance.animationsEnabled && root.visible && root.editing && !root.pocketOpen && !root.wardrobeOpen && (root.canShowBothSidebarsSideBySide || !root.sidebarOpen)
        NumberAnimation {
            duration: 240
            easing.type: Easing.OutCubic
        }
    }
    property real sidebarExpandProgress: root.sidebarOpen ? 1.0 : 0.0
    Behavior on sidebarExpandProgress {
        enabled: Appearance.animationsEnabled && root.visible && root.editing && !root.pocketOpen && !root.wardrobeOpen && (root.canShowBothSidebarsSideBySide || !root.swarmOpen)
        NumberAnimation {
            duration: 220
            easing.type: Easing.OutCubic
        }
    }
    readonly property real editorScaleFactor: 1.0 + (0.5 * root.editorExpandProgress)
    readonly property bool panelMode: embeddedMode || editing || swarmOpen || AquaMind.contextOpen || pocketOpen || wardrobeOpen
    readonly property real bodyTop: panelMode ? (editorMode ? 84 : 46) : 12
    readonly property bool controlsVisible: visible && (pocketOpen || wardrobeOpen || swarmOpen || editing || AquaMind.contextOpen || AquaMind.checkInStage.length > 0)
    property real customSidebarWidth: AquaMind.customSidebarWidth > 0 ? AquaMind.customSidebarWidth : 144
    onCustomSidebarWidthChanged: if (AquaMind.customSidebarWidth !== customSidebarWidth)
        AquaMind.customSidebarWidth = customSidebarWidth
    readonly property real effectiveViewportWidth: root.embeddedMode ? (root.width > 0 ? root.width : root.outputWidth) : root.outputWidth
    readonly property real minChatColumnWidth: 210
    readonly property bool canShowBothSidebarsSideBySide: (root.effectiveViewportWidth - 24) >= 680
    onCanShowBothSidebarsSideBySideChanged: {
        if (!canShowBothSidebarsSideBySide && root.sidebarOpen && root.swarmOpen)
            root.sidebarOpen = false;
    }
    onSidebarOpenChanged: {
        if (sidebarOpen) {
            if (!root.canShowBothSidebarsSideBySide && root.swarmOpen)
                root.swarmOpen = false;
            customSidebarWidth = minSidebarWidth;
            AquaMind.customSidebarWidth = minSidebarWidth;
        } else {
            root._pendingFocusSidebarSearch = false;
        }
    }
    onSwarmOpenChanged: {
        if (swarmOpen && !root.canShowBothSidebarsSideBySide && root.sidebarOpen)
            root.sidebarOpen = false;
    }
    readonly property real minSidebarWidth: 144
    readonly property real maxSidebarWidth: {
        const baseMax = embeddedMode
            ? Math.max(180, Math.min(360, Math.round(root.effectiveViewportWidth * 0.56)))
            : Math.max(196, Math.min(340, Math.round((outputWidth - 32) * 0.54)));
        if (root.canShowBothSidebarsSideBySide && root.swarmVisualActive) {
            const swarmReserved = root.swarmSlotWidth + root.swarmGap;
            const avail = Math.max(minSidebarWidth, Math.floor(root.effectiveViewportWidth - 24 - root.minChatColumnWidth - 10 - swarmReserved));
            return Math.min(baseMax, avail);
        }
        return baseMax;
    }
    readonly property real sidebarTargetWidth: Math.max(minSidebarWidth, Math.min(maxSidebarWidth, customSidebarWidth))
    readonly property bool sidebarVisualActive: root.editing && !root.pocketOpen && !root.wardrobeOpen
        && !root.swarmCoversChatBody
        && (root.sidebarOpen || root.sidebarExpandProgress > 0.001)
        && (root.canShowBothSidebarsSideBySide || !root.swarmOpen)
    readonly property real effectiveSidebarProgress: root.sidebarVisualActive ? root.sidebarExpandProgress : 0.0
    readonly property real sidebarWidth: (sidebarOpen && editing && !root.swarmCoversChatBody) ? root.sidebarTargetWidth : 0
    readonly property real sidebarSlotWidth: root.sidebarVisualActive
        ? Math.max(0, Math.round(root.sidebarTargetWidth * root.effectiveSidebarProgress))
        : 0
    readonly property real sidebarGap: root.sidebarVisualActive
        ? Math.round(10 * root.effectiveSidebarProgress)
        : 0
    readonly property real sidebarOffset: root.sidebarVisualActive ? (root.sidebarSlotWidth + root.sidebarGap) : 0
    function resizeSidebarTo(targetWidth): real {
        const clamped = Math.max(minSidebarWidth, Math.min(maxSidebarWidth, Math.round(Number(targetWidth) || minSidebarWidth)));
        customSidebarWidth = clamped;
        AquaMind.customSidebarWidth = clamped;
        return sidebarWidth;
    }
    property real customSwarmSidebarWidth: 320
    readonly property real minSwarmSidebarWidth: 264
    readonly property real maxSwarmSidebarWidth: {
        const baseMax = embeddedMode
            ? Math.max(280, Math.min(440, Math.round(root.effectiveViewportWidth * 0.52)))
            : Math.max(300, Math.min(460, Math.round((outputWidth - 32) * 0.52)));
        if (root.canShowBothSidebarsSideBySide && root.sidebarVisualActive) {
            const leftReserved = Math.round(Math.max(minSidebarWidth, Math.min(340, customSidebarWidth)) * root.effectiveSidebarProgress)
                + Math.round(10 * root.effectiveSidebarProgress);
            const avail = Math.max(minSwarmSidebarWidth, Math.floor(root.effectiveViewportWidth - 24 - root.minChatColumnWidth - 10 - leftReserved));
            return Math.min(baseMax, avail);
        }
        return baseMax;
    }
    readonly property bool swarmVisualActive: root.editing && !root.pocketOpen && !root.wardrobeOpen
        && (root.swarmOpen || root.swarmExpandProgress > 0.001)
        && (root.canShowBothSidebarsSideBySide || !root.sidebarOpen)
    readonly property real effectiveSwarmProgress: root.swarmVisualActive ? root.swarmExpandProgress : 0.0
    readonly property bool swarmOverlayInNarrowEmbedded: root.embeddedMode && root.effectiveViewportWidth < 540
    readonly property bool swarmCoversChatBody: root.swarmOverlayInNarrowEmbedded && root.swarmVisualActive
    readonly property real swarmSidebarTargetWidth: Math.max(minSwarmSidebarWidth, Math.min(maxSwarmSidebarWidth, customSwarmSidebarWidth))
    readonly property real swarmSlotWidth: root.swarmVisualActive
        ? (root.swarmOverlayInNarrowEmbedded
            ? Math.max(0, Math.round(Math.max(0, root.width - 24) * root.effectiveSwarmProgress))
            : Math.max(0, Math.round(root.swarmSidebarTargetWidth * root.effectiveSwarmProgress)))
        : 0
    readonly property real swarmGap: (!root.swarmOverlayInNarrowEmbedded && root.swarmVisualActive)
        ? Math.round(10 * root.effectiveSwarmProgress)
        : 0
    readonly property real swarmSidebarWidth: root.swarmSlotWidth
    readonly property real swarmRightOffset: (!root.swarmOverlayInNarrowEmbedded && root.swarmVisualActive)
        ? (root.swarmSlotWidth + root.swarmGap)
        : 0
    function resizeSwarmSidebarTo(targetWidth): real {
        const clamped = Math.max(minSwarmSidebarWidth, Math.min(maxSwarmSidebarWidth, Math.round(Number(targetWidth) || 320)));
        customSwarmSidebarWidth = clamped;
        return customSwarmSidebarWidth;
    }
    readonly property real edgeOpacity: AbyssStyle.contentOpacity
    readonly property real edgeHighlight: AbyssStyle.highlightStrength
    readonly property real edgeLift: AbyssStyle.blurRadius > 0 ? 0.024 : 0
    readonly property real edgeRadius: Math.max(12, Math.min(26, AbyssStyle.perimeterRadius))
    readonly property color cloudColor: Qt.rgba(Math.min(1, AbyssStyle.surfaceDeep.r + edgeLift), Math.min(1, AbyssStyle.surfaceDeep.g + edgeLift), Math.min(1, AbyssStyle.surfaceDeep.b + edgeLift), edgeOpacity)
    readonly property color cloudBorderColor: edgeHighlight > 0.01 ? Qt.alpha(AbyssStyle.specular, Math.max(0.08, 0.55 * edgeHighlight)) : Qt.alpha(AbyssStyle.textColor, 0.06)
    function edgeSurfaceColor(depthWeight): color {
        const k = Math.max(0, Math.min(1, depthWeight * 0.38 * edgeHighlight));
        return Qt.rgba(cloudColor.r + (AbyssStyle.surfaceRaised.r - cloudColor.r) * k, cloudColor.g + (AbyssStyle.surfaceRaised.g - cloudColor.g) * k, cloudColor.b + (AbyssStyle.surfaceRaised.b - cloudColor.b) * k, edgeOpacity);
    }
    property var userPromptHistory: []
    property int promptHistoryIndex: -1
    property string promptHistoryDraft: ""
    property int pendingJumpTurnIndex: -1
    property string pendingJumpThreadId: ""
    property bool stickToBottom: true

    function scrollByPage(direction: int): bool {
        const dir = Number(direction) || 0;
        if (dir === 0 || transcript.contentHeight <= transcript.height)
            return false;
        const step = Math.max(60, Math.round(transcript.height * 0.55));
        const minContentY = transcript.originY;
        const maxContentY = transcript.originY + Math.max(0, transcript.contentHeight - transcript.height);
        transcript.contentY = Math.max(minContentY, Math.min(maxContentY, transcript.contentY + (dir > 0 ? step : -step)));
        root.stickToBottom = transcript.atYEnd;
        return true;
    }

    // Slash Command Menu (/) & @Mention Context Autocomplete state & catalog
    property bool slashMenuDismissed: false
    property int slashSelectedIndex: 0
    readonly property var mentionCatalog: [
        {
            name: "selection",
            cmd: "@selection",
            usage: "@selection",
            category: "Context",
            icon: "select_all",
            desc: "Attach Wayland primary selection",
            needsArgs: true,
            isMention: true
        },
        {
            name: "clipboard",
            cmd: "@clipboard",
            usage: "@clipboard",
            category: "Context",
            icon: "content_paste",
            desc: "Attach clipboard text",
            needsArgs: true,
            isMention: true
        },
        {
            name: "screen",
            cmd: "@screen",
            usage: "@screen",
            category: "Context",
            icon: "screenshot_monitor",
            desc: "Attach active window context",
            needsArgs: true,
            isMention: true
        },
        {
            name: "pocket",
            cmd: "@pocket",
            usage: "@pocket",
            category: "Context",
            icon: "inventory_2",
            desc: "Attach Pocket items",
            needsArgs: true,
            isMention: true
        },
        {
            name: "git-diff",
            cmd: "@git-diff",
            usage: "@git-diff",
            category: "Code",
            icon: "difference",
            desc: "Attach git status & diff",
            needsArgs: true,
            isMention: true
        },
        {
            name: "files",
            cmd: "@files",
            usage: "@files",
            category: "Files",
            icon: "folder_open",
            desc: "Attach Alis Files pane state",
            needsArgs: true,
            isMention: true
        },
        {
            name: "selected",
            cmd: "@selected",
            usage: "@selected",
            category: "Files",
            icon: "checklist",
            desc: "Attach Alis Files selected items",
            needsArgs: true,
            isMention: true
        },
        {
            name: "split",
            cmd: "@split",
            usage: "@split",
            category: "Files",
            icon: "splitscreen",
            desc: "Attach both Alis Files split panes",
            needsArgs: true,
            isMention: true
        },
        {
            name: "trash",
            cmd: "@trash",
            usage: "@trash",
            category: "Files",
            icon: "delete",
            desc: "Attach Alis Files Trash summary",
            needsArgs: true,
            isMention: true
        }
    ]
    readonly property var baseSlashCommands: [
        {
            name: "swarm",
            cmd: "/swarm",
            usage: "/swarm <goal>",
            category: "Swarm",
            icon: "hub",
            desc: "Delegate goal across Swarm workers",
            needsArgs: true
        },
        {
            name: "plan",
            cmd: "/plan",
            usage: "/plan <goal>",
            category: "Agent",
            icon: "architecture",
            desc: "Draft a structured task plan",
            needsArgs: true
        },
        {
            name: "clarify",
            cmd: "/clarify",
            usage: "/clarify <topic>",
            category: "Agent",
            icon: "psychology_alt",
            desc: "Ask 1–3 clarifying choices",
            needsArgs: false
        },
        {
            name: "learn",
            cmd: "/learn",
            usage: "/learn <path-or-workflow>",
            category: "Hermes",
            icon: "school",
            desc: "Synthesize a reusable skill",
            needsArgs: true
        },
        {
            name: "skills",
            cmd: "/skills",
            usage: "/skills [proposals|approve|dismiss]",
            category: "Hermes",
            icon: "extension",
            desc: "Manage SKILL.md packages & proposals",
            needsArgs: false
        },
        {
            name: "rag",
            cmd: "/rag",
            usage: "/rag <query|list|add>",
            category: "Knowledge",
            icon: "library_books",
            desc: "Search or manage RAG sources",
            needsArgs: false
        },
        {
            name: "mcp",
            cmd: "/mcp",
            usage: "/mcp <tools|resources|call>",
            category: "Tools",
            icon: "hub",
            desc: "Inspect or invoke MCP tools",
            needsArgs: false
        },
        {
            name: "git",
            cmd: "/git",
            usage: "/git status",
            category: "Code",
            icon: "commit",
            desc: "Inspect git status and diff",
            needsArgs: false
        },
        {
            name: "system",
            cmd: "/system",
            usage: "/system",
            category: "System",
            icon: "monitor_heart",
            desc: "Check CPU, RAM, disk, battery",
            needsArgs: false
        },
        {
            name: "memory",
            cmd: "/memory",
            usage: "/memory",
            category: "Memory",
            icon: "psychology",
            desc: "View or save memories",
            needsArgs: false
        },
        {
            name: "profile",
            cmd: "/profile",
            usage: "/profile [refresh|confirm|reject|set]",
            category: "Memory",
            icon: "person_search",
            desc: "View or confirm structured user profile",
            needsArgs: false
        },
        {
            name: "permissions",
            cmd: "/permissions",
            usage: "/permissions",
            category: "Security",
            icon: "verified_user",
            desc: "Inspect agent permissions",
            needsArgs: false
        },
        {
            name: "remind",
            cmd: "/remind",
            usage: "/remind in 15m to ...",
            category: "Schedule",
            icon: "alarm",
            desc: "Create a reminder or timer",
            needsArgs: true
        },
        {
            name: "schedule",
            cmd: "/schedule",
            usage: "/schedule every day at 09:00 ...",
            category: "Schedule",
            icon: "event_repeat",
            desc: "Schedule a recurring task",
            needsArgs: true
        },
        {
            name: "jobs",
            cmd: "/jobs",
            usage: "/jobs",
            category: "Schedule",
            icon: "schedule",
            desc: "List active scheduled jobs",
            needsArgs: false
        },
        {
            name: "watch",
            cmd: "/watch",
            usage: "/watch <process>",
            category: "Schedule",
            icon: "visibility",
            desc: "Watch a running process and notify",
            needsArgs: true
        },
        {
            name: "screen",
            cmd: "/screen",
            usage: "/screen [summary]",
            category: "Desktop",
            icon: "screenshot_monitor",
            desc: "Summarize or inspect current screen",
            needsArgs: false
        },
        {
            name: "screenshot",
            cmd: "/screenshot",
            usage: "/screenshot [region|full]",
            category: "Desktop",
            icon: "photo_camera",
            desc: "Capture screen or active window",
            needsArgs: false
        },
        {
            name: "routine",
            cmd: "/routine",
            usage: "/routine [list|run <id>]",
            category: "Automation",
            icon: "bolt",
            desc: "Run zero-token automated routines",
            needsArgs: false
        },
        {
            name: "web",
            cmd: "/web",
            usage: "/web <query>",
            category: "Web",
            icon: "travel_explore",
            desc: "Search the web",
            needsArgs: true
        },
        {
            name: "browser",
            cmd: "/browser",
            usage: "/browser <url or task>",
            category: "Web",
            icon: "public",
            desc: "Inspect or automate live browser page",
            needsArgs: true
        },
        {
            name: "bluetooth",
            cmd: "/bluetooth",
            usage: "/bluetooth [status|on|off|connect ...]",
            category: "System",
            icon: "bluetooth",
            desc: "Inspect or toggle Bluetooth",
            needsArgs: true
        },
        {
            name: "wifi",
            cmd: "/wifi",
            usage: "/wifi [status|list|on|off|connect ...]",
            category: "System",
            icon: "wifi",
            desc: "Inspect or connect Wi-Fi",
            needsArgs: true
        },
        {
            name: "audio",
            cmd: "/audio",
            usage: "/audio [volume|mute|status]",
            category: "System",
            icon: "volume_up",
            desc: "Control system volume or audio output",
            needsArgs: true
        },
        {
            name: "power",
            cmd: "/power",
            usage: "/power [lock|suspend|profile]",
            category: "System",
            icon: "power_settings_new",
            desc: "Lock screen or manage power state",
            needsArgs: true
        },
        {
            name: "clear",
            cmd: "/clear",
            usage: "/clear",
            category: "Chat",
            icon: "ink_eraser",
            desc: "Clear current chat thread",
            needsArgs: false
        }
    ]
    readonly property var slashCommandCatalog: {
        const list = root.baseSlashCommands.slice();
        const existing = {};
        for (let i = 0; i < list.length; ++i)
            existing[list[i].name] = true;
        const skills = Array.isArray(AquaMind.availableSkills) ? AquaMind.availableSkills : [];
        for (let j = 0; j < skills.length; ++j) {
            const sk = skills[j];
            if (!sk || sk.enabled === false)
                continue;
            const sname = String(sk.name ?? "").trim().toLowerCase();
            if (!sname || existing[sname])
                continue;
            existing[sname] = true;
            list.push({
                name: sname,
                cmd: "/" + sname,
                usage: "/" + sname + " <task>",
                category: sk.builtIn ? "Skill" : "Learned",
                icon: sk.builtIn ? "auto_awesome" : "psychology_alt",
                desc: String(sk.description ?? "Reusable agent skill"),
                needsArgs: false
            });
        }
        return list;
    }
    readonly property string slashRawInput: String(message.text ?? "")
    readonly property bool isSlashPrefix: root.editing && /^\/[^\s]*$/.test(root.slashRawInput)
    readonly property var mentionMatch: root.editing && !root.isSlashPrefix ? /(?:^|\s)@([a-zA-Z0-9_-]*)$/.exec(root.slashRawInput) : null
    readonly property bool isMentionPrefix: root.mentionMatch !== null
    readonly property string mentionQuery: root.isMentionPrefix ? String(root.mentionMatch[1] ?? "").toLowerCase() : ""
    readonly property string slashQuery: root.isSlashPrefix ? root.slashRawInput.slice(1).toLowerCase() : (root.isMentionPrefix ? root.mentionQuery : "")
    readonly property var filteredSlashCommands: {
        if (root.isMentionPrefix) {
            const mq = root.mentionQuery;
            if (!mq)
                return root.mentionCatalog;
            return root.mentionCatalog.filter(item => item.name.indexOf(mq) >= 0 || item.desc.toLowerCase().indexOf(mq) >= 0);
        }
        if (!root.isSlashPrefix)
            return [];
        const q = root.slashQuery;
        if (!q)
            return root.slashCommandCatalog;
        const matched = root.slashCommandCatalog.filter(item => item.name.indexOf(q) >= 0 || item.category.toLowerCase().indexOf(q) >= 0 || item.desc.toLowerCase().indexOf(q) >= 0);
        matched.sort((a, b) => {
            const aStarts = a.name.indexOf(q) === 0 ? 0 : (a.name.indexOf(q) > 0 ? 1 : 2);
            const bStarts = b.name.indexOf(q) === 0 ? 0 : (b.name.indexOf(q) > 0 ? 1 : 2);
            return aStarts - bStarts;
        });
        return matched;
    }
    readonly property bool slashMenuOpen: (root.isSlashPrefix || root.isMentionPrefix) && !root.slashMenuDismissed && root.filteredSlashCommands.length > 0
    function selectSlashCommand(item, executeIfReady = true): bool {
        if (!item)
            return false;
        root.profileStage = 0;
        if (item.isMention) {
            message.text = String(message.text ?? "").replace(/@[a-zA-Z0-9_-]*$/, item.cmd + " ");
            root.slashMenuDismissed = true;
            if (item.name === "selection") {
                AquaMind.attachPrimarySelection();
            }
            Qt.callLater(() => {
                if (root.editing) {
                    message.forceActiveFocus();
                    message.cursorPosition = message.text.length;
                }
            });
            return true;
        }
        if (item.needsArgs || !executeIfReady) {
            message.text = item.cmd + " ";
            root.slashMenuDismissed = true;
            Qt.callLater(() => {
                if (root.editing) {
                    message.forceActiveFocus();
                    message.cursorPosition = message.text.length;
                }
            });
            return true;
        }
        message.text = item.cmd;
        root.slashMenuDismissed = true;
        root.submit();
        return true;
    }

    // Antigravity-Style Chat Turn Dot Navigators state & helpers
    property int hoveredTurnIndex: -1
    property int forcedHoveredTurnIndex: -1
    property int activeTurnIndex: -1
    readonly property var chatTurns: {
        const hist = Array.isArray(AquaMind.history) ? AquaMind.history : [];
        const turns = [];
        let currentTurn = null;
        for (let i = 0; i < hist.length; ++i) {
            const msg = hist[i];
            if (!msg)
                continue;
            const role = String(msg.role ?? "assistant");
            const rawContent = role === "user" ? String(msg.content ?? "").replace(/\s+/g, " ").trim() : root.stripMarkdownToPlain(root.compactBubbleSource(String(msg.content ?? "")));
            const created = Number(msg.created_ms ?? msg.createdMs ?? 0);
            if (role === "user") {
                if (currentTurn)
                    turns.push(currentTurn);
                currentTurn = {
                    turnNumber: turns.length + 1,
                    historyIndex: i,
                    promptText: rawContent || "(empty prompt)",
                    replyText: "",
                    createdMs: created
                };
            } else {
                if (!currentTurn) {
                    currentTurn = {
                        turnNumber: turns.length + 1,
                        historyIndex: i,
                        promptText: "Companion",
                        replyText: rawContent,
                        createdMs: created
                    };
                } else {
                    currentTurn.replyText = currentTurn.replyText ? (currentTurn.replyText + " " + rawContent).trim() : rawContent;
                    if (!currentTurn.createdMs && created > 0)
                        currentTurn.createdMs = created;
                }
            }
        }
        if (currentTurn)
            turns.push(currentTurn);
        return turns;
    }
    readonly property int effectiveHoveredTurnIndex: root.forcedHoveredTurnIndex >= 0 ? root.forcedHoveredTurnIndex : root.hoveredTurnIndex
    onEffectiveHoveredTurnIndexChanged: {
        if (root.effectiveHoveredTurnIndex >= 0)
            root.scrollDotNavigatorToTurn(root.effectiveHoveredTurnIndex);
    }
    readonly property var effectiveHoveredTurn: (root.effectiveHoveredTurnIndex >= 0 && root.effectiveHoveredTurnIndex < root.chatTurns.length) ? root.chatTurns[root.effectiveHoveredTurnIndex] : null
    function scrollDotNavigatorToTurn(turnIndex): void {
        const idx = Number(turnIndex);
        if (!Number.isInteger(idx) || idx < 0 || idx >= root.chatTurns.length)
            return;
        if (dotNavigatorFlickable.contentHeight <= dotNavigatorFlickable.height) {
            dotNavigatorFlickable.contentY = 0;
            return;
        }
        const step = dotNavigatorRail.dotItemHeight + dotNavigatorRail.dotSpacing;
        const itemTop = 4 + idx * step;
        const itemBottom = itemTop + dotNavigatorRail.dotItemHeight;
        const maxContentY = Math.max(0, dotNavigatorFlickable.contentHeight - dotNavigatorFlickable.height);
        if (itemTop < dotNavigatorFlickable.contentY + 6) {
            dotNavigatorFlickable.contentY = Math.max(0, itemTop - 6);
        } else if (itemBottom > dotNavigatorFlickable.contentY + dotNavigatorFlickable.height - 6) {
            dotNavigatorFlickable.contentY = Math.min(maxContentY, itemBottom - dotNavigatorFlickable.height + 6);
        }
    }
    function jumpToChatTurn(turnIndex): bool {
        const idx = Number(turnIndex);
        if (!Number.isInteger(idx) || idx < 0)
            return false;
        if (idx < root.chatTurns.length) {
            const turn = root.chatTurns[idx];
            if (!turn)
                return false;
            root.activeTurnIndex = idx;
            root.scrollDotNavigatorToTurn(idx);
            const histIdx = Number(turn.historyIndex ?? 0);
            if (histIdx >= 0 && histIdx < transcript.count) {
                transcript.positionViewAtIndex(histIdx, ListView.Beginning);
                return true;
            }
            return false;
        }
        if (idx < transcript.count) {
            let matchedTurnIdx = -1;
            for (let i = 0; i < root.chatTurns.length; ++i) {
                if (Number(root.chatTurns[i]?.historyIndex ?? 0) <= idx)
                    matchedTurnIdx = i;
            }
            if (matchedTurnIdx >= 0) {
                root.activeTurnIndex = matchedTurnIdx;
                root.scrollDotNavigatorToTurn(matchedTurnIdx);
            }
            transcript.positionViewAtIndex(idx, ListView.Beginning);
            return true;
        }
        return false;
    }
    property int _scrollSettlePass: 0
    property bool _snappingToBottom: false
    property real _lastSnapContentY: 0
    function _snapTranscriptToBottom(): void {
        if (transcript.count <= 0)
            return;
        root._snappingToBottom = true;
        try {
            transcript.positionViewAtIndex(transcript.count - 1, ListView.End);
            transcript.positionViewAtEnd();
            if (transcript.contentHeight > transcript.height) {
                const targetY = transcript.originY + transcript.contentHeight - transcript.height;
                if (Math.abs(transcript.contentY - targetY) > 1)
                    transcript.contentY = targetY;
            }
            root._lastSnapContentY = transcript.contentY;
            if (root.chatTurns.length > 0) {
                root.scrollDotNavigatorToTurn(root.chatTurns.length - 1);
            }
        } finally {
            root._snappingToBottom = false;
        }
    }
    Timer {
        id: scrollToBottomSettleTimer
        interval: 25
        repeat: false
        onTriggered: {
            if (!root.editing || root.editorMode || transcript.count <= 0)
                return;
            if (root.pendingJumpTurnIndex >= 0 || !root.stickToBottom)
                return;
            transcript.readyForOlder = false;
            root._snapTranscriptToBottom();
            if (root._scrollSettlePass < 1) {
                root._scrollSettlePass += 1;
                scrollToBottomSettleTimer.interval = 45;
                scrollToBottomSettleTimer.restart();
            } else {
                transcript.readyForOlder = true;
            }
        }
    }
    function scrollToLatestMessage(): void {
        if (transcript.count <= 0 || root.editorMode)
            return;
        if (root.pendingJumpTurnIndex >= 0 && (!root.pendingJumpThreadId || root.pendingJumpThreadId === AquaMind.activeThreadId)) {
            const targetIdx = root.pendingJumpTurnIndex;
            root.pendingJumpTurnIndex = -1;
            root.pendingJumpThreadId = "";
            root.stickToBottom = false;
            scrollToBottomSettleTimer.stop();
            if (!root.jumpToChatTurn(targetIdx) && targetIdx < transcript.count) {
                transcript.positionViewAtIndex(targetIdx, ListView.Beginning);
            }
            transcript.readyForOlder = true;
            return;
        }
        root.stickToBottom = true;
        transcript.readyForOlder = false;
        root.activeTurnIndex = -1;
        root._snapTranscriptToBottom();
        Qt.callLater(() => {
            if (transcript.count > 0 && root.pendingJumpTurnIndex < 0 && root.stickToBottom) {
                root._snapTranscriptToBottom();
            }
            if (!scrollToBottomSettleTimer.running)
                transcript.readyForOlder = true;
        });
        root._scrollSettlePass = 0;
        scrollToBottomSettleTimer.interval = 25;
        scrollToBottomSettleTimer.restart();
    }
    function formatTurnTimestamp(ms): string {
        const ts = Number(ms || 0);
        const d = ts > 0 ? new Date(ts) : new Date();
        let h = d.getHours();
        const m = d.getMinutes();
        const ampm = h >= 12 ? "PM" : "AM";
        h = h % 12;
        if (h === 0)
            h = 12;
        return String(h) + ":" + (m < 10 ? "0" + String(m) : String(m)) + " " + ampm;
    }
    function formatBytes(byteCount): string {
        const b = Math.max(0, Number(byteCount) || 0);
        if (b < 1024)
            return String(b) + " B";
        return (b / 1024).toFixed(1) + " KB";
    }
    function stripMarkdownToPlain(raw): string {
        let s = String(raw ?? "");
        if (!s)
            return "";
        s = s.replace(/```[\s\S]*?```/g, m => m.replace(/```[a-zA-Z0-9_-]*\n?/g, "").replace(/```/g, ""));
        s = s.replace(/\*\*\*([^*]+)\*\*\*/g, "$1");
        s = s.replace(/\*\*([^*]+)\*\*/g, "$1");
        s = s.replace(/\*([^*\n]+)\*/g, "$1");
        s = s.replace(/`([^`\n]+)`/g, "$1");
        s = s.replace(/\[([^\]]+)\]\(([^)]+)\)/g, "$1");
        s = s.replace(/(^|\n)\s*#{1,4}\s+/g, "$1");
        return s.replace(/\s+/g, " ").trim();
    }
    function compactBubbleSource(raw): string {
        let text = String(raw ?? "");
        if (!text)
            return "";
        if (/^\*\*🖥\s*[^\n*]*$/.test(text.trim())) {
            return "*(Previous reply was interrupted.)*";
        }
        // Normalize legacy verbose screen observation header & noisy OCR lines for compact chatbox
        text = text.replace(/^Current window observation(\s*\([^)]*\))?\s*\[source:\s*`([^`]+)`,\s*window:\s*`([^`]+)`(?:,\s*at:\s*`[^`]+`)?\]:/m, (_, changed, src, win) => `**🖥 ${win}** · \`${src}\`${changed ? " *" + changed.trim() + "*" : ""}`);
        text = text.replace(/^Quan sát màn hình hiện tại(\s*\([^)]*\))?\s*\[nguồn:\s*`([^`]+)`,\s*cửa sổ:\s*`([^`]+)`(?:,\s*lúc:\s*`[^`]+`)?\]:/m, (_, changed, src, win) => `**🖥 ${win}** · \`${src}\`${changed ? " *" + changed.trim() + "*" : ""}`);
        text = text.replace(/\*\*MCP Eyes & Hands are active:\*\*[\s\S]*$/m, "💡 **MCP Eyes & Hands:** `/web` search · `/fetch` read URL · `/browser` automate web · open apps / run commands.");
        text = text.replace(/\*\*Mắt \(Eyes\) & Tay \(Hands\) MCP đang hoạt động:\*\*[\s\S]*$/m, "💡 **Mắt & Tay MCP:** `/web` tìm kiếm · `/fetch` đọc trang · `/browser` tự động hoá web · mở ứng dụng / chạy lệnh.");
        if (text.startsWith("**🖥 ") && !/`[^`]*(?:\+ai|vision)`/.test(text.split("\n")[0] ?? "")) {
            const rawLines = text.split("\n");
            const outLines = [];
            let bulletCount = 0;
            for (let i = 0; i < rawLines.length; ++i) {
                const ln = rawLines[i];
                if (/^\s*-\s+/.test(ln)) {
                    let body = ln.replace(/^\s*-\s+/, "").trim();
                    const tokens = body.split(/\s+/).filter(Boolean);
                    if (tokens.length >= 4) {
                        let noisy = 0;
                        for (let t = 0; t < tokens.length; ++t) {
                            if (tokens[t].length <= 2 || !/[a-zA-ZÀ-ỹ]/.test(tokens[t]))
                                noisy++;
                        }
                        if ((noisy / tokens.length) >= 0.56)
                            continue;
                    }
                    while (tokens.length >= 2 && (tokens[0].length === 1 || !/[a-zA-Z0-9À-ỹ]/.test(tokens[0]))) {
                        tokens.shift();
                    }
                    body = tokens.join(" ").replace(/^[-•|>_~\s]+/, "").trim();
                    if (body.length < 3)
                        continue;
                    if (body.length > 140)
                        body = body.slice(0, 137).trim() + "…";
                    bulletCount++;
                    if (bulletCount <= 6)
                        outLines.push("- " + body);
                } else {
                    outLines.push(ln);
                }
            }
            text = outLines.join("\n");
        }
        return text.replace(/\n{3,}/g, "\n\n").trim();
    }
    function containsMarkdownSyntax(raw): bool {
        const s = String(raw ?? "");
        if (!s)
            return false;
        return s.indexOf("**") !== -1 || s.indexOf("`") !== -1 || s.indexOf("~~") !== -1 || /(^|\n)\s*[-*•>]\s+\S/.test(s) || /(^|\n)\s*\d+\.\s+\S/.test(s) || /(^|\n)\s*#{1,4}\s+\S/.test(s) || /(^|\n)\s*\|.+\|\s*(\n|$)/.test(s) || /\*[^*\n]+\*/.test(s) || /\[[^\]]+\]\([^)]+\)/.test(s);
    }
    property var _renderedCodeBlockRegistry: ({})
    property string speakingMessageKey: ""
    Connections {
        target: AquaMind
        function onTtsSpeakingChanged(): void {
            if (!AquaMind.ttsSpeaking)
                root.speakingMessageKey = "";
        }
    }
    function _highlightCodeHtml(rawCode): string {
        const esc = String(rawCode ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/\t/g, "    ");
        const accentHex = String(AbyssStyle.accent);
        const mutedHex = String(Appearance?.colors?.colSubtext ?? "#8b949e");
        const strColor = String(Appearance?.colors?.colSuccess ?? "#7ee787");
        const tokenRe = /(&quot;(?:\\.|[^&]|&(?!quot;))*?&quot;|'(?:\\.|[^'\\])*?')|\b(const|let|var|function|return|if|else|for|while|switch|case|break|continue|import|from|export|default|class|def|async|await|try|except|finally|raise|with|as|pass|None|True|False|true|false|null|undefined|fn|pub|struct|enum|impl|match|mut|property|readonly|signal|int|real|bool|string)\b/g;
        const preserveSpaces = s => String(s ?? "").replace(/ {2,}/g, m => "&nbsp;".repeat(m.length - 1) + " ");
        const lines = esc.split("\n");
        const out = [];
        for (let i = 0; i < lines.length; ++i) {
            const ln = lines[i];
            const leadMatch = /^( *)(.*)$/.exec(ln);
            const leadHtml = leadMatch ? "&nbsp;".repeat(leadMatch[1].length) : "";
            const body = leadMatch ? leadMatch[2] : ln;
            const cmtMatch = /^(\/\/.*|#.*)$/.exec(body);
            if (cmtMatch) {
                out.push(leadHtml + `<span style="color:${mutedHex};font-style:italic;">${preserveSpaces(cmtMatch[1])}</span>`);
                continue;
            }
            out.push(leadHtml + preserveSpaces(body).replace(tokenRe, (m, strTok, kwTok) => {
                if (strTok !== undefined)
                    return `<span style="color:${strColor};">${strTok}</span>`;
                if (kwTok !== undefined)
                    return `<span style="color:${accentHex};font-weight:600;">${kwTok}</span>`;
                return m;
            }));
        }
        return out.join("<br/>");
    }
    function handleBubbleLink(rawLink, bubbleIdx = -1): void {
        const link = String(rawLink ?? "").trim();
        if (!link)
            return;
        if (link.startsWith("copycode://")) {
            const key = link.slice(11);
            const codeVal = root._renderedCodeBlockRegistry[key];
            if (codeVal !== undefined)
                root.copyTextToClipboard(String(codeVal), bubbleIdx);
            return;
        }
        if (link.startsWith("nexus://")) {
            let target = link.slice(8);
            try {
                target = decodeURIComponent(target);
            } catch (e) {}
            if (target.trim().length > 0)
                AquaMind.executeClientActions([{ action: "nexus_open_note", target: target.trim() }]);
            return;
        }
        if (AquaMind.liveModelAutoDetectAllowed)
            AquaMind.openExternalUrl(link);
    }
    function formatBubbleMarkdown(raw, scopeKey = ""): string {
        let s = String(raw ?? "");
        if (!s)
            return "";
        const accentHex = String(AbyssStyle.accent);
        const mutedHex = String(Appearance?.colors?.colSubtext ?? "#9aa5b1");
        const codeBgHex = String(root.colBoxElevated);
        const codeBlocks = [];
        s = s.replace(/```([a-zA-Z0-9_+-]*)\n?([\s\S]*?)```/g, (_, langTag, code) => {
            const idx = codeBlocks.length;
            const trimmedCode = String(code ?? "").trim();
            const regKey = (scopeKey ? (scopeKey + "_") : "g_") + String(idx);
            root._renderedCodeBlockRegistry[regKey] = trimmedCode;
            const highlighted = root._highlightCodeHtml(trimmedCode);
            const langLabel = String(langTag ?? "").trim();
            const hdr = `<div style="margin-top:4px;margin-bottom:4px;padding:6px 8px;background-color:${codeBgHex};font-family:monospace;font-size:0.92em;">`
                + `<div style="margin-bottom:4px;color:${mutedHex};font-size:0.85em;">${langLabel ? (langLabel + " · ") : ""}<a href="copycode://${regKey}" style="color:${accentHex};text-decoration:none;">Copy</a></div>`
                + `${highlighted}</div>`;
            codeBlocks.push(hdr);
            return `\u0000CODEBLOCK_${idx}\u0000`;
        });
        const inlineCodes = [];
        s = s.replace(/`([^`\n]+)`/g, (_, code) => {
            const idx = inlineCodes.length;
            const esc = String(code ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
            inlineCodes.push(`<span style="font-family:monospace;background-color:${codeBgHex};">&nbsp;${esc}&nbsp;</span>`);
            return `\u0000INLINECODE_${idx}\u0000`;
        });
        s = s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
        s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, `<a href="$2" style="color:${accentHex};text-decoration:underline;">$1</a>`);
        s = s.replace(/\[([^\]]+)\]\((nexus:\/\/[^\s)]+)\)/g, `<a href="$2" style="color:${accentHex};text-decoration:underline;">$1</a>`);
        s = s.replace(/\[Nexus:\s*([^\]>]+?)(?:\s*&gt;\s*[^\]]+)?\]/g, (m, relPath) => {
            const cleanRel = String(relPath ?? "").trim();
            if (!cleanRel)
                return m;
            return `<a href="nexus://${encodeURIComponent(cleanRel)}" style="color:${accentHex};text-decoration:underline;">[${cleanRel}]</a>`;
        });
        s = s.replace(/~~([^~\n]+)~~/g, "<s>$1</s>");
        s = s.replace(/\*\*\*([^*\n]+)\*\*\*/g, "<b><i>$1</i></b>");
        s = s.replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>");
        s = s.replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,!?:;]|$)/g, "$1<i>$2</i>");

        const lines = s.split("\n");
        const renderedLines = [];
        for (let i = 0; i < lines.length; ++i) {
            let ln = lines[i];
            // Markdown table detection: header row + |---|---| separator row
            if (/^\s*\|.+\|\s*$/.test(ln) && i + 1 < lines.length && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1])) {
                const parseCells = rowStr => rowStr.trim().replace(/^\||\|$/g, "").split("|").map(c => c.trim());
                const headers = parseCells(ln);
                let tbl = `<table cellspacing="0" cellpadding="3" style="margin:4px 0;border-collapse:collapse;"><tr>`;
                for (let h = 0; h < headers.length; ++h)
                    tbl += `<th align="left" style="border-bottom:1px solid ${mutedHex};padding-right:10px;"><b>${headers[h]}</b></th>`;
                tbl += `</tr>`;
                i += 2;
                while (i < lines.length && /^\s*\|.+\|\s*$/.test(lines[i])) {
                    const cells = parseCells(lines[i]);
                    tbl += `<tr>`;
                    for (let c = 0; c < Math.max(headers.length, cells.length); ++c)
                        tbl += `<td style="padding-right:10px;">${cells[c] ?? ""}</td>`;
                    tbl += `</tr>`;
                    i += 1;
                }
                i -= 1;
                tbl += `</table>`;
                renderedLines.push(tbl);
                continue;
            }
            if (/^\s*&gt;\s?/.test(ln)) {
                const body = ln.replace(/^\s*&gt;\s?/, "");
                ln = `<span style="color:${mutedHex};">&nbsp;┃&nbsp;<i>${body}</i></span>`;
            } else if (/^\s*#{1,4}\s+/.test(ln)) {
                ln = "<b>" + ln.replace(/^\s*#{1,4}\s+/, "") + "</b>";
            } else if (/^\s*[-*•]\s+/.test(ln)) {
                ln = "• " + ln.replace(/^\s*[-*•]\s+/, "");
            } else if (/^\s*(\d+)\.\s+/.test(ln)) {
                ln = ln.replace(/^\s*(\d+)\.\s+/, "<b>$1.</b> ");
            }
            renderedLines.push(ln);
        }
        let out = renderedLines.join("<br/>");
        out = out.replace(/\u0000INLINECODE_(\d+)\u0000/g, (_, i) => inlineCodes[Number(i)] ?? "");
        out = out.replace(/\u0000CODEBLOCK_(\d+)\u0000/g, (_, i) => codeBlocks[Number(i)] ?? "");
        return out;
    }

    property string lastCopiedText: ""
    property int lastCopiedBubbleIndex: -1
    property int activeSelectionBubbleIndex: -1
    property int activePressBubbleCount: 0
    property int focusedSelectableCount: 0
    property bool thinkingPreviewExpanded: true
    property int thinkingAnimTick: 0
    readonly property bool bubblePointerPressed: activePressBubbleCount > 0
    readonly property bool anySelectableTextFocused: focusedSelectableCount > 0
    TextEdit {
        id: clipboardHelper
        visible: false
    }
    Timer {
        id: copyFeedbackTimer
        interval: 1500
        repeat: false
        onTriggered: root.lastCopiedBubbleIndex = -1
    }
    Timer {
        id: thinkingPulseTimer
        interval: 260
        repeat: true
        running: root.visible && root.editing && !root.editorMode && AquaMind.isWorking
        onTriggered: root.thinkingAnimTick = (root.thinkingAnimTick + 1) % 3
    }
    function findChildByObjectName(item, targetName) {
        if (!item)
            return null;
        if (item.objectName === targetName)
            return item;
        if (item.contentItem && item.contentItem !== item) {
            const cMatch = findChildByObjectName(item.contentItem, targetName);
            if (cMatch)
                return cMatch;
        }
        const kids = item.children ?? [];
        for (let i = 0; i < kids.length; ++i) {
            const match = findChildByObjectName(kids[i], targetName);
            if (match)
                return match;
        }
        const dataKids = item.data ?? [];
        for (let i = 0; i < dataKids.length; ++i) {
            const match = findChildByObjectName(dataKids[i], targetName);
            if (match)
                return match;
        }
        return null;
    }
    property var _bubbleTextRegistry: ({})
    function registerBubbleText(index, item): void {
        const idx = Number(index);
        if (idx < 0 || !item)
            return;
        root._bubbleTextRegistry[idx] = item;
    }
    function unregisterBubbleText(index, item = null): void {
        const idx = Number(index);
        if (idx < 0)
            return;
        if (!item || root._bubbleTextRegistry[idx] === item)
            delete root._bubbleTextRegistry[idx];
    }
    function getBubbleTextItem(index) {
        const idx = Number(index);
        if (idx < 0)
            return null;
        const cached = root._bubbleTextRegistry[idx];
        if (cached && cached.objectName === ("aquaChatBubbleText-" + idx))
            return cached;
        return root.findChildByObjectName(transcript, "aquaChatBubbleText-" + idx);
    }
    function clearOtherSelections(exceptIndex = -999): void {
        const keep = Number(exceptIndex);
        if (keep !== -3) {
            if (String(streamingPreviewTextItem.selectedText ?? "").length > 0)
                streamingPreviewTextItem.deselect();
            streamingPreviewTextItem.cachedSelectedText = "";
        }
        const keys = Object.keys(root._bubbleTextRegistry);
        for (let k = 0; k < keys.length; ++k) {
            const idx = Number(keys[k]);
            if (idx === keep)
                continue;
            const textItem = root._bubbleTextRegistry[keys[k]];
            if (textItem) {
                if (String(textItem.selectedText ?? "").length > 0)
                    textItem.deselect();
                if ("cachedSelectedText" in textItem)
                    textItem.cachedSelectedText = "";
            }
        }
    }
    function resetSelectionState(): void {
        copyFeedbackTimer.stop();
        root.clearOtherSelections(-999);
        root.activeSelectionBubbleIndex = -1;
        root.lastCopiedBubbleIndex = -1;
        root.activePressBubbleCount = 0;
    }
    function copyTextToClipboard(textValue, bubbleIdx = -1): bool {
        const val = String(textValue ?? "");
        if (!val)
            return false;
        root.lastCopiedText = val;
        root.lastCopiedBubbleIndex = Number(bubbleIdx);
        copyFeedbackTimer.restart();
        clipboardHelper.text = val;
        clipboardHelper.selectAll();
        clipboardHelper.copy();
        try {
            if (typeof AquaMind !== "undefined" && AquaMind && typeof AquaMind.copyToClipboard === "function")
                AquaMind.copyToClipboard(val);
            else if (typeof Quickshell !== "undefined" && Quickshell && "clipboardText" in Quickshell)
                Quickshell.clipboardText = val;
        } catch (e) {}
        return true;
    }
    function selectBubbleText(index, startPos = 0, endPos = -1): string {
        const idx = Number(index);
        if (idx >= 0 && idx < transcript.count)
            transcript.positionViewAtIndex(idx, ListView.Contain);
        const textItem = root.getBubbleTextItem(idx);
        if (!textItem)
            return "";
        root.clearOtherSelections(idx);
        if (Number(endPos) < 0)
            textItem.selectAll();
        else
            textItem.select(Number(startPos), Number(endPos));
        const sel = String(textItem.selectedText ?? "");
        if ("cachedSelectedText" in textItem)
            textItem.cachedSelectedText = sel;
        root.activeSelectionBubbleIndex = sel.length > 0 ? idx : -1;
        return sel;
    }
    function copyBubbleText(index, directTextItem = null): string {
        const idx = Number(index);
        if (!directTextItem && idx >= 0 && idx < transcript.count)
            transcript.positionViewAtIndex(idx, ListView.Contain);
        const textItem = directTextItem || root.getBubbleTextItem(idx);
        const fallbackContent = (idx >= 0 && idx < AquaMind.history.length) ? String(AquaMind.history[idx]?.content ?? "") : "";
        const liveSel = textItem ? String(textItem.selectedText ?? "") : "";
        const cachedSel = (textItem && textItem.cachedSelectedText !== undefined) ? String(textItem.cachedSelectedText ?? "") : "";
        const activeSel = liveSel.length > 0 ? liveSel : cachedSel;
        const chosen = activeSel.length > 0 ? activeSel : (textItem && textItem.rawContent !== undefined ? String(textItem.rawContent) : (textItem ? String(textItem.text ?? "") : fallbackContent));
        if (!root.copyTextToClipboard(chosen, idx))
            return "";
        if (textItem && "cachedSelectedText" in textItem && liveSel.length === 0) {
            textItem.cachedSelectedText = "";
            if (root.activeSelectionBubbleIndex === idx)
                root.activeSelectionBubbleIndex = -1;
        }
        return chosen;
    }
    function copyActiveSelection(): bool {
        const streamSel = String(streamingPreviewTextItem.selectedText || streamingPreviewTextItem.cachedSelectedText || "");
        if (root.activeSelectionBubbleIndex === -3 && streamingPreviewTextItem.visible && streamSel.length > 0)
            return root.copyTextToClipboard(streamSel, -3);
        if (root.activeSelectionBubbleIndex >= 0 && root.activeSelectionBubbleIndex < transcript.count) {
            const activeItem = root.getBubbleTextItem(root.activeSelectionBubbleIndex);
            const activeSel = activeItem ? String(activeItem.selectedText || activeItem.cachedSelectedText || "") : "";
            if (activeSel.length > 0)
                return root.copyTextToClipboard(activeSel, root.activeSelectionBubbleIndex);
        }
        if (streamingPreviewTextItem.visible && streamSel.length > 0)
            return root.copyTextToClipboard(streamSel, -3);
        const keys = Object.keys(root._bubbleTextRegistry);
        for (let k = 0; k < keys.length; ++k) {
            const idx = Number(keys[k]);
            const textItem = root._bubbleTextRegistry[keys[k]];
            const itemSel = textItem ? String(textItem.selectedText || textItem.cachedSelectedText || "") : "";
            if (itemSel.length > 0)
                return root.copyTextToClipboard(itemSel, idx);
        }
        return false;
    }

    readonly property bool backgroundThinkingBubble: false

    TextMetrics {
        id: mascotSpeechMetrics
        font.family: speechText.font.family
        font.pixelSize: Appearance.font.pixelSize.small
        text: speechText.displaySpeech
    }
    readonly property real mascotBubbleWidth: {
        const maxW = Math.min(336, Math.max(204, outputWidth - 32));
        const minW = Math.min(maxW, 204);
        return Math.min(maxW, Math.max(minW, Math.ceil(mascotSpeechMetrics.advanceWidth) + 34));
    }
    readonly property real baseChatCompactWidth: wardrobeOpen
        ? Math.min(440, Math.max(280, outputWidth - 32))
        : Math.min(380, Math.max(240, outputWidth - 32))
    readonly property real compactPanelWidth: root.sidebarVisualActive
        ? Math.min(Math.max(574, outputWidth - 24), Math.round(baseChatCompactWidth + root.sidebarOffset))
        : baseChatCompactWidth
    readonly property real expandedSwarmWidth: Math.min(Math.max(420, outputWidth - 24), Math.round(compactPanelWidth + swarmSidebarTargetWidth + 10))
    readonly property real baseCloudWidth: embeddedMode ? (parent ? parent.width : outputWidth) : panelMode ? Math.round(compactPanelWidth + (expandedSwarmWidth - compactPanelWidth) * effectiveSwarmProgress) : (root.isMascotBubble ? root.mascotBubbleWidth : Math.min(380, Math.max(220, outputWidth - 32)))
    width: embeddedMode ? baseCloudWidth : Math.round(baseCloudWidth * editorScaleFactor)
    focus: visible && (!editing || (!message.activeFocus && !message.focus && !sudoPasswordField.activeFocus && !sudoPasswordField.focus && !editorTextArea.activeFocus && !editorTextArea.focus && !root.hasA2uiInputFocus && !root.hasSidebarInputFocus && !(chatSidebarLoader.active && chatSidebarLoader.focus) && !root._pendingFocusSidebarSearch && !root.anySelectableTextFocused))
    function closePopup(): void {
        root.profileStage = 0;
        root.chatCheckInField = "";
        root.slashMenuDismissed = false;
        root.swarmOpen = false;
        root.wardrobeOpen = false;
        if (root.embeddedMode) {
            if (root.pocketOpen)
                root.embeddedPocketOpen = false;
            return;
        }
        message.focus = false;
        if (root.pocketOpen)
            AquaPocket.close();
        AquaMind.dismiss();
    }
    function handleEscape(): bool {
        if (!root.visible)
            return false;
        if (root.voiceStageActive) {
            AquaMind.cancelVoiceMode();
            return true;
        }
        if (root.slashMenuOpen) {
            root.slashMenuDismissed = true;
            return true;
        }
        if (root.profileStage !== 0) {
            root.profileStage = 0;
            Qt.callLater(() => {
                if (!root._destroyed && root.editing && !root.voiceStageActive)
                    root.focusPrimaryInput();
            });
            return true;
        }
        if (root.chatCheckInField !== "") {
            root.chatCheckInField = "";
            return true;
        }
        if (root.hasA2uiInputFocus) {
            root.focusedA2uiInputCount = 0;
            root.focusPrimaryInput();
            return true;
        }
        if (clarificationCard.visible) {
            AquaMind.dismissClarification();
            return true;
        }
        if (root.editorMode) {
            AquaMind.closeEditorPopup();
            return true;
        }
        if (root.wardrobeOpen && root.activeWardrobePane && root.activeWardrobePane.clearSearchIfActive())
            return true;
        if (root.embeddedMode) {
            if (root.wardrobeOpen) {
                root.wardrobeOpen = false;
                return true;
            }
            if (root.swarmOpen) {
                root.swarmOpen = false;
                return true;
            }
            if (root.embeddedPocketOpen) {
                root.embeddedPocketOpen = false;
                return true;
            }
            return false;
        }
        root.closePopup();
        return true;
    }
    Shortcut {
        sequences: ["Escape"]
        enabled: root.popupOpen && !Boolean(root.Window.window?.hasPerimeterEscapeRouter)
        context: Qt.WindowShortcut
        autoRepeat: false
        onActivated: root.handleEscape()
        onActivatedAmbiguously: root.handleEscape()
    }
    function toggleLeftSidebar(): void {
        if (root.wardrobeOpen) {
            root.wardrobeOpen = false;
            if (!root.embeddedMode)
                AquaMind.openChat();
        }
        if (root.pocketOpen) {
            if (root.embeddedMode)
                root.embeddedPocketOpen = false;
            else
                AquaMind.openChat();
        }
        if (AquaMind.contextOpen && !root.embeddedMode)
            AquaMind.openChat();
        const hadSidebarFocus = root.hasSidebarInputFocus || root._pendingFocusSidebarSearch;
        const nextOpen = !root.sidebarOpen;
        if (nextOpen && !root.canShowBothSidebarsSideBySide && root.swarmOpen)
            root.swarmOpen = false;
        root.sidebarOpen = nextOpen;
        if (root.sidebarOpen) {
            if (AquaMind.threads.length === 0)
                AquaMind.refreshThreads();
        } else if (hadSidebarFocus) {
            root._pendingFocusSidebarSearch = false;
            root.wantsKeyboardFocus = true;
            Qt.callLater(() => {
                if (!root._destroyed && root.visible && !root.sidebarOpen) {
                    if (root.editing && !root.voiceStageActive)
                        root.focusPrimaryInput();
                    else
                        root.forceActiveFocus();
                }
            });
        }
    }
    function openSidebarAndFocusSearch(): void {
        if (root.wardrobeOpen) {
            root.wardrobeOpen = false;
            if (!root.embeddedMode)
                AquaMind.openChat();
        }
        if (root.pocketOpen) {
            if (root.embeddedMode)
                root.embeddedPocketOpen = false;
            else
                AquaMind.openChat();
        }
        if (AquaMind.contextOpen && !root.embeddedMode)
            AquaMind.openChat();
        if (!root.sidebarOpen) {
            if (!root.canShowBothSidebarsSideBySide && root.swarmOpen)
                root.swarmOpen = false;
            root.sidebarOpen = true;
            if (AquaMind.threads.length === 0)
                AquaMind.refreshThreads();
        }
        root.wantsKeyboardFocus = true;
        if (chatSidebarLoader.status === Loader.Ready && chatSidebarLoader.item && typeof chatSidebarLoader.item.focusSearch === "function") {
            root._pendingFocusSidebarSearch = false;
            chatSidebarLoader.item.focusSearch();
        } else {
            root._pendingFocusSidebarSearch = true;
        }
    }
    function handleChatboxShortcut(event): bool {
        if (!event || !root.panelMode || root.editorMode)
            return false;
        const ctrl = Boolean(event.modifiers & Qt.ControlModifier);
        const shift = Boolean(event.modifiers & Qt.ShiftModifier);
        const alt = Boolean(event.modifiers & Qt.AltModifier);
        if (!ctrl || alt)
            return false;
        if (!shift && event.key === Qt.Key_B) {
            root.toggleLeftSidebar();
            event.accepted = true;
            return true;
        }
        if (shift && event.key === Qt.Key_N) {
            if (root.wardrobeOpen) {
                root.wardrobeOpen = false;
                if (!root.embeddedMode)
                    AquaMind.openChat();
            }
            if (root.pocketOpen) {
                if (root.embeddedMode)
                    root.embeddedPocketOpen = false;
                else
                    AquaMind.openChat();
            }
            if (AquaMind.contextOpen && !root.embeddedMode)
                AquaMind.openChat();
            if (!root.embeddedMode && !AquaMind.conversationOpen)
                AquaMind.openChat();
            const curProjId = String(AquaMind.activeThread?.projectId ?? "");
            AquaMind.createThread("", curProjId);
            root.focusPrimaryInput();
            event.accepted = true;
            return true;
        }
        if (shift && event.key === Qt.Key_S) {
            if (root.swarmOpen) {
                const hadSwarmFocus = root.hasSwarmInputFocus;
                root.swarmOpen = false;
                if (hadSwarmFocus) {
                    root.wantsKeyboardFocus = true;
                    Qt.callLater(() => {
                        if (!root._destroyed && root.visible && !root.swarmOpen) {
                            if (root.editing && !root.voiceStageActive)
                                root.focusPrimaryInput();
                            else
                                root.forceActiveFocus();
                        }
                    });
                }
            } else {
                root.openSwarm();
            }
            event.accepted = true;
            return true;
        }
        if (!shift && event.key === Qt.Key_F) {
            root.openSidebarAndFocusSearch();
            event.accepted = true;
            return true;
        }
        return false;
    }
    Keys.onPressed: event => {
        if (root.handleChatboxShortcut(event))
            return;
        if ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_Period && AquaMind.isWorking) {
            AquaMind.cancel();
            event.accepted = true;
            return;
        }
        if ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_C && root.copyActiveSelection()) {
            event.accepted = true;
            return;
        }
        if (root.voiceStageActive && (event.key === Qt.Key_Return || event.key === Qt.Key_Enter)) {
            event.accepted = true;
            if (AquaMind.voiceRecording)
                AquaMind.finishVoiceMode(AquaMind.voiceAutoSend);
            return;
        }
    }
    Keys.onEscapePressed: event => {
        if (root.handleEscape())
            event.accepted = true;
    }
    Connections {
        target: AquaMind
        function onTextChanged(): void {
            if (root.isMascotBubble && AquaMind.text.length > 0) {
                root.mascotPointerOccluded = false;
                root._lastOcclusionDist = -1;
                mascotOcclusionSafetyTimer.stop();
                if (!root.actorCurrentlyHovered)
                    root.mascotRevealPinned = false;
                root._syncMascotExpiryPause();
            }
        }
        function onContextOpenChanged(): void {
            if (AquaMind.contextOpen) {
                root.wardrobeOpen = false;
                AquaPocket.close();
                if (!root.editing)
                    Qt.callLater(() => {
                        if (typeof root !== "undefined" && root && AquaMind.contextOpen && !root.editing)
                            root.forceActiveFocus();
                    });
            }
        }
        function onHistoryChanged(): void {
            if (root.pendingJumpTurnIndex >= 0 && (!root.pendingJumpThreadId || root.pendingJumpThreadId === AquaMind.activeThreadId)) {
                Qt.callLater(() => {
                    if (typeof root !== "undefined" && root && root.pendingJumpTurnIndex >= 0 && (!root.pendingJumpThreadId || root.pendingJumpThreadId === AquaMind.activeThreadId)) {
                        const targetIdx = root.pendingJumpTurnIndex;
                        root.stickToBottom = false;
                        if (root.jumpToChatTurn(targetIdx)) {
                            root.pendingJumpTurnIndex = -1;
                            root.pendingJumpThreadId = "";
                        }
                    }
                });
                return;
            }
            if (root.editing && !AquaMind.historyLoadingOlder) {
                Qt.callLater(() => {
                    if (typeof root !== "undefined" && root && root.editing && !AquaMind.historyLoadingOlder)
                        root.scrollToLatestMessage();
                });
            }
        }
    }
    readonly property bool mascotHoverActionsActive: root.isMascotBubble && !root.mascotPassThrough && (root.cloudHovered || root.mascotRevealPinned)
    property real mascotHoverActionsProgress: mascotHoverActionsActive ? 1.0 : 0.0
    Behavior on mascotHoverActionsProgress {
        enabled: Appearance.animationsEnabled && root.visible
        NumberAnimation {
            duration: 140
            easing.type: Easing.OutCubic
        }
    }
    readonly property real mascotHoverActionsHeight: Math.round((content.spacing + 28) * mascotHoverActionsProgress)
    readonly property real nonEditingContentHeight: AquaMind.contextOpen ? content.implicitHeight : speechText.implicitHeight + (AquaMind.checkInStage.length > 0 ? content.spacing + 28 : 0) + (mascotActionChipRow.visible ? content.spacing + mascotActionChipRow.height : 0) + mascotHoverActionsHeight
    readonly property real compactPanelHeight: wardrobeOpen ? Math.min(540, Math.max(320, outputHeight - 48)) : Math.min(440, Math.max(280, outputHeight - 48))
    readonly property real expandedSwarmHeight: Math.min(540, Math.max(340, outputHeight - 48))
    readonly property real baseCloudHeight: embeddedMode ? (parent ? parent.height : outputHeight) : (editing || pocketOpen || wardrobeOpen || swarmVisualActive) ? Math.round(compactPanelHeight + (expandedSwarmHeight - compactPanelHeight) * effectiveSwarmProgress) : nonEditingContentHeight + bodyTop + 12
    height: embeddedMode ? baseCloudHeight : Math.round(baseCloudHeight * editorScaleFactor)
    visible: embeddedMode || (allowed && actor && actor.visible && actor.inputReady && (pocketOpen || wardrobeOpen || swarmOpen || AquaMind.text.length > 0 || AquaMind.conversationOpen || AquaMind.contextOpen))
    opacity: root.mascotDitherShaderActive ? 1.0 : (root.isMascotBubble ? Math.max(0.14, 1.0 - root.mascotOcclusionProgress * 0.82) : 1.0)
    Behavior on opacity {
        enabled: Appearance.animationsEnabled && root.visible
        NumberAnimation {
            duration: 150
            easing.type: Easing.OutCubic
        }
    }
    layer.enabled: root.mascotDitherShaderActive
    layer.smooth: true
    layer.effect: ShaderEffect {
        property var source
        property vector2d bubbleSize: Qt.vector2d(Math.max(1, root.width), Math.max(1, root.height))
        property real occlusion: root.mascotOcclusionProgress
        property real cellPx: 2.0
        fragmentShader: Qt.resolvedUrl("AquaOcclusionDither.frag.qsb")
        onStatusChanged: if (status === ShaderEffect.Error)
            root.mascotDitherShaderError = true
    }
    readonly property real actorVisualScale: (visible && actor) ? Math.max(.1, Number(actor.scale) || 1) : 1
    readonly property real actorVisualWidth: (visible && actor) ? actor.width * actorVisualScale : 0
    readonly property real actorVisualHeight: (visible && actor) ? actor.height * actorVisualScale : 0
    readonly property real actorVisualLeft: (visible && actor) ? actor.x + (actor.width - actorVisualWidth) / 2 : 0
    readonly property real actorVisualTop: (visible && actor) ? actor.y + (actor.height - actorVisualHeight) / 2 : 0
    readonly property real actorVisualBottom: actorVisualTop + actorVisualHeight
    readonly property real actorCenterX: actorVisualLeft + actorVisualWidth / 2
    readonly property real actorCenterY: actorVisualTop + actorVisualHeight / 2
    readonly property real anchorGap: Math.max(6, Math.min(10, actorVisualHeight * .08))
    readonly property real mascotBesideActorX: {
        if (!root.isMascotBubble)
            return -1;
        const rx = root.actorVisualLeft + root.actorVisualWidth + root.anchorGap;
        const lx = root.actorVisualLeft - root.anchorGap - root.width;
        if (root.actorEdge === "left") {
            return (rx + root.width <= root.outputWidth - 12) ? rx : -1;
        }
        if (root.actorEdge === "right") {
            return (lx >= 12) ? lx : -1;
        }
        const rFits = (rx + root.width <= root.outputWidth - 12);
        const lFits = (lx >= 12);
        if (root.actorCenterX >= root.outputWidth * 0.5) {
            if (rFits)
                return rx;
            if (lFits)
                return lx;
        } else {
            if (lFits)
                return lx;
            if (rFits)
                return rx;
        }
        return -1;
    }
    readonly property bool mascotSideEligible: root.isMascotBubble && AquaMind.ambientBubblePlacement !== "above"
    readonly property real mascotHorizontalSideX: root.mascotSideEligible ? root.mascotBesideActorX : -1
    readonly property bool mascotSidePlaced: root.mascotSideEligible && root.mascotHorizontalSideX >= 0
    x: embeddedMode ? 0 : (visible ? (root.mascotSidePlaced ? root.mascotHorizontalSideX : Math.max(12, Math.min(outputWidth - width - 12, actorCenterX - width / 2))) : 0)
    y: embeddedMode ? 0 : (visible ? (
        root.mascotSidePlaced
            ? (root.actorEdge === "bottom"
                ? Math.max(root.topSafeInset, Math.min(outputHeight - height - root.bottomSafeInset, actorVisualBottom - height))
                : (root.actorEdge === "top"
                    ? Math.max(root.topSafeInset, Math.min(outputHeight - height - root.bottomSafeInset, actorVisualTop))
                    : Math.max(root.topSafeInset, Math.min(outputHeight - height - root.bottomSafeInset, actorCenterY - height / 2))))
            : ((root.isMascotBubble && root.actorEdge === "top")
                ? Math.min(outputHeight - height - root.bottomSafeInset, actorVisualBottom + anchorGap)
                : (actorVisualTop - height - anchorGap >= (root.isMascotBubble ? root.topSafeInset : 12)
                    ? actorVisualTop - height - anchorGap
                    : Math.min(outputHeight - height - (root.isMascotBubble ? root.bottomSafeInset : 12), actorVisualBottom + anchorGap)))
    ) : 0)
    z: 240
    function containsScenePoint(point): bool {
        const local = root.mapFromItem(null, point.x, point.y);
        return visible && local.x >= 0 && local.x <= width && local.y >= 0 && local.y <= height;
    }

    // Outer Abyss shadow + glow matching AbyssField.frag outside pass
    Rectangle {
        visible: !root.embeddedMode
        anchors.fill: parent
        anchors.margins: -3
        radius: root.edgeRadius + 3
        opacity: root.isMascotBubble ? Math.max(0.0, 1.0 - root.mascotOcclusionProgress * 1.45) : 1.0
        color: AbyssStyle.glow
        border.width: 3
        border.color: AbyssStyle.shadow
    }

    // Screen-Edge-matched container
    Rectangle {
        objectName: "aquaCloudBackground"
        anchors.fill: parent
        radius: root.embeddedMode ? Appearance.rounding.normal : root.edgeRadius
        border.width: 1
        border.color: root.cloudBorderColor
        color: root.cloudColor
        gradient: Gradient {
            orientation: Gradient.Vertical
            GradientStop {
                position: 0.0
                color: root.edgeSurfaceColor(1.0)
            }
            GradientStop {
                position: 1.0
                color: root.edgeSurfaceColor(0.25)
            }
        }
    }

    // Unified Mochi-Style Header & Mode Switcher (Abyss Panel Style)
    RowLayout {
        id: unifiedHeader
        objectName: "aquaUnifiedHeader"
        readonly property bool _lightSurface: Qt.color(root.colTonalBase).hslLightness > 0.55
        readonly property color _ink: _lightSurface ? Appearance.colors.colOnLayer1 : AbyssStyle.textColor
        readonly property color _mutedInk: _lightSurface ? ColorUtils.applyAlpha(Appearance.colors.colOnLayer1, 0.68) : AbyssStyle.textColorMuted
        readonly property color _accent: _lightSurface ? Appearance.colors.colPrimary : AbyssStyle.accent
        visible: root.panelMode
        x: 12
        y: 10
        width: parent.width - 24
        height: 32
        spacing: 6

        RippleButton {
            id: sidebarToggleBtn
            objectName: "aquaChatSidebarToggle"
            Layout.preferredWidth: 30
            Layout.preferredHeight: 30
            implicitWidth: 30
            implicitHeight: 30
            buttonRadius: 15
            toggled: root.sidebarOpen
            colBackground: root.colBoxLayer
            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.14)
            colBackgroundToggled: Qt.alpha(AbyssStyle.accent, 0.24)
            colBackgroundToggledHover: Qt.alpha(AbyssStyle.accent, 0.32)
            onClicked: root.toggleLeftSidebar()
            StyledToolTip {
                extraVisibleCondition: sidebarToggleBtn.buttonHovered
                text: Translation.tr("Chats & Projects Sidebar")
            }
            contentItem: Item {
                MaterialSymbol {
                    anchors.centerIn: parent
                    text: root.sidebarOpen ? "left_panel_close" : "left_panel_open"
                    iconSize: 16
                    color: sidebarToggleBtn.toggled ? unifiedHeader._accent : unifiedHeader._ink
                }
            }
        }

        Rectangle {
            objectName: "aquaUnifiedModeTabs"
            Layout.fillWidth: true
            Layout.preferredHeight: 30
            implicitHeight: 30
            radius: 15
            color: root.colBoxLayer
            border.width: 1
            border.color: Qt.alpha(unifiedHeader._ink, 0.10)
            RowLayout {
                anchors.fill: parent
                anchors.margins: 3
                spacing: 3
                RippleButton {
                    id: chatTabBtn
                    objectName: "aquaUnifiedChatTab"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.fillHeight: true
                    implicitHeight: 24
                    buttonRadius: 12
                    toggled: root.editing
                    colBackground: "transparent"
                    colBackgroundHover: Qt.alpha(unifiedHeader._accent, 0.12)
                    colBackgroundToggled: Qt.alpha(unifiedHeader._accent, 0.22)
                    colBackgroundToggledHover: Qt.alpha(unifiedHeader._accent, 0.30)
                    onClicked: {
                        root.wardrobeOpen = false;
                        if (root.embeddedMode)
                            root.embeddedPocketOpen = false;
                        else
                            AquaMind.openChat();
                    }
                    Timer {
                        id: chatTabSpringTimer
                        interval: 350
                        repeat: false
                        onTriggered: {
                            if (chatTabDropArea.containsDrag && (root.pocketOpen || root.wardrobeOpen)) {
                                root.wardrobeOpen = false;
                                if (root.embeddedMode)
                                    root.embeddedPocketOpen = false;
                                else
                                    AquaMind.openChat();
                            }
                        }
                    }
                    DropArea {
                        id: chatTabDropArea
                        objectName: "aquaUnifiedChatTabDropArea"
                        anchors.fill: parent
                        onEntered: drag => {
                            drag.accepted = false;
                            if (root._acceptsFileDrag(drag)) {
                                drag.accept(Qt.CopyAction);
                                if (root.pocketOpen || root.wardrobeOpen)
                                    chatTabSpringTimer.restart();
                            }
                        }
                        onPositionChanged: drag => {
                            drag.accepted = false;
                            if (root._acceptsFileDrag(drag))
                                drag.accept(Qt.CopyAction);
                        }
                        onExited: chatTabSpringTimer.stop()
                        onDropped: drop => {
                            chatTabSpringTimer.stop();
                            drop.accepted = false;
                            root._attachDroppedEventToChat(drop);
                        }
                    }
                    Rectangle {
                        anchors.fill: parent
                        radius: 12
                        color: "transparent"
                        border.width: chatTabDropArea.containsDrag ? 1.5 : 0
                        border.color: unifiedHeader._accent
                    }
                    StyledToolTip {
                        extraVisibleCondition: chatTabBtn.buttonHovered
                        text: AquaMind.activeProject ? (String(AquaMind.activeProject.name) + " · " + AquaMind.activeThreadTitle) : (AquaMind.activeThreadTitle !== "New Chat" ? AquaMind.activeThreadTitle : Translation.tr("Chat"))
                    }
                    contentItem: Item {
                        clip: true
                        RowLayout {
                            anchors.centerIn: parent
                            width: Math.min(implicitWidth, Math.max(0, parent.width - 6))
                            spacing: 4
                            MaterialSymbol {
                                Layout.alignment: Qt.AlignVCenter
                                text: AquaMind.activeProject ? "folder_special" : "auto_awesome"
                                iconSize: 15
                                color: chatTabBtn.toggled ? unifiedHeader._accent : unifiedHeader._mutedInk
                            }
                            StyledText {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.alignment: Qt.AlignVCenter
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                                text: Translation.tr("Chat")
                                wrapMode: Text.NoWrap
                                elide: Text.ElideRight
                                font.pixelSize: Appearance.font.pixelSize.smallest
                                font.weight: chatTabBtn.toggled ? Font.DemiBold : Font.Normal
                                color: chatTabBtn.toggled ? unifiedHeader._ink : unifiedHeader._mutedInk
                            }
                            Rectangle {
                                id: chatThinkingDot
                                objectName: "aquaChatThinkingDot"
                                visible: (root.pocketOpen || root.wardrobeOpen) && (AquaMind.busy || AquaMind.isWorking)
                                Layout.alignment: Qt.AlignVCenter
                                Layout.preferredWidth: 6
                                Layout.preferredHeight: 6
                                width: 6
                                height: 6
                                radius: 3
                                color: unifiedHeader._accent
                            }
                        }
                    }
                }
                RippleButton {
                    id: pocketTabBtn
                    objectName: "aquaUnifiedPocketTab"
                    visible: AquaPocket.permitted
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.fillHeight: true
                    implicitHeight: 24
                    buttonRadius: 12
                    toggled: root.pocketOpen
                    colBackground: "transparent"
                    colBackgroundHover: Qt.alpha(unifiedHeader._accent, 0.12)
                    colBackgroundToggled: Qt.alpha(unifiedHeader._accent, 0.22)
                    colBackgroundToggledHover: Qt.alpha(unifiedHeader._accent, 0.30)
                    onClicked: {
                        root.swarmOpen = false;
                        root.openPocket();
                    }
                    Timer {
                        id: pocketTabSpringTimer
                        interval: 350
                        repeat: false
                        onTriggered: {
                            if (pocketTabDropArea.containsDrag && !root.pocketOpen) {
                                root.swarmOpen = false;
                                root.openPocket();
                            }
                        }
                    }
                    DropArea {
                        id: pocketTabDropArea
                        objectName: "aquaUnifiedPocketTabDropArea"
                        anchors.fill: parent
                        enabled: AquaPocket.permitted && AquaPocket.canSelect
                        onEntered: drag => {
                            drag.accepted = false;
                            if (root._acceptsPocketTabDrag(drag)) {
                                drag.accept(Qt.CopyAction);
                                if (!root.pocketOpen)
                                    pocketTabSpringTimer.restart();
                            }
                        }
                        onPositionChanged: drag => {
                            drag.accepted = false;
                            if (root._acceptsPocketTabDrag(drag))
                                drag.accept(Qt.CopyAction);
                        }
                        onExited: pocketTabSpringTimer.stop()
                        onDropped: drop => {
                            pocketTabSpringTimer.stop();
                            drop.accepted = false;
                            root._saveDroppedEventToPocket(drop);
                        }
                    }
                    Rectangle {
                        anchors.fill: parent
                        radius: 12
                        color: "transparent"
                        border.width: pocketTabDropArea.containsDrag ? 1.5 : 0
                        border.color: unifiedHeader._accent
                    }
                    contentItem: Item {
                        clip: true
                        RowLayout {
                            anchors.centerIn: parent
                            width: Math.min(implicitWidth, Math.max(0, parent.width - 6))
                            spacing: 3
                            MaterialSymbol {
                                Layout.alignment: Qt.AlignVCenter
                                text: "inventory_2"
                                iconSize: 14
                                color: pocketTabBtn.toggled ? unifiedHeader._accent : unifiedHeader._mutedInk
                            }
                            StyledText {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.alignment: Qt.AlignVCenter
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                                text: AquaPocket.items.length > 0 ? Translation.tr("Pocket") + " (" + AquaPocket.items.length + ")" : Translation.tr("Pocket")
                                elide: Text.ElideRight
                                font.pixelSize: Appearance.font.pixelSize.smallest
                                font.weight: pocketTabBtn.toggled ? Font.DemiBold : Font.Normal
                                color: pocketTabBtn.toggled ? unifiedHeader._ink : unifiedHeader._mutedInk
                            }
                        }
                    }
                }
                RippleButton {
                    id: wardrobeTabBtn
                    objectName: "aquaUnifiedWardrobeTab"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.fillHeight: true
                    implicitHeight: 24
                    buttonRadius: 12
                    toggled: root.wardrobeOpen
                    colBackground: "transparent"
                    colBackgroundHover: Qt.alpha(unifiedHeader._accent, 0.12)
                    colBackgroundToggled: Qt.alpha(unifiedHeader._accent, 0.22)
                    colBackgroundToggledHover: Qt.alpha(unifiedHeader._accent, 0.30)
                    onClicked: root.openWardrobe()
                    StyledToolTip {
                        extraVisibleCondition: wardrobeTabBtn.buttonHovered
                        text: Translation.tr("Habit Rewards & Wardrobe")
                    }
                    contentItem: Item {
                        clip: true
                        RowLayout {
                            anchors.centerIn: parent
                            width: Math.min(implicitWidth, Math.max(0, parent.width - 6))
                            spacing: 3
                            MaterialSymbol {
                                Layout.alignment: Qt.AlignVCenter
                                text: "checkroom"
                                iconSize: 14
                                color: wardrobeTabBtn.toggled ? unifiedHeader._accent : unifiedHeader._mutedInk
                            }
                            StyledText {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.alignment: Qt.AlignVCenter
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                                text: Translation.tr("Wardrobe")
                                elide: Text.ElideRight
                                font.pixelSize: Appearance.font.pixelSize.smallest
                                font.weight: wardrobeTabBtn.toggled ? Font.DemiBold : Font.Normal
                                color: wardrobeTabBtn.toggled ? unifiedHeader._ink : unifiedHeader._mutedInk
                            }
                        }
                    }
                }
            }
        }

        RippleButton {
            id: stopTtsQuickBtn
            objectName: "aquaStopTtsButton"
            visible: AquaMind.ttsSpeaking
            Layout.preferredWidth: 30
            Layout.preferredHeight: 30
            implicitWidth: 30
            implicitHeight: 30
            buttonRadius: 15
            colBackground: Qt.alpha(Appearance.colors.colError, 0.16)
            colBackgroundHover: Qt.alpha(Appearance.colors.colError, 0.28)
            onClicked: AquaMind.stopVoiceTts()
            StyledToolTip {
                extraVisibleCondition: stopTtsQuickBtn.buttonHovered
                text: Translation.tr("Stop TTS")
            }
            contentItem: Item {
                MaterialSymbol {
                    anchors.centerIn: parent
                    text: "stop_circle"
                    iconSize: 15
                    color: Appearance.colors.colError
                }
            }
        }

        RippleButton {
            id: pinChatQuickBtn
            objectName: "aquaPinChatButton"
            visible: !root.embeddedMode
            Layout.preferredWidth: 28
            Layout.preferredHeight: 30
            implicitWidth: 28
            implicitHeight: 30
            buttonRadius: 14
            toggled: AquaMind.conversationPinned
            colBackground: root.colBoxLayer
            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.16)
            colBackgroundToggled: Qt.alpha(AbyssStyle.accent, 0.24)
            colBackgroundToggledHover: Qt.alpha(AbyssStyle.accent, 0.32)
            onClicked: AquaMind.toggleConversationPinned()
            StyledToolTip {
                extraVisibleCondition: pinChatQuickBtn.buttonHovered
                text: AquaMind.conversationPinned ? Translation.tr("Unpin chat window") : Translation.tr("Pin chat window")
            }
            contentItem: Item {
                MaterialSymbol {
                    anchors.centerIn: parent
                    text: "keep"
                    iconSize: 14
                    color: pinChatQuickBtn.toggled ? unifiedHeader._accent : unifiedHeader._mutedInk
                }
            }
        }

        RippleButton {
            id: swarmSidebarToggleBtn
            objectName: "aquaSwarmSidebarToggle"
            Layout.preferredWidth: 30
            Layout.preferredHeight: 30
            implicitWidth: 30
            implicitHeight: 30
            buttonRadius: 15
            toggled: root.swarmOpen
            colBackground: root.colBoxLayer
            colBackgroundHover: Qt.alpha(unifiedHeader._accent, 0.16)
            colBackgroundToggled: Qt.alpha(unifiedHeader._accent, 0.24)
            colBackgroundToggledHover: Qt.alpha(unifiedHeader._accent, 0.32)
            onClicked: {
                if (root.swarmOpen) {
                    root.swarmOpen = false;
                } else {
                    root.openSwarm();
                }
            }
            StyledToolTip {
                extraVisibleCondition: swarmSidebarToggleBtn.buttonHovered
                text: Translation.tr("Swarm Right Sidebar (Board · Members · Graph)")
            }
            contentItem: Item {
                MaterialSymbol {
                    anchors.centerIn: parent
                    text: root.swarmOpen ? "right_panel_close" : "right_panel_open"
                    iconSize: 16
                    color: swarmSidebarToggleBtn.toggled || AquaMind.swarmBusy ? unifiedHeader._accent : unifiedHeader._ink
                }
                Rectangle {
                    visible: AquaMind.swarmBusy || AquaMind.swarmMembers.length > 1
                    width: 6
                    height: 6
                    radius: 3
                    anchors.top: parent.top
                    anchors.right: parent.right
                    anchors.topMargin: 5
                    anchors.rightMargin: 4
                    color: AquaMind.swarmBusy ? AbyssStyle.accent : Qt.rgba(0.32, 0.84, 0.58, 1.0)
                }
            }
        }
    }

    component CheckInRow: Item {
        id: choice
        required property string field
        required property var options
        required property string selectedValue
        width: content.width
        height: 28
        implicitWidth: content.width
        implicitHeight: 28
        Repeater {
            model: choice.options
            DialogButton {
                required property var modelData
                required property int index
                objectName: "aqua" + choice.field + "-" + modelData.value
                x: index * ((choice.width + 2) / 5)
                y: 0
                width: (choice.width - 8) / 5
                height: 28
                implicitHeight: 28
                padding: 3
                enabled: !AquaMind.busy
                buttonText: modelData.label
                toggled: choice.selectedValue === modelData.value
                colBackgroundToggled: Qt.alpha(AbyssStyle.accent, .2)
                colBackgroundToggledHover: Qt.alpha(AbyssStyle.accent, .3)
                onClicked: AquaMind.setCheckInChoice(choice.field, modelData.value)
            }
        }
    }

    Item {
        id: chatSidebarContainer
        objectName: "aquaChatSidebarViewport"
        readonly property real fullWidth: root.sidebarTargetWidth
        readonly property real maxAvailableWidth: Math.max(0, Math.floor(parent.width - 24 - root.swarmRightOffset - 120))
        readonly property real clippedWidth: root.sidebarVisualActive ? Math.max(0, Math.min(maxAvailableWidth, root.sidebarSlotWidth)) : 0
        x: 12
        y: root.bodyTop
        z: 4
        width: clippedWidth
        height: Math.max(0, root.height - root.bodyTop - 12)
        clip: true
        visible: chatSidebarLoader.active
        enabled: root.sidebarOpen
        opacity: Math.max(0.0, Math.min(1.0, root.effectiveSidebarProgress * 1.35))

        Loader {
            id: chatSidebarLoader
            objectName: "aquaChatSidebar"
            active: root.sidebarVisualActive
            visible: active
            x: Math.round(chatSidebarContainer.clippedWidth - chatSidebarContainer.fullWidth)
            y: 0
            width: chatSidebarContainer.fullWidth
            height: chatSidebarContainer.height
            readonly property bool isNarrow: item ? item.isNarrow : (width < 176)
            readonly property bool isVeryNarrow: item ? item.isVeryNarrow : (width < 156)
            readonly property bool isWide: item ? item.isWide : (width >= 230)
            readonly property string searchQuery: item ? item.searchQuery : ""
            function threadMatchesFilter(thread): bool {
                return item ? item.threadMatchesFilter(thread) : false;
            }
            asynchronous: (Quickshell.env("QT_QUICK_BACKEND") !== "software") && status !== Loader.Ready
            onLoaded: {
                if (root._pendingFocusSidebarSearch && item && typeof item.focusSearch === "function") {
                    root._pendingFocusSidebarSearch = false;
                    item.focusSearch();
                }
            }
            sourceComponent: Component {
                AquaChatSidebar {
                    anchors.fill: parent
                    mind: AquaMind
                    onThreadTurnSelected: (threadId, matchedTurnIndex) => {
                        const targetThread = String(threadId ?? "").trim();
                        root.pendingJumpThreadId = targetThread;
                        root.pendingJumpTurnIndex = Number(matchedTurnIndex);
                        if (!targetThread || targetThread === AquaMind.activeThreadId) {
                            Qt.callLater(() => {
                                if (typeof root !== "undefined" && root && root.pendingJumpTurnIndex >= 0 && (!root.pendingJumpThreadId || root.pendingJumpThreadId === AquaMind.activeThreadId)) {
                                    const targetIdx = root.pendingJumpTurnIndex;
                                    if (root.jumpToChatTurn(targetIdx)) {
                                        root.pendingJumpTurnIndex = -1;
                                        root.pendingJumpThreadId = "";
                                    }
                                }
                            });
                        }
                    }
                }
            }
        }
    }

    // Draggable edge resize handle for Sidebar (Codex Desktop style)
    Item {
        id: sidebarResizeHandle
        objectName: "aquaSidebarResizeHandle"
        visible: chatSidebarContainer.visible && root.sidebarOpen
        x: chatSidebarContainer.x + chatSidebarContainer.width
        y: chatSidebarContainer.y
        width: 10
        height: chatSidebarContainer.height
        z: 15
        opacity: Math.max(0.0, Math.min(1.0, root.effectiveSidebarProgress * 1.5))
        readonly property bool dragging: sidebarResizeMouse.pressed
        readonly property bool hovered: sidebarResizeMouse.containsMouse

        Rectangle {
            anchors.centerIn: parent
            width: parent.dragging || parent.hovered ? 3 : 2
            height: parent.dragging ? Math.max(36, parent.height * 0.55) : (parent.hovered ? Math.max(28, parent.height * 0.35) : 24)
            radius: 1.5
            color: parent.dragging ? AbyssStyle.accent : (parent.hovered ? Qt.alpha(AbyssStyle.accent, 0.72) : Qt.alpha(AbyssStyle.textColor, 0.16))
        }

        MouseArea {
            id: sidebarResizeMouse
            objectName: "aquaSidebarResizeMouse"
            anchors.fill: parent
            hoverEnabled: true
            preventStealing: true
            cursorShape: Qt.SplitHCursor
            property real pressStartSceneX: 0
            property real pressStartWidth: 186
            onPressed: mouse => {
                const gp = sidebarResizeMouse.mapToItem(null, mouse.x, mouse.y);
                pressStartSceneX = gp.x;
                pressStartWidth = root.sidebarTargetWidth;
            }
            onPositionChanged: mouse => {
                if (!pressed)
                    return;
                const gp = sidebarResizeMouse.mapToItem(null, mouse.x, mouse.y);
                const delta = gp.x - pressStartSceneX;
                root.resizeSidebarTo(pressStartWidth + delta);
            }
            onDoubleClicked: root.resizeSidebarTo(186)
        }
    }

    Item {
        id: content
        visible: !root.pocketOpen && !root.wardrobeOpen
        z: 6
        x: 12 + root.sidebarOffset
        y: root.bodyTop
        width: Math.max(120, parent.width - 24 - root.sidebarOffset - root.swarmRightOffset)
        height: root.editing ? root.height - root.bodyTop - 12 : root.nonEditingContentHeight
        property real spacing: 7
        readonly property real contextRowsImplicitHeight: (todayContextHeader.visible ? todayContextHeader.height + spacing : 0) + (speechText.visible ? speechText.implicitHeight : 0) + (todayContextRows.visible ? spacing + todayContextRows.implicitHeight : 0) + (controlsColumn.visible ? spacing + controlsColumn.targetHeight : 0)
        implicitHeight: contextRowsImplicitHeight
        RowLayout {
            id: todayContextHeader
            visible: AquaMind.contextOpen && !root.editing
            x: 0
            y: 0
            width: content.width
            height: 20
            implicitHeight: 20
            Layout.fillWidth: true
            spacing: 6
            MaterialSymbol {
                text: "menu_book"
                iconSize: 16
                color: AbyssStyle.accent
            }
            StyledText {
                Layout.fillWidth: true
                text: Translation.tr("Today")
                font.weight: Font.DemiBold
            }
        }
        StyledText {
            id: speechText
            objectName: "aquaSpeechText"
            readonly property string displaySpeech: root.compactBubbleSource(String(AquaMind.text ?? ""))
            readonly property bool useRichSpeech: root.containsMarkdownSyntax(displaySpeech)
            x: 0
            y: todayContextHeader.visible ? (todayContextHeader.height + content.spacing) : 0
            width: content.width
            Layout.fillWidth: true
            visible: !root.editing
            text: useRichSpeech ? root.formatBubbleMarkdown(displaySpeech, "speech") : displaySpeech
            textFormat: useRichSpeech ? Text.RichText : Text.PlainText
            wrapMode: Text.WordWrap
            font.pixelSize: Appearance.font.pixelSize.small
            Accessible.description: AquaMind.source === "ai" ? "AI reply" : "Companion message"
            onLinkActivated: link => root.handleBubbleLink(link, -1)
        }
        Item {
            id: mascotHoverActions
            objectName: "aquaMascotHoverActions"
            visible: root.mascotHoverActionsActive || root.mascotHoverActionsProgress > 0.01
            opacity: root.mascotHoverActionsProgress
            x: 0
            y: (mascotActionChipRow.visible ? (mascotActionChipRow.y + mascotActionChipRow.height) : (speechText.y + speechText.implicitHeight)) + Math.round(content.spacing * root.mascotHoverActionsProgress)
            width: content.width
            height: Math.round(28 * root.mascotHoverActionsProgress)
            clip: true
            z: 22

            Rectangle {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                height: 1
                color: Qt.alpha(AbyssStyle.textColor, 0.10)
            }

            Row {
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                spacing: 6

                RippleButton {
                    id: mascotReplyBtn
                    objectName: "aquaMascotReplyBtn"
                    height: 22
                    implicitHeight: 22
                    implicitWidth: mascotReplyInner.implicitWidth + 14
                    padding: 0; leftPadding: 0; rightPadding: 0; topPadding: 0; bottomPadding: 0
                    buttonRadius: 11
                    colBackground: Qt.alpha(AbyssStyle.accent, 0.16)
                    colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.28)
                    onClicked: AquaMind.replyToMascotRemark()
                    contentItem: Item {
                        anchors.fill: parent
                        Row {
                            id: mascotReplyInner
                            anchors.centerIn: parent
                            spacing: 4
                            MaterialSymbol { anchors.verticalCenter: parent.verticalCenter; text: "chat_bubble_outline"; iconSize: 12; color: AbyssStyle.accent }
                            StyledText { anchors.verticalCenter: parent.verticalCenter; text: Translation.tr("Reply"); font.pixelSize: Appearance.font.pixelSize.smallest - 1; font.weight: Font.Medium; color: AbyssStyle.textColor }
                        }
                    }
                }
                RippleButton {
                    id: mascotMuteAppBtn
                    objectName: "aquaMascotMuteAppBtn"
                    readonly property string boundApp: String(AquaMind._lastMascotFocusApp ?? "").trim()
                    visible: boundApp.length > 0
                    width: 22; height: 22
                    implicitWidth: 22; implicitHeight: 22
                    padding: 0; leftPadding: 0; rightPadding: 0; topPadding: 0; bottomPadding: 0
                    buttonRadius: 11
                    colBackground: root.colBoxLayer
                    colBackgroundHover: Qt.alpha(Appearance.colors.colError, 0.22)
                    onClicked: AquaMind.muteMascotApp(mascotMuteAppBtn.boundApp)
                    StyledToolTip {
                        extraVisibleCondition: mascotMuteAppBtn.buttonHovered
                        text: mascotMuteAppBtn.boundApp.length > 0
                            ? Translation.tr("Mute ambient remarks for %1 (1h)").arg(mascotMuteAppBtn.boundApp)
                            : Translation.tr("Mute ambient remarks for this app (1h)")
                    }
                    contentItem: MaterialSymbol {
                        anchors.centerIn: parent
                        text: "notifications_off"
                        iconSize: 13
                        color: Appearance.colors.colSubtext
                    }
                }
                RippleButton {
                    id: mascotDismissBtn
                    objectName: "aquaMascotDismissBtn"
                    width: 22; height: 22
                    implicitWidth: 22; implicitHeight: 22
                    padding: 0; leftPadding: 0; rightPadding: 0; topPadding: 0; bottomPadding: 0
                    buttonRadius: 11
                    colBackground: root.colBoxLayer
                    colBackgroundHover: root.colBoxHover
                    onClicked: AquaMind.dismissMascotRemark()
                    StyledToolTip {
                        extraVisibleCondition: mascotDismissBtn.buttonHovered
                        text: Translation.tr("Dismiss")
                    }
                    contentItem: MaterialSymbol { anchors.centerIn: parent; text: "close"; iconSize: 13; color: Appearance.colors.colSubtext }
                }
            }
        }
        Row {
            id: mascotActionChipRow
            objectName: "aquaMascotActionChipRow"
            visible: root.isMascotBubble && !root.mascotPassThrough && Boolean(AquaMind.lastMascotActionChip && AquaMind.lastMascotActionChip.label)
            x: 0
            y: speechText.y + speechText.implicitHeight + content.spacing
            width: content.width
            height: visible ? 26 : 0
            spacing: 6
            RippleButton {
                id: mascotActionChipBtn
                objectName: "aquaMascotActionChipBtn"
                height: 24
                width: Math.min(content.width, mascotChipInnerRow.implicitWidth + 18)
                implicitWidth: width
                implicitHeight: 24
                padding: 0
                leftPadding: 0
                rightPadding: 0
                topPadding: 0
                bottomPadding: 0
                buttonRadius: 12
                colBackground: Qt.alpha(AbyssStyle.accent, 0.14)
                colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.24)
                onClicked: {
                    const chip = AquaMind.lastMascotActionChip;
                    AquaMind.dismissMascotRemark();
                    if (chip && chip.prompt) {
                        AquaMind.openChat();
                        AquaMind.sendMessage(String(chip.prompt));
                    }
                }
                contentItem: Item {
                    anchors.fill: parent
                    clip: true
                    Row {
                        id: mascotChipInnerRow
                        anchors.centerIn: parent
                        spacing: 5
                        MaterialSymbol {
                            anchors.verticalCenter: parent.verticalCenter
                            text: "auto_awesome"
                            iconSize: 12
                            color: AbyssStyle.accent
                        }
                        StyledText {
                            id: mascotChipLbl
                            anchors.verticalCenter: parent.verticalCenter
                            text: String(AquaMind.lastMascotActionChip?.label ?? "")
                            maximumLineCount: 1
                            elide: Text.ElideRight
                            font.pixelSize: Appearance.font.pixelSize.smallest - 1
                            font.weight: Font.Medium
                            color: AbyssStyle.textColor
                        }
                    }
                }
            }
        }
        ColumnLayout {
            id: todayContextRows
            visible: AquaMind.contextOpen && !root.editing && AquaMind.checkInComplete
            x: 0
            y: (todayContextHeader.visible ? todayContextHeader.height + content.spacing : 0) + (speechText.visible ? speechText.implicitHeight + content.spacing : 0)
            width: content.width
            Layout.fillWidth: true
            StyledText {
                Layout.fillWidth: true
                text: Translation.tr("Mood") + ": " + AquaMind.userMood + "  ·  " + Translation.tr("Energy") + ": " + AquaMind.userEnergy + (AquaMind.userWeight.length > 0 ? ("  ·  " + Translation.tr("Weight") + ": " + AquaMind.userWeight + " kg") : "")
                wrapMode: Text.WordWrap
                color: Appearance.colors.colSubtext
            }
            Repeater {
                model: AquaMind.contextOpen ? AquaMind.reminderRows(DateTime.clock.date).slice(0, 6) : []
                StyledText {
                    required property var modelData
                    Layout.fillWidth: true
                    text: String(Math.floor(modelData.start / 60)).padStart(2, "0") + ":" + String(modelData.start % 60).padStart(2, "0") + " · " + modelData.title
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.pixelSize: Appearance.font.pixelSize.small
                }
            }
        }
        Rectangle {
            id: chatCheckInCard
            objectName: "aquaChatCheckInCard"
            visible: root.editing && !root.editorMode && !root.voiceStageActive && !root.swarmCoversChatBody
            x: 0
            y: 0
            width: content.width
            height: visible ? implicitHeight : 0
            implicitHeight: chatCheckInCol.implicitHeight + 10
            radius: Math.max(10, Math.min(14, root.edgeRadius - 6))
            color: root.colBoxLayer
            border.width: 1
            border.color: Qt.alpha(AbyssStyle.textColor, 0.08)
            ColumnLayout {
                id: chatCheckInCol
                anchors {
                    left: parent.left
                    right: parent.right
                    top: parent.top
                    margins: 5
                }
                spacing: 6
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    Flow {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: 4
                        RippleButton {
                            id: chatMoodBtn
                            objectName: "aquaChatMoodButton"
                            height: 22
                            implicitHeight: 22
                            implicitWidth: chatMoodRow.implicitWidth + 14
                            width: Math.min(parent.width, implicitWidth)
                            clip: true
                            buttonRadius: 11
                            toggled: root.activeChatCheckInField === "mood"
                            colBackground: root.colBoxLayer
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.14)
                            colBackgroundToggled: Qt.alpha(AbyssStyle.accent, 0.22)
                            colBackgroundToggledHover: Qt.alpha(AbyssStyle.accent, 0.30)
                            onClicked: {
                                root.profileStage = 0;
                                root.chatCheckInField = (root.activeChatCheckInField === "mood" ? "" : "mood");
                            }
                            contentItem: Item {
                                Row {
                                    id: chatMoodRow
                                    anchors.centerIn: parent
                                    spacing: 4
                                    MaterialSymbol {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: "mood"
                                        iconSize: 13
                                        color: chatMoodBtn.toggled || AquaMind.userMood ? AbyssStyle.accent : AbyssStyle.textColorMuted
                                    }
                                    StyledText {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: Translation.tr("Mood") + ": " + (AquaMind.userMood ? root.formatCheckInLabel("mood", AquaMind.userMood) : "—")
                                        font.pixelSize: Appearance.font.pixelSize.smallest
                                        font.weight: chatMoodBtn.toggled ? Font.DemiBold : Font.Normal
                                        color: chatMoodBtn.toggled ? AbyssStyle.textColor : Appearance.colors.colSubtext
                                    }
                                }
                            }
                        }
                        RippleButton {
                            id: chatEnergyBtn
                            objectName: "aquaChatEnergyButton"
                            height: 22
                            implicitHeight: 22
                            implicitWidth: chatEnergyRow.implicitWidth + 14
                            width: Math.min(parent.width, implicitWidth)
                            clip: true
                            buttonRadius: 11
                            toggled: root.activeChatCheckInField === "energy"
                            colBackground: root.colBoxLayer
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.14)
                            colBackgroundToggled: Qt.alpha(AbyssStyle.accent, 0.22)
                            colBackgroundToggledHover: Qt.alpha(AbyssStyle.accent, 0.30)
                            onClicked: {
                                root.profileStage = 0;
                                root.chatCheckInField = (root.activeChatCheckInField === "energy" ? "" : "energy");
                            }
                            contentItem: Item {
                                Row {
                                    id: chatEnergyRow
                                    anchors.centerIn: parent
                                    spacing: 4
                                    MaterialSymbol {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: "bolt"
                                        iconSize: 13
                                        color: chatEnergyBtn.toggled || AquaMind.userEnergy ? AbyssStyle.accent : AbyssStyle.textColorMuted
                                    }
                                    StyledText {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: Translation.tr("Energy") + ": " + (AquaMind.userEnergy ? root.formatCheckInLabel("energy", AquaMind.userEnergy) : "—")
                                        font.pixelSize: Appearance.font.pixelSize.smallest
                                        font.weight: chatEnergyBtn.toggled ? Font.DemiBold : Font.Normal
                                        color: chatEnergyBtn.toggled ? AbyssStyle.textColor : Appearance.colors.colSubtext
                                    }
                                }
                            }
                        }
                        RippleButton {
                            id: chatWeightBtn
                            objectName: "aquaChatWeightButton"
                            height: 22
                            implicitHeight: 22
                            implicitWidth: chatWeightRow.implicitWidth + 14
                            width: Math.min(parent.width, implicitWidth)
                            clip: true
                            buttonRadius: 11
                            toggled: root.activeChatCheckInField === "weight"
                            colBackground: root.colBoxLayer
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.14)
                            colBackgroundToggled: Qt.alpha(AbyssStyle.accent, 0.22)
                            colBackgroundToggledHover: Qt.alpha(AbyssStyle.accent, 0.30)
                            onClicked: {
                                root.profileStage = 0;
                                if (root.activeChatCheckInField === "weight") {
                                    root.chatCheckInField = "";
                                } else {
                                    root.chatCheckInField = "weight";
                                    chatWeightField.text = AquaMind.userWeight;
                                    Qt.callLater(() => {
                                        if (!root._destroyed && chatWeightField && chatWeightField.visible) {
                                            chatWeightField.forceActiveFocus();
                                            chatWeightField.selectAll();
                                        }
                                    });
                                }
                            }
                            contentItem: Item {
                                Row {
                                    id: chatWeightRow
                                    anchors.centerIn: parent
                                    spacing: 4
                                    MaterialSymbol {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: "monitor_weight"
                                        iconSize: 13
                                        color: chatWeightBtn.toggled || AquaMind.userWeight.length > 0 ? AbyssStyle.accent : AbyssStyle.textColorMuted
                                    }
                                    StyledText {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: AquaMind.userWeight.length > 0 ? (AquaMind.userWeight + " kg") : Translation.tr("Weight")
                                        font.pixelSize: Appearance.font.pixelSize.smallest
                                        font.weight: chatWeightBtn.toggled ? Font.DemiBold : Font.Normal
                                        color: chatWeightBtn.toggled ? AbyssStyle.textColor : Appearance.colors.colSubtext
                                    }
                                }
                            }
                        }
                    }
                    RippleButton {
                        id: chatOpenJournalBtn
                        objectName: "aquaChatOpenNexusJournal"
                        visible: AquaMind.journal.journalPath.length > 0 || (typeof AlisIntergration !== "undefined" && Boolean(AlisIntergration?.nexus?.vaultConfigured))
                        Layout.preferredWidth: 22
                        Layout.preferredHeight: 22
                        Layout.alignment: Qt.AlignTop
                        implicitWidth: 22
                        implicitHeight: 22
                        buttonRadius: 11
                        colBackground: root.colBoxLayer
                        colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.16)
                        onClicked: AquaMind.openJournal()
                        StyledToolTip {
                            extraVisibleCondition: chatOpenJournalBtn.buttonHovered
                            text: Translation.tr("Open journal")
                        }
                        contentItem: Item {
                            MaterialSymbol {
                                anchors.centerIn: parent
                                text: "open_in_new"
                                iconSize: 13
                                color: AbyssStyle.accent
                            }
                        }
                    }
                }
                RowLayout {
                    objectName: "aquaChatCheckInChoices"
                    visible: root.activeChatCheckInField === "mood" || root.activeChatCheckInField === "energy"
                    Layout.fillWidth: true
                    spacing: 4
                    Repeater {
                        model: root.activeChatCheckInField === "energy" ? root.energyOptions : root.moodOptions
                        RippleButton {
                            id: chatChoiceChip
                            required property var modelData
                            objectName: "aquaChatChoice-" + root.activeChatCheckInField + "-" + String(modelData.value)
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            Layout.preferredHeight: 24
                            implicitHeight: 24
                            buttonRadius: 10
                            enabled: !AquaMind.busy
                            toggled: (root.activeChatCheckInField === "energy" ? AquaMind.userEnergy : AquaMind.userMood) === modelData.value
                            colBackground: root.colBoxLayer
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.14)
                            colBackgroundToggled: Qt.alpha(AbyssStyle.accent, 0.24)
                            colBackgroundToggledHover: Qt.alpha(AbyssStyle.accent, 0.32)
                            onClicked: {
                                const targetField = root.activeChatCheckInField;
                                if (AquaMind.setChatCheckInChoice(targetField, modelData.value)) {
                                    if (targetField === "mood" && !AquaMind.userEnergy)
                                        root.chatCheckInField = "energy";
                                    else
                                        root.chatCheckInField = "";
                                }
                            }
                            contentItem: Item {
                                StyledText {
                                    anchors.centerIn: parent
                                    text: chatChoiceChip.modelData.label
                                    horizontalAlignment: Text.AlignHCenter
                                    font.pixelSize: Appearance.font.pixelSize.smallest
                                    font.weight: chatChoiceChip.toggled ? Font.DemiBold : Font.Normal
                                    color: chatChoiceChip.toggled ? AbyssStyle.textColor : Appearance.colors.colSubtext
                                }
                            }
                        }
                    }
                }
                RowLayout {
                    objectName: "aquaChatWeightRow"
                    visible: root.activeChatCheckInField === "weight"
                    Layout.fillWidth: true
                    spacing: 6
                    TextField {
                        id: chatWeightField
                        objectName: "aquaChatWeightInput"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        implicitHeight: 26
                        font.pixelSize: Appearance.font.pixelSize.smallest
                        color: AbyssStyle.textColor
                        placeholderText: Translation.tr("Weight (kg)")
                        placeholderTextColor: AbyssStyle.textColorMuted
                        inputMethodHints: Qt.ImhFormattedNumbersOnly
                        leftPadding: 8
                        rightPadding: 8
                        background: Rectangle {
                            radius: 9
                            color: root.colBoxLayer
                            border.width: 1
                            border.color: chatWeightField.activeFocus ? Qt.alpha(AbyssStyle.accent, 0.6) : Qt.alpha(AbyssStyle.textColor, 0.10)
                        }
                        onActiveFocusChanged: if (activeFocus)
                            root.wantsKeyboardFocus = true
                        Keys.onEscapePressed: event => {
                            root.chatCheckInField = "";
                            event.accepted = true;
                        }
                        onAccepted: {
                            if (AquaMind.setChatWeight(chatWeightField.text))
                                root.chatCheckInField = "";
                        }
                    }
                    RippleButton {
                        id: chatWeightSaveBtn
                        objectName: "aquaChatWeightSave"
                        Layout.preferredHeight: 26
                        Layout.preferredWidth: chatWeightSaveLabel.implicitWidth + 16
                        implicitHeight: 26
                        implicitWidth: Layout.preferredWidth
                        buttonRadius: 9
                        enabled: !AquaMind.busy && AquaMind.normalizeWeightInput(chatWeightField.text).length > 0
                        colBackground: Qt.alpha(AbyssStyle.accent, 0.22)
                        colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.34)
                        onClicked: {
                            if (AquaMind.setChatWeight(chatWeightField.text))
                                root.chatCheckInField = "";
                        }
                        contentItem: Item {
                            StyledText {
                                id: chatWeightSaveLabel
                                anchors.centerIn: parent
                                text: Translation.tr("Save")
                                font.pixelSize: Appearance.font.pixelSize.smallest
                                font.weight: Font.DemiBold
                                color: AbyssStyle.textColor
                            }
                        }
                    }
                }
            }
        }
        // Keep empty-state flex spacer active across all profileStage values so controlsColumn stays bottom-aligned
        Item {
            id: emptyStateSpacer
            visible: root.editing && !root.editorMode && AquaMind.history.length === 0 && !root.swarmCoversChatBody
            x: 0
            y: chatCheckInCard.visible ? (chatCheckInCard.height + content.spacing) : 0
            width: content.width
            height: Math.max(0, content.height - y - (thinkingCard.visible ? thinkingCard.height + content.spacing : 0) - (controlsColumn.visible ? controlsColumn.height + content.spacing : 0))
            Layout.fillWidth: true
            Layout.fillHeight: true
            Column {
                visible: root.profileStage === 0 && !root.slashMenuOpen && AquaMind.historyLoaded && !AquaMind.isWorking
                anchors.centerIn: parent
                width: Math.min(parent.width - 12, 320)
                spacing: 10
                StyledText {
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    text: "Splish! Ask anything, or / for commands."
                    textFormat: Text.PlainText
                    wrapMode: Text.WordWrap
                    color: Appearance.colors.colSubtext
                    font.pixelSize: Appearance.font.pixelSize.small
                }
                GridLayout {
                    objectName: "aquaStarterChipsRow"
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: parent.width
                    columns: width >= 244 ? 2 : 1
                    columnSpacing: 6
                    rowSpacing: 6
                    Repeater {
                        model: [
                            { id: "summarize-screen", label: "Summarize screen", icon: "screenshot_monitor", prompt: "Summarize what's on my screen right now", sendNow: true },
                            { id: "system-status", label: "System status", icon: "monitoring", prompt: "Check system status (CPU, RAM, disk, battery, network)", sendNow: true },
                            { id: "remind-15m", label: "Remind me in 15m", icon: "alarm", prompt: "Remind me in 15m to ", sendNow: false },
                            { id: "search-notes", label: "Search notes", icon: "search", prompt: "Search my notes for ", sendNow: false }
                        ]
                        delegate: RippleButton {
                            id: starterChipBtn
                            required property var modelData
                            objectName: "aquaStarterChip-" + modelData.id
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            Layout.preferredHeight: 28
                            implicitHeight: 28
                            leftPadding: 0
                            rightPadding: 0
                            topPadding: 0
                            bottomPadding: 0
                            buttonRadius: 10
                            colBackground: root.colBoxElevated
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.22)
                            onClicked: {
                                if (starterChipBtn.modelData.sendNow) {
                                    AquaMind.sendMessage(starterChipBtn.modelData.prompt);
                                } else {
                                    message.text = starterChipBtn.modelData.prompt;
                                    root.focusPrimaryInput();
                                    message.cursorPosition = message.text.length;
                                }
                            }
                            contentItem: Item {
                                clip: true
                                Row {
                                    id: starterChipRow
                                    anchors.centerIn: parent
                                    spacing: 5
                                    MaterialSymbol {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: starterChipBtn.modelData.icon
                                        iconSize: 14
                                        color: AbyssStyle.accent
                                    }
                                    StyledText {
                                        anchors.verticalCenter: parent.verticalCenter
                                        verticalAlignment: Text.AlignVCenter
                                        horizontalAlignment: Text.AlignHCenter
                                        width: Math.min(implicitWidth, Math.max(24, starterChipBtn.width - 32))
                                        elide: Text.ElideRight
                                        text: starterChipBtn.modelData.label
                                        font.pixelSize: Appearance.font.pixelSize.smallest
                                        color: Appearance.colors.colOnLayer1
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        Item {
            id: transcriptArea
            visible: root.editing && !root.editorMode && AquaMind.history.length > 0 && !root.swarmCoversChatBody
            onVisibleChanged: {
                if (visible)
                    root.scrollToLatestMessage();
            }
            x: 0
            y: chatCheckInCard.visible ? (chatCheckInCard.height + content.spacing) : 0
            width: content.width
            height: Math.max(80, content.height - y - (thinkingCard.visible ? thinkingCard.height + content.spacing : 0) - (controlsColumn.visible ? controlsColumn.height + content.spacing : 0))
            Layout.fillWidth: true
            Layout.fillHeight: true

            ListView {
                id: transcript
                objectName: "aquaChatHistory"
                x: 0
                y: 0
                width: Math.max(80, parent.width - (dotNavigatorRail.visible ? dotNavigatorRail.width + 4 : 0))
                height: parent.height
                clip: true
                spacing: 7
                interactive: !root.bubblePointerPressed
                model: AquaMind.history
                property bool readyForOlder: false
                onCountChanged: {
                    if (transcript.count === 0)
                        root.resetSelectionState();
                    if (AquaMind.historyLoadingOlder)
                        return;
                    root.activeTurnIndex = -1;
                    root.stickToBottom = true;
                    readyForOlder = false;
                    Qt.callLater(() => {
                        if (!root.editing)
                            return;
                        root.scrollToLatestMessage();
                    });
                }
                onHeightChanged: {
                    if (root.editing && root.stickToBottom && !AquaMind.historyLoadingOlder && root.pendingJumpTurnIndex < 0 && !transcript.moving && !transcript.dragging) {
                        root._snapTranscriptToBottom();
                    }
                }
                onWidthChanged: {
                    if (root.editing && root.stickToBottom && !AquaMind.historyLoadingOlder && root.pendingJumpTurnIndex < 0 && !transcript.moving && !transcript.dragging) {
                        root._snapTranscriptToBottom();
                    }
                }
                onMovementEnded: {
                    root.stickToBottom = transcript.atYEnd;
                }
                onContentYChanged: {
                    if (!root._snappingToBottom && (transcript.moving || transcript.dragging || contentY < root._lastSnapContentY - 4)) {
                        root.stickToBottom = transcript.atYEnd;
                        if (!root.stickToBottom)
                            scrollToBottomSettleTimer.stop();
                    }
                    if (readyForOlder && !scrollToBottomSettleTimer.running && contentY <= transcript.originY + 12 && AquaMind.historyHasMore && !AquaMind.busy)
                        AquaMind.loadHistory(true);
                }
                delegate: Item {
                    id: bubbleRow
                    required property var modelData
                    required property int index
                    property bool activityExpanded: false
                    readonly property var bubbleActivitySteps: {
                        const raw = modelData?.activitySteps;
                        const out = [];
                        if (raw && typeof raw.length === "number") {
                            for (let i = 0; i < raw.length; ++i) {
                                const ln = String(raw[i] ?? "").trim();
                                if (ln)
                                    out.push(ln);
                            }
                        }
                        return out;
                    }
                    readonly property bool hasActivitySteps: !fromUser && bubbleActivitySteps.length > 0
                    readonly property int workedSec: Math.max(1, Number(modelData?.workedSeconds ?? 1))
                    readonly property bool fromVoiceReply: !fromUser && modelData?.fromVoiceReply === true
                    readonly property bool voiceTranscriptPending: !fromUser && modelData?.voiceTranscriptPending === true
                    readonly property bool voiceTranscribed: !fromUser && modelData?.voiceTranscribed === true
                    readonly property string workedLabel: {
                        if (voiceTranscriptPending)
                            return "🔊 Speaking response · Transcribing text... " + (activityExpanded ? "▾" : "›");
                        const baseWorked = workedSec >= 60 ? ("Worked for " + Math.floor(workedSec / 60) + "m " + (workedSec % 60 > 0 ? ((workedSec % 60) + "s ") : "")) : ("Worked for " + workedSec + "s ");
                        return baseWorked + (fromVoiceReply ? "· 🔊 Voice → Text " : "") + (activityExpanded ? "▾" : "›");
                    }
                    readonly property real activityOffset: activityLogBox.visible ? (activityLogBox.height + 3) : 0
                    readonly property bool fromUser: modelData?.role === "user"
                    readonly property string firstCodeLang: {
                        if (fromUser)
                            return "";
                        const m = /```([a-zA-Z0-9_-]+)?\n([\s\S]*?)```/.exec(String(modelData?.content ?? ""));
                        return m ? String(m[1] ?? "txt").trim().toLowerCase() : "txt";
                    }
                    readonly property string firstCodeBlock: {
                        if (fromUser)
                            return "";
                        const m = /```(?:[a-zA-Z0-9_-]+)?\n([\s\S]*?)```/.exec(String(modelData?.content ?? ""));
                        return m ? String(m[1] ?? "").trim() : "";
                    }
                    readonly property var uiSurface: (!fromUser && root.editing && AquaMind.a2uiEnabled && !voiceTranscriptPending && modelData?.uiSurface && typeof modelData.uiSurface === "object") ? modelData.uiSurface : null
                    readonly property bool hasUiSurface: uiSurface !== null && uiSurface.version === "1.0" && uiSurface.createSurface !== undefined
                    readonly property bool dedupeUndoChip: hasUiSurface && A2ui.surfaceMetaFlag(uiSurface, "dedupeUndoChip")
                    readonly property bool dedupeCodeChips: hasUiSurface && A2ui.surfaceMetaFlag(uiSurface, "dedupeCodeChips")
                    readonly property bool dedupeImagesRow: hasUiSurface && A2ui.surfaceMetaFlag(uiSurface, "dedupeImagesRow")
                    readonly property bool hasCodeBlock: !fromUser && !dedupeCodeChips && firstCodeBlock.length > 0
                    readonly property string receiptId: !fromUser ? String(modelData?.receiptId ?? "") : ""
                    readonly property int addedLines: !fromUser ? Math.max(0, Number(modelData?.addedLines ?? 0)) : 0
                    readonly property int removedLines: !fromUser ? Math.max(0, Number(modelData?.removedLines ?? 0)) : 0
                    readonly property bool rolledBack: modelData?.rolledBack === true
                    readonly property bool hasFileDiff: !fromUser && !dedupeUndoChip && (receiptId.length > 0 || addedLines > 0 || removedLines > 0)
                    readonly property bool hasFailedNotice: fromUser && modelData?.failed === true
                    readonly property string failedNoticeText: hasFailedNotice ? String(modelData?.errorText || AquaMind.errorMessage || "Request timed out or failed.") : ""
                    readonly property bool errorMirroredInToast: hasFailedNotice && failedNoticeText.trim().length > 0 && String(AquaMind.statusBannerMessage ?? "").trim() === failedNoticeText.trim()
                    readonly property real metaChipsOffset: (hasCodeBlock || hasFileDiff || hasFailedNotice) ? 23 : 0
                    width: transcript.width
                    height: activityOffset + bubble.height + metaChipsOffset + 2
                    // transcript.width already reserves dotNavigatorRail; avoid subtracting navReserve a second time (+16px reclaimed).
                    readonly property real navReserve: 0
                    readonly property real copyReserve: 26
                    readonly property real availableWidth: Math.max(140, width - navReserve)
                    readonly property real maxBubbleWidth: Math.max(120, Math.min(availableWidth - copyReserve, Math.floor(availableWidth * (fromUser ? 0.85 : 0.92))))
                    readonly property real hPad: 11
                    readonly property real vPad: 7
                    readonly property real maxTextWidth: Math.max(60, maxBubbleWidth - hPad * 2)
                    HoverHandler {
                        id: rowHover
                        blocking: false
                    }
                    Column {
                        id: activityLogBox
                        objectName: "aquaChatBubbleActivity-" + bubbleRow.index
                        visible: bubbleRow.hasActivitySteps
                        x: 2
                        y: 0
                        width: bubbleRow.maxBubbleWidth
                        spacing: 2
                        Item {
                            width: Math.min(parent.width, activityToggleLabel.implicitWidth + 6)
                            height: 16
                            StyledText {
                                id: activityToggleLabel
                                objectName: "aquaChatBubbleWorkedLabel-" + bubbleRow.index
                                anchors.verticalCenter: parent.verticalCenter
                                text: bubbleRow.workedLabel
                                font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                color: activityToggleArea.containsMouse ? AbyssStyle.textColor : Appearance.colors.colSubtext
                            }
                            MouseArea {
                                id: activityToggleArea
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: bubbleRow.activityExpanded = !bubbleRow.activityExpanded
                            }
                        }
                        Column {
                            id: activityStepsCol
                            visible: bubbleRow.activityExpanded
                            x: 10
                            width: Math.max(40, activityLogBox.width - 12)
                            spacing: 2
                            Repeater {
                                model: bubbleRow.bubbleActivitySteps
                                delegate: StyledText {
                                    required property var modelData
                                    width: activityStepsCol.width
                                    text: String(modelData ?? "")
                                    elide: Text.ElideRight
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                    color: Appearance.colors.colSubtext
                                }
                            }
                        }
                    }
                    Rectangle {
                        id: bubble
                        objectName: "aquaChatBubble-" + bubbleRow.index
                        y: bubbleRow.activityOffset
                        readonly property bool isVoiceSpeakingFirst: bubbleRow.voiceTranscriptPending
                        readonly property bool isVoiceTranscribedAfter: bubbleRow.voiceTranscribed
                        readonly property var bubbleImages: {
                            const raw = bubbleRow.modelData?.images;
                            const out = [];
                            if (raw && typeof raw.length === "number") {
                                for (let i = 0; i < raw.length; ++i) {
                                    if (raw[i])
                                        out.push(String(raw[i]));
                                }
                            }
                            if (out.length === 0 && !bubbleRow.fromUser) {
                                return AquaMind.extractReplyImages(String(bubbleRow.modelData?.content ?? ""));
                            }
                            return out;
                        }
                        readonly property bool hasBubbleImages: !bubbleRow.dedupeImagesRow && bubbleImages.length > 0
                        readonly property real thumbW: bubbleRow.fromUser ? 46 : Math.min(216, Math.max(120, bubbleRow.maxTextWidth))
                        readonly property real thumbH: bubbleRow.fromUser ? 46 : 122
                        readonly property real imagesRowHeight: hasBubbleImages ? (thumbH + 6) : 0
                        readonly property real imagesRowWidth: hasBubbleImages ? Math.min(bubbleRow.maxTextWidth, bubbleImages.length * (thumbW + 6) - 6) : 0
                        readonly property real measuredTextWidth: messageText.contentWidth > 0 ? Math.ceil(messageText.contentWidth) + 2 : Math.min(Math.ceil(messageText.implicitWidth) + 2, bubbleRow.maxTextWidth)
                        readonly property real measuredTextHeight: messageText.contentHeight > 0 ? Math.ceil(messageText.contentHeight) : Math.ceil(messageText.implicitHeight)
                        readonly property real a2uiHeight: (a2uiSurfaceLoader.active && a2uiSurfaceLoader.item && a2uiSurfaceLoader.item.implicitHeight > 0) ? (Math.ceil(a2uiSurfaceLoader.item.implicitHeight) + 8) : 0
                        readonly property real unclampedWidth: bubbleRow.hasUiSurface ? bubbleRow.maxBubbleWidth : Math.max(32, Math.min(bubbleRow.maxBubbleWidth, Math.max(measuredTextWidth, imagesRowWidth) + bubbleRow.hPad * 2))
                        readonly property real actionClusterOuterReserve: bubbleRow.fromUser ? 86 : 138
                        readonly property bool fitsActionClusterOutside: (unclampedWidth + actionClusterOuterReserve) <= bubbleRow.availableWidth
                        readonly property real minInnerClusterWidth: bubbleRow.fromUser ? 92 : 142
                        readonly property real actionFooterHeight: fitsActionClusterOutside ? 0 : 22
                        width: fitsActionClusterOutside ? unclampedWidth : Math.min(bubbleRow.maxBubbleWidth, Math.max(unclampedWidth, minInnerClusterWidth))
                        height: Math.max(28, measuredTextHeight + imagesRowHeight + a2uiHeight + bubbleRow.vPad * 2 + actionFooterHeight)
                        x: bubbleRow.fromUser ? Math.max(0, bubbleRow.availableWidth - width) : 0
                        radius: Math.max(10, Math.min(14, root.edgeRadius - 6))
                        color: bubbleRow.fromUser ? Qt.alpha(AbyssStyle.accent, .14) : root.colBoxLayer
                        border.width: 1
                        border.color: String(messageText.selectedText ?? "").length > 0 ? Qt.alpha(AbyssStyle.accent, .48) : (bubbleRow.fromUser ? Qt.alpha(AbyssStyle.accent, .22) : Qt.alpha(AbyssStyle.textColor, .08))
                        opacity: bubbleRow.modelData?.failed === true ? .58 : 1
                        HoverHandler {
                            id: bubbleHover
                            blocking: false
                            cursorShape: messageText.hoveredLink ? Qt.PointingHandCursor : ((a2uiSurfaceLoader.active && a2uiSurfaceHover.hovered) ? Qt.ArrowCursor : Qt.IBeamCursor)
                        }
                        PointHandler {
                            id: bubblePressHandler
                            acceptedButtons: Qt.LeftButton
                            property bool _countedPress: false
                            onActiveChanged: {
                                if (active) {
                                    if (a2uiSurfaceLoader.active && a2uiSurfaceHover.hovered)
                                        return;
                                    _countedPress = true;
                                    root.activePressBubbleCount = Math.max(0, root.activePressBubbleCount + 1);
                                } else if (_countedPress) {
                                    _countedPress = false;
                                    root.activePressBubbleCount = Math.max(0, root.activePressBubbleCount - 1);
                                }
                            }
                            Component.onDestruction: {
                                if (_countedPress) {
                                    _countedPress = false;
                                    root.activePressBubbleCount = Math.max(0, root.activePressBubbleCount - 1);
                                }
                            }
                        }
                        Row {
                            id: bubbleImagesRow
                            objectName: "aquaBubbleImages-" + bubbleRow.index
                            visible: bubble.hasBubbleImages
                            x: bubbleRow.hPad
                            y: bubbleRow.vPad
                            height: bubble.thumbH
                            spacing: 6
                            Repeater {
                                model: bubble.bubbleImages
                                delegate: Rectangle {
                                    id: bubbleThumbCard
                                    required property var modelData
                                    required property int index
                                    objectName: "aquaBubbleImageThumb-" + bubbleRow.index + "-" + index
                                    readonly property string imageUrl: String(modelData ?? "").startsWith("/") ? ("file://" + String(modelData)) : String(modelData ?? "")
                                    width: bubble.thumbW
                                    height: bubble.thumbH
                                    radius: bubbleRow.fromUser ? 8 : 10
                                    clip: true
                                    color: root.colBoxElevated
                                    border.width: 1
                                    border.color: Qt.alpha(AbyssStyle.accent, 0.28)
                                    Image {
                                        anchors.fill: parent
                                        anchors.margins: 1
                                        fillMode: Image.PreserveAspectCrop
                                        asynchronous: true
                                        sourceSize: Qt.size(Math.max(1, Math.round(bubble.thumbW * 2)), Math.max(1, Math.round(bubble.thumbH * 2)))
                                        source: bubbleThumbCard.imageUrl
                                    }
                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: {
                                            if (bubbleThumbCard.imageUrl && AquaMind.liveModelAutoDetectAllowed)
                                                Qt.openUrlExternally(bubbleThumbCard.imageUrl);
                                        }
                                    }
                                }
                            }
                        }
                        Rectangle {
                            id: voiceSpeakingBanner
                            objectName: "aquaVoiceSpeakingBanner-" + bubbleRow.index
                            visible: bubble.isVoiceSpeakingFirst
                            x: Math.max(4, bubbleRow.hPad - 4)
                            y: Math.max(2, bubbleRow.vPad + bubble.imagesRowHeight - 2)
                            width: Math.min(bubble.width - 8, Math.max(16, messageText.width + 8))
                            height: Math.max(18, messageText.height + 4)
                            radius: 8
                            color: Qt.alpha(AbyssStyle.accent, 0.14)
                            border.width: 1
                            border.color: Qt.alpha(AbyssStyle.accent, 0.36)
                        }
                        TextEdit {
                            id: messageText
                            objectName: "aquaChatBubbleText-" + bubbleRow.index
                            property int _registeredBubbleIndex: -1
                            readonly property int registryIndex: bubbleRow.index
                            property string cachedSelectedText: ""
                            function _syncBubbleRegistration(): void {
                                const nextIdx = Number(registryIndex);
                                if (_registeredBubbleIndex >= 0 && _registeredBubbleIndex !== nextIdx)
                                    root.unregisterBubbleText(_registeredBubbleIndex, messageText);
                                if (nextIdx >= 0) {
                                    root.registerBubbleText(nextIdx, messageText);
                                    _registeredBubbleIndex = nextIdx;
                                } else {
                                    _registeredBubbleIndex = -1;
                                }
                            }
                            Component.onCompleted: _syncBubbleRegistration()
                            onRegistryIndexChanged: _syncBubbleRegistration()
                            readonly property string rawContent: String(bubbleRow.modelData?.content ?? "")
                            readonly property string displaySource: bubbleRow.fromUser ? rawContent : root.compactBubbleSource(rawContent)
                            readonly property bool useRichMarkdown: root.containsMarkdownSyntax(displaySource)
                            x: bubbleRow.hPad
                            y: bubbleRow.vPad + bubble.imagesRowHeight
                            width: Math.min(Math.max(1, Math.ceil(implicitWidth) + 2), bubbleRow.maxTextWidth)
                            text: useRichMarkdown ? root.formatBubbleMarkdown(displaySource, String(bubbleRow.modelData?.id ?? bubbleRow.modelData?.clientId ?? bubbleRow.index)) : displaySource
                            textFormat: useRichMarkdown ? TextEdit.RichText : TextEdit.PlainText
                            wrapMode: TextEdit.Wrap
                            readOnly: true
                            selectByMouse: true
                            selectByKeyboard: true
                            persistentSelection: true
                            leftPadding: 0
                            rightPadding: 0
                            topPadding: 0
                            bottomPadding: 0
                            renderType: TextEdit.QtRendering
                            color: Appearance?.colors.colOnLayer0 ?? AbyssStyle.textColor
                            selectionColor: Qt.alpha(AbyssStyle.accent, 0.38)
                            selectedTextColor: AbyssStyle.textColor
                            font.hintingPreference: Font.PreferDefaultHinting
                            font.family: Appearance.font.family.main ?? "Roboto Flex"
                            font.pixelSize: Appearance.font.pixelSize.small
                            font.variableAxes: Appearance.font.variableAxes.main
                            onLinkActivated: link => root.handleBubbleLink(link, bubbleRow.index)
                            onSelectedTextChanged: {
                                const curSel = String(selectedText ?? "");
                                if (curSel.length > 0) {
                                    cachedSelectedText = curSel;
                                    root.activeSelectionBubbleIndex = bubbleRow.index;
                                    root.clearOtherSelections(bubbleRow.index);
                                } else {
                                    if (bubblePressHandler.active && !bubbleCopyBtn.buttonHovered && !bubbleCopyBtn.down)
                                        cachedSelectedText = "";
                                    if (root.activeSelectionBubbleIndex === bubbleRow.index && cachedSelectedText.length === 0)
                                        root.activeSelectionBubbleIndex = -1;
                                }
                            }
                            onActiveFocusChanged: {
                                root.focusedSelectableCount = Math.max(0, root.focusedSelectableCount + (activeFocus ? 1 : -1));
                            }
                            Component.onDestruction: {
                                root.unregisterBubbleText(_registeredBubbleIndex, messageText);
                                if (activeFocus)
                                    root.focusedSelectableCount = Math.max(0, root.focusedSelectableCount - 1);
                                if (root.activeSelectionBubbleIndex === bubbleRow.index)
                                    root.activeSelectionBubbleIndex = -1;
                            }
                            Keys.onPressed: event => {
                                if ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_C) {
                                    root.copyBubbleText(bubbleRow.index, messageText);
                                    event.accepted = true;
                                } else if ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_A) {
                                    messageText.selectAll();
                                    event.accepted = true;
                                }
                            }
                        }
                        Item {
                            id: a2uiSurfaceContainer
                            visible: a2uiSurfaceLoader.active
                            x: bubbleRow.hPad
                            y: bubbleRow.vPad + bubble.imagesRowHeight + bubble.measuredTextHeight + 8
                            width: Math.max(60, bubble.width - bubbleRow.hPad * 2)
                            height: a2uiSurfaceLoader.item ? a2uiSurfaceLoader.item.implicitHeight : 0
                            HoverHandler {
                                id: a2uiSurfaceHover
                                blocking: false
                                cursorShape: Qt.ArrowCursor
                            }
                            Loader {
                                id: a2uiSurfaceLoader
                                active: bubbleRow.hasUiSurface
                                width: parent.width
                                sourceComponent: A2uiSurfaceView {
                                    id: a2uiViewInst
                                    width: a2uiSurfaceContainer.width
                                    surface: bubbleRow.uiSurface
                                    compactMode: a2uiSurfaceContainer.width < 320
                                    actionBusy: AquaMind.a2uiActionBusy
                                    colBoxSubtle: root.colBoxSubtle
                                    colBoxLayer: root.colBoxLayer
                                    colBoxElevated: root.colBoxElevated
                                    colBoxHover: root.colBoxHover
                                    Connections {
                                        target: AquaMind
                                        function onA2uiSurfacePatched(sid, patches, lockInfo): void {
                                            if (sid && sid === a2uiViewInst.surfaceId)
                                                a2uiViewInst.applyDataPatches(patches);
                                        }
                                    }
                                    onServerEvent: (sid, ev, ctx) => AquaMind.sendA2uiAction(sid, ev, ctx, Number(bubbleRow.modelData?.id ?? 0))
                                    onFunctionCallRequested: (fn, args) => AquaMind.handleA2uiFunctionCall(fn, args, String(bubbleRow.uiSurface?.createSurface?.surfaceId ?? ""))
                                    onTextInputFocusChanged: focused => {
                                        root.focusedA2uiInputCount = Math.max(0, root.focusedA2uiInputCount + (focused ? 1 : -1));
                                    }
                                }
                            }
                        }
                    }
                    RippleButton {
                        id: bubbleCopyBtn
                        objectName: "aquaChatBubbleCopy-" + bubbleRow.index
                        focusPolicy: Qt.NoFocus
                        readonly property bool hasSelection: String(messageText.selectedText ?? "").length > 0 || String(messageText.cachedSelectedText ?? "").length > 0
                        readonly property bool justCopied: root.lastCopiedBubbleIndex === bubbleRow.index
                        readonly property bool fitsOutside: bubble.fitsActionClusterOutside
                        visible: bubbleHover.hovered || rowHover.hovered || buttonHovered || bubbleHoverActionsRow.visible || hasSelection || justCopied
                        width: (hasSelection || justCopied) ? 54 : 22
                        height: 20
                        implicitWidth: width
                        implicitHeight: 20
                        x: bubbleRow.fromUser ? (fitsOutside ? (bubble.x - width - 4) : (bubble.x + 6)) : (fitsOutside ? (bubble.x + bubble.width + 4) : Math.max(bubble.x + 6, bubbleHoverActionsRow.x - width - 4))
                        y: fitsOutside ? Math.max(2, bubble.y + bubble.height - height - 2) : Math.max(2, bubble.y + bubble.height - height - 5)
                        z: 15
                        buttonRadius: 10
                        colBackground: justCopied ? Qt.alpha(AbyssStyle.accent, 0.24) : Qt.rgba(Appearance.colors.colLayer1.r, Appearance.colors.colLayer1.g, Appearance.colors.colLayer1.b, 0.92)
                        colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.22)
                        onClicked: root.copyBubbleText(bubbleRow.index, messageText)
                        StyledToolTip {
                            extraVisibleCondition: bubbleCopyBtn.buttonHovered
                            text: bubbleCopyBtn.justCopied ? "Copied!" : (bubbleCopyBtn.hasSelection ? "Copy selected text" : "Copy message")
                        }
                        contentItem: Item {
                            Row {
                                anchors.centerIn: parent
                                spacing: 3
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: bubbleCopyBtn.justCopied ? "check" : "content_copy"
                                    iconSize: 12
                                    color: (bubbleCopyBtn.justCopied || bubbleCopyBtn.hasSelection) ? AbyssStyle.accent : AbyssStyle.textColor
                                }
                                StyledText {
                                    visible: bubbleCopyBtn.hasSelection || bubbleCopyBtn.justCopied
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: bubbleCopyBtn.justCopied ? "Copied" : "Copy"
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                    font.weight: Font.DemiBold
                                    color: AbyssStyle.accent
                                }
                            }
                        }
                    }

                    // Per-Message Hover Action Bar (Edit on user turns; Regenerate, TTS & Pocket on assistant turns)
                    Row {
                        id: bubbleHoverActionsRow
                        objectName: "aquaChatBubbleActions-" + bubbleRow.index
                        readonly property string bubbleMsgKey: String(bubbleRow.modelData?.id ?? bubbleRow.modelData?.clientId ?? bubbleRow.index)
                        readonly property bool isThisBubbleSpeaking: AquaMind.ttsSpeaking && (root.speakingMessageKey === bubbleMsgKey || root.speakingMessageKey.length === 0 && bubbleRow.index === (AquaMind.history.length - 1))
                        readonly property bool nexusSaveAvailable: !bubbleRow.fromUser && (typeof AlisIntergration !== "undefined" && Boolean(AlisIntergration?.nexusEnabled))
                        readonly property int clusterWidth: bubbleRow.fromUser ? 22 : (nexusSaveAvailable ? 97 : 72)
                        visible: bubbleHover.hovered || rowHover.hovered || bubbleCopyBtn.buttonHovered || bubbleEditBtn.buttonHovered || bubbleRegenBtn.buttonHovered || bubbleTtsBtn.buttonHovered || bubblePocketBtn.buttonHovered || bubbleNexusBtn.buttonHovered
                        spacing: 3
                        height: 20
                        x: bubbleRow.fromUser ? (bubbleCopyBtn.fitsOutside ? Math.max(2, bubbleCopyBtn.x - clusterWidth - 4) : (bubbleCopyBtn.x + bubbleCopyBtn.width + 4)) : (bubbleCopyBtn.fitsOutside ? Math.min(bubbleRow.availableWidth - clusterWidth - 2, bubbleCopyBtn.x + bubbleCopyBtn.width + 4) : (bubble.x + bubble.width - clusterWidth - 6))
                        y: bubbleCopyBtn.y
                        z: 15

                        RippleButton {
                            id: bubbleEditBtn
                            objectName: "aquaChatBubbleEdit-" + bubbleRow.index
                            visible: bubbleRow.fromUser
                            focusPolicy: Qt.NoFocus
                            width: 22
                            height: 20
                            implicitWidth: 22
                            implicitHeight: 20
                            buttonRadius: 10
                            colBackground: Qt.rgba(Appearance.colors.colLayer1.r, Appearance.colors.colLayer1.g, Appearance.colors.colLayer1.b, 0.92)
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.22)
                            onClicked: {
                                message.text = messageText.rawContent;
                                Qt.callLater(() => {
                                    if (root.editing) {
                                        message.forceActiveFocus();
                                        message.cursorPosition = message.text.length;
                                    }
                                });
                            }
                            StyledToolTip {
                                extraVisibleCondition: bubbleEditBtn.buttonHovered
                                text: "Edit prompt in composer"
                            }
                            contentItem: Item {
                                MaterialSymbol {
                                    anchors.centerIn: parent
                                    text: "edit"
                                    iconSize: 12
                                    textRenderType: Text.CurveRendering
                                    color: AbyssStyle.textColor
                                }
                            }
                        }

                        RippleButton {
                            id: bubbleRegenBtn
                            objectName: "aquaChatBubbleRegen-" + bubbleRow.index
                            visible: !bubbleRow.fromUser
                            focusPolicy: Qt.NoFocus
                            width: 22
                            height: 20
                            implicitWidth: 22
                            implicitHeight: 20
                            enabled: !AquaMind.busy && !AquaMind.regenerating
                            buttonRadius: 10
                            colBackground: Qt.rgba(Appearance.colors.colLayer1.r, Appearance.colors.colLayer1.g, Appearance.colors.colLayer1.b, 0.92)
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.22)
                            onClicked: AquaMind.regenerateReply(bubbleRow.index)
                            StyledToolTip {
                                extraVisibleCondition: bubbleRegenBtn.buttonHovered
                                text: "Regenerate reply"
                            }
                            contentItem: Item {
                                MaterialSymbol {
                                    anchors.centerIn: parent
                                    text: "refresh"
                                    iconSize: 12
                                    textRenderType: Text.CurveRendering
                                    color: AbyssStyle.textColor
                                }
                            }
                        }

                        RippleButton {
                            id: bubbleTtsBtn
                            objectName: "aquaChatBubbleTts-" + bubbleRow.index
                            visible: !bubbleRow.fromUser
                            focusPolicy: Qt.NoFocus
                            width: 22
                            height: 20
                            implicitWidth: 22
                            implicitHeight: 20
                            buttonRadius: 10
                            colBackground: Qt.rgba(Appearance.colors.colLayer1.r, Appearance.colors.colLayer1.g, Appearance.colors.colLayer1.b, 0.92)
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.22)
                            onClicked: {
                                if (bubbleHoverActionsRow.isThisBubbleSpeaking) {
                                    root.speakingMessageKey = "";
                                    AquaMind.stopVoiceTts();
                                } else {
                                    root.speakingMessageKey = bubbleHoverActionsRow.bubbleMsgKey;
                                    const spoken = String(bubbleRow.modelData?.spokenText ?? "").trim() || root.stripMarkdownToPlain(messageText.rawContent);
                                    AquaMind.speakText(spoken, true);
                                }
                            }
                            StyledToolTip {
                                extraVisibleCondition: bubbleTtsBtn.buttonHovered
                                text: bubbleHoverActionsRow.isThisBubbleSpeaking ? "Stop reading aloud" : "Read aloud (TTS)"
                            }
                            contentItem: Item {
                                MaterialSymbol {
                                    anchors.centerIn: parent
                                    text: bubbleHoverActionsRow.isThisBubbleSpeaking ? "stop_circle" : "volume_up"
                                    iconSize: 12
                                    textRenderType: Text.CurveRendering
                                    color: bubbleHoverActionsRow.isThisBubbleSpeaking ? Appearance.colors.colError : AbyssStyle.textColor
                                }
                            }
                        }

                        RippleButton {
                            id: bubblePocketBtn
                            objectName: "aquaChatBubblePocket-" + bubbleRow.index
                            visible: !bubbleRow.fromUser
                            focusPolicy: Qt.NoFocus
                            width: 22
                            height: 20
                            implicitWidth: 22
                            implicitHeight: 20
                            buttonRadius: 10
                            colBackground: Qt.rgba(Appearance.colors.colLayer1.r, Appearance.colors.colLayer1.g, Appearance.colors.colLayer1.b, 0.92)
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.22)
                            onClicked: {
                                const targetOrBody = String(bubbleRow.modelData?.targetPath || messageText.rawContent || "").trim();
                                if (targetOrBody.length > 0) {
                                    AquaMind.savePocketItem(targetOrBody, "turn_" + String(bubbleRow.index + 1));
                                }
                            }
                            StyledToolTip {
                                extraVisibleCondition: bubblePocketBtn.buttonHovered
                                text: "Save to Pocket"
                            }
                            contentItem: Item {
                                MaterialSymbol {
                                    anchors.centerIn: parent
                                    text: "bookmark_add"
                                    iconSize: 12
                                    textRenderType: Text.CurveRendering
                                    color: AbyssStyle.textColor
                                }
                            }
                        }

                        RippleButton {
                            id: bubbleNexusBtn
                            objectName: "aquaChatBubbleSaveNexus-" + bubbleRow.index
                            visible: bubbleHoverActionsRow.nexusSaveAvailable
                            focusPolicy: Qt.NoFocus
                            width: 22
                            height: 20
                            implicitWidth: 22
                            implicitHeight: 20
                            buttonRadius: 10
                            colBackground: Qt.rgba(Appearance.colors.colLayer1.r, Appearance.colors.colLayer1.g, Appearance.colors.colLayer1.b, 0.92)
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.22)
                            onClicked: {
                                const body = String(messageText.rawContent || "").trim();
                                if (body.length > 0) {
                                    AquaMind.saveReplyToNexus(body, "");
                                }
                            }
                            StyledToolTip {
                                extraVisibleCondition: bubbleNexusBtn.buttonHovered
                                text: "Save to Nexus"
                            }
                            contentItem: Item {
                                MaterialSymbol {
                                    anchors.centerIn: parent
                                    text: "note_add"
                                    iconSize: 12
                                    textRenderType: Text.CurveRendering
                                    color: AbyssStyle.textColor
                                }
                            }
                        }
                    }

                    // Code Block Action Chips & File Diff / Undo Pill
                    Row {
                        id: bubbleMetaChipsRow
                        objectName: "aquaBubbleMetaChips-" + bubbleRow.index
                        visible: bubbleRow.hasCodeBlock || bubbleRow.hasFileDiff
                        x: bubble.x + 2
                        y: bubble.y + bubble.height + 3
                        height: 20
                        spacing: 5

                        RippleButton {
                            id: copyCodeChip
                            objectName: "aquaBubbleCopyCode-" + bubbleRow.index
                            visible: bubbleRow.hasCodeBlock
                            width: copyCodeRow.implicitWidth + 12
                            height: 20
                            implicitWidth: width
                            implicitHeight: 20
                            buttonRadius: 10
                            colBackground: root.colBoxElevated
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.20)
                            onClicked: root.copyTextToClipboard(bubbleRow.firstCodeBlock, bubbleRow.index)
                            contentItem: Item {
                                Row {
                                    id: copyCodeRow
                                    anchors.centerIn: parent
                                    spacing: 3
                                    MaterialSymbol {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: "content_copy"
                                        iconSize: 11
                                        color: AbyssStyle.accent
                                    }
                                    StyledText {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: "Copy Code"
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                        color: AbyssStyle.textColor
                                    }
                                }
                            }
                        }

                        RippleButton {
                            id: openCodeEditorChip
                            objectName: "aquaBubbleOpenCodeEditor-" + bubbleRow.index
                            visible: bubbleRow.hasCodeBlock
                            width: openCodeEditorRow.implicitWidth + 12
                            height: 20
                            implicitWidth: width
                            implicitHeight: 20
                            buttonRadius: 10
                            colBackground: root.colBoxElevated
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.20)
                            onClicked: AquaMind.openEditorPopup({
                                title: "Code Snippet",
                                content: bubbleRow.firstCodeBlock,
                                ext: bubbleRow.firstCodeLang || "txt",
                                filePath: String(bubbleRow.modelData?.targetPath ?? "").trim()
                            })
                            contentItem: Item {
                                Row {
                                    id: openCodeEditorRow
                                    anchors.centerIn: parent
                                    spacing: 3
                                    MaterialSymbol {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: "open_in_new"
                                        iconSize: 11
                                        color: AbyssStyle.accent
                                    }
                                    StyledText {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: "Open in Editor"
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                        color: AbyssStyle.textColor
                                    }
                                }
                            }
                        }

                        RippleButton {
                            id: diffUndoPill
                            objectName: "aquaBubbleDiffUndoPill-" + bubbleRow.index
                            visible: bubbleRow.hasFileDiff
                            enabled: !bubbleRow.rolledBack && bubbleRow.receiptId.length > 0 && !AquaMind.busy && !AquaMind.fileRollbackBusy
                            width: diffUndoRow.implicitWidth + 12
                            height: 20
                            implicitWidth: width
                            implicitHeight: 20
                            buttonRadius: 10
                            colBackground: bubbleRow.rolledBack ? root.colBoxLayer : Qt.alpha(AbyssStyle.accent, 0.14)
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.26)
                            onClicked: {
                                if (bubbleRow.receiptId.length > 0 && !bubbleRow.rolledBack) {
                                    AquaMind.rollbackFileReceipt(bubbleRow.receiptId);
                                }
                            }
                            contentItem: Item {
                                Row {
                                    id: diffUndoRow
                                    anchors.centerIn: parent
                                    spacing: 4
                                    MaterialSymbol {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: bubbleRow.rolledBack ? "check" : "undo"
                                        iconSize: 11
                                        color: bubbleRow.rolledBack ? Appearance.colors.colSubtext : AbyssStyle.accent
                                    }
                                    StyledText {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: bubbleRow.rolledBack ? "Rolled back" : ("+" + String(bubbleRow.addedLines) + " / -" + String(bubbleRow.removedLines) + " · Undo")
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                        font.weight: Font.DemiBold
                                        color: bubbleRow.rolledBack ? Appearance.colors.colSubtext : AbyssStyle.accent
                                    }
                                }
                            }
                        }
                    }

                    RippleButton {
                        id: failedRetryPill
                        objectName: "aquaBubbleFailedRetry-" + bubbleRow.index
                        visible: bubbleRow.hasFailedNotice
                        enabled: !AquaMind.busy && !AquaMind.isWorking
                        width: Math.min(bubbleRow.maxBubbleWidth, failedRetryRow.implicitWidth + 14)
                        height: 20
                        implicitWidth: width
                        implicitHeight: 20
                        x: Math.max(0, bubble.x + bubble.width - width)
                        y: bubble.y + bubble.height + 3
                        buttonRadius: 10
                        colBackground: Qt.alpha(Appearance.colors.colError, 0.14)
                        colBackgroundHover: Qt.alpha(Appearance.colors.colError, 0.26)
                        onClicked: {
                            const retryText = String(bubbleRow.modelData?.content ?? "").trim();
                            if (retryText.length > 0) {
                                AquaMind.sendMessage(retryText);
                            }
                        }
                        contentItem: Item {
                            Row {
                                id: failedRetryRow
                                anchors.centerIn: parent
                                spacing: 4
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "refresh"
                                    iconSize: 11
                                    color: Appearance.colors.colError
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: Math.min(implicitWidth, bubbleRow.maxBubbleWidth - 32)
                                    elide: Text.ElideRight
                                    text: bubbleRow.errorMirroredInToast ? "Retry" : (bubbleRow.failedNoticeText + " · Retry")
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                    font.weight: Font.DemiBold
                                    color: Appearance.colors.colError
                                }
                            }
                        }
                    }
                }
                Connections {
                    target: AquaMind
                    function onHistoryPrepended(count): void {
                        transcript.positionViewAtIndex(count, ListView.Beginning);
                        transcript.readyForOlder = true;
                    }
                }
            }

            // Floating Scroll-to-Bottom Button
            RippleButton {
                id: scrollToBottomBtn
                objectName: "aquaScrollToBottomButton"
                visible: !transcript.atYEnd && transcript.contentHeight > transcript.height + 24
                width: 26
                height: 26
                implicitWidth: 26
                implicitHeight: 26
                x: Math.max(4, transcript.width - width - 8)
                y: Math.max(4, transcriptArea.height - height - 6)
                z: 45
                buttonRadius: 13
                colBackground: Qt.rgba(Appearance.colors.colLayer1.r, Appearance.colors.colLayer1.g, Appearance.colors.colLayer1.b, 0.94)
                colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.24)
                onClicked: root.scrollToLatestMessage()
                StyledToolTip {
                    extraVisibleCondition: scrollToBottomBtn.buttonHovered
                    text: "Scroll to bottom"
                }
                contentItem: MaterialSymbol {
                    anchors.centerIn: parent
                    text: "south"
                    iconSize: 15
                    color: AbyssStyle.accent
                }
            }

            // Antigravity-Style Chat Turn Dot Navigator Rail
            Item {
                id: dotNavigatorRail
                objectName: "aquaChatDotNavigator"
                visible: root.editing && !root.editorMode && root.chatTurns.length > 0
                readonly property int totalTurns: root.chatTurns.length
                readonly property real dotItemHeight: totalTurns > 28 ? 6 : (totalTurns > 16 ? 8 : 12)
                readonly property real dotSpacing: totalTurns > 28 ? 2 : (totalTurns > 16 ? 3 : 4)
                width: 14
                height: Math.min(parent.height, Math.max(24, dotNavigatorColumn.implicitHeight + 8))
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                clip: true
                z: 40

                Flickable {
                    id: dotNavigatorFlickable
                    anchors.fill: parent
                    contentWidth: width
                    contentHeight: dotNavigatorColumn.implicitHeight + 8
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    interactive: contentHeight > height

                    Column {
                        id: dotNavigatorColumn
                        x: 0
                        y: dotNavigatorFlickable.contentHeight <= dotNavigatorFlickable.height ? Math.round((dotNavigatorFlickable.height - implicitHeight) / 2) : 4
                        width: parent.width
                        spacing: dotNavigatorRail.dotSpacing
                        Repeater {
                            model: root.chatTurns
                            Item {
                                id: dotItem
                                required property var modelData
                                required property int index
                                objectName: "aquaChatDot-" + index
                                width: 14
                                height: dotNavigatorRail.dotItemHeight
                                readonly property bool dotHovered: dotMouse.containsMouse || root.forcedHoveredTurnIndex === index
                                readonly property bool dotActive: root.activeTurnIndex === index || (root.activeTurnIndex < 0 && index === root.chatTurns.length - 1)
                                readonly property bool compactTick: dotNavigatorRail.totalTurns > 16 && !dotHovered && !dotActive && index < (root.chatTurns.length - 6)
                                Rectangle {
                                    anchors.centerIn: parent
                                    width: dotItem.dotHovered ? 8 : (dotItem.dotActive ? 7 : (dotItem.compactTick ? 6 : 5))
                                    height: dotItem.compactTick ? 2 : width
                                    radius: height / 2
                                    color: dotItem.dotHovered ? AbyssStyle.textColor : (dotItem.dotActive ? AbyssStyle.accent : Qt.alpha(AbyssStyle.textColor, dotItem.compactTick ? 0.24 : 0.34))
                                    border.width: dotItem.dotHovered ? 1 : 0
                                    border.color: Qt.alpha(AbyssStyle.accent, 0.65)
                                }
                                MouseArea {
                                    id: dotMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onEntered: root.hoveredTurnIndex = dotItem.index
                                    onExited: {
                                        if (root.hoveredTurnIndex === dotItem.index)
                                            root.hoveredTurnIndex = -1;
                                    }
                                    onClicked: root.jumpToChatTurn(dotItem.index)
                                }
                            }
                        }
                    }
                }
            }

            // Antigravity-Style Floating Turn Preview Card on Dot Hover
            Rectangle {
                id: dotPreviewCard
                objectName: "aquaChatDotPreviewCard"
                visible: root.effectiveHoveredTurn !== null && dotNavigatorRail.visible
                width: Math.min(244, Math.max(168, transcriptArea.width - 24))
                height: dotPreviewCol.implicitHeight + 18
                x: Math.max(4, dotNavigatorRail.x - width - 6)
                y: {
                    const idx = Math.max(0, root.effectiveHoveredTurnIndex);
                    const total = Math.max(1, root.chatTurns.length);
                    const ratio = total > 1 ? (idx / (total - 1)) : 0.5;
                    const targetY = dotNavigatorRail.y + ratio * Math.max(0, dotNavigatorRail.height - height);
                    return Math.max(2, Math.min(Math.max(2, transcriptArea.height - height - 2), targetY));
                }
                z: 95
                radius: 10
                color: Qt.rgba(Math.max(0.06, AbyssStyle.surfaceDeep.r * 0.92), Math.max(0.06, AbyssStyle.surfaceDeep.g * 0.92), Math.max(0.08, AbyssStyle.surfaceDeep.b * 0.92), 0.97)
                border.width: 1
                border.color: Qt.alpha(AbyssStyle.textColor, 0.16)

                ColumnLayout {
                    id: dotPreviewCol
                    x: 10
                    y: 9
                    width: parent.width - 20
                    spacing: 5
                    StyledText {
                        objectName: "aquaChatDotPreviewPrompt"
                        Layout.fillWidth: true
                        text: String(root.effectiveHoveredTurn?.promptText ?? "")
                        textFormat: Text.PlainText
                        wrapMode: Text.WordWrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                        font.pixelSize: Appearance.font.pixelSize.small
                        font.weight: Font.DemiBold
                        color: AbyssStyle.textColor
                    }
                    StyledText {
                        objectName: "aquaChatDotPreviewReply"
                        visible: String(root.effectiveHoveredTurn?.replyText ?? "").length > 0
                        Layout.fillWidth: true
                        text: String(root.effectiveHoveredTurn?.replyText ?? "")
                        textFormat: Text.PlainText
                        wrapMode: Text.WordWrap
                        maximumLineCount: 3
                        elide: Text.ElideRight
                        font.pixelSize: Appearance.font.pixelSize.smallest
                        color: Appearance.colors.colSubtext
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        StyledText {
                            objectName: "aquaChatDotPreviewCounter"
                            text: String(root.effectiveHoveredTurn?.turnNumber ?? 1) + " of " + String(root.chatTurns.length)
                            font.pixelSize: Appearance.font.pixelSize.smallest - 1
                            color: Qt.alpha(AbyssStyle.textColor, 0.55)
                        }
                        Item {
                            Layout.fillWidth: true
                        }
                        StyledText {
                            objectName: "aquaChatDotPreviewTime"
                            text: root.formatTurnTimestamp(root.effectiveHoveredTurn?.createdMs ?? 0)
                            font.pixelSize: Appearance.font.pixelSize.smallest - 1
                            color: Qt.alpha(AbyssStyle.textColor, 0.55)
                        }
                    }
                }
            }
        }

        // Modern Desktop AI Thinking & Live Drafting Status Card (ChatGPT / Claude / Cursor / Antigravity style)
        Rectangle {
            id: thinkingCard
            objectName: "aquaThinkingCard"
            visible: root.editing && !root.editorMode && AquaMind.isWorking && !root.swarmCoversChatBody
            x: 0
            y: Math.max(0, content.height - (controlsColumn.visible ? controlsColumn.height + content.spacing : 0) - height)
            width: content.width
            height: implicitHeight
            Layout.fillWidth: true
            Layout.preferredHeight: implicitHeight
            implicitHeight: 12 + 20 + (streamingPreviewBox.visible ? (5 + streamingPreviewBox.implicitHeight) : 0)
            radius: Math.max(10, Math.min(14, root.edgeRadius - 6))
            color: Qt.alpha(AbyssStyle.accent, 0.08)
            border.width: 1
            border.color: Qt.alpha(AbyssStyle.accent, 0.28)
            clip: true
            onVisibleChanged: {
                if (visible && transcript.count > 0)
                    Qt.callLater(() => {
                        if (root.editing)
                            transcript.positionViewAtEnd();
                    });
            }

            ColumnLayout {
                id: thinkingCardCol
                x: 9
                y: 6
                width: Math.max(0, parent.width - 18)
                spacing: 5

                RowLayout {
                    x: 0
                    y: 0
                    width: parent.width
                    height: 20
                    Layout.fillWidth: true
                    spacing: 6

                    Item {
                        id: thinkingPulseBox
                        objectName: "aquaThinkingPulse"
                        Layout.preferredWidth: 34
                        Layout.preferredHeight: 18
                        implicitWidth: 34
                        implicitHeight: 18
                        Row {
                            anchors.centerIn: parent
                            spacing: 3
                            MaterialSymbol {
                                anchors.verticalCenter: parent.verticalCenter
                                text: AquaMind.workPhase === "tool" ? "terminal" : (AquaMind.workPhase === "drafting" ? "edit_note" : (AquaMind.workPhase === "deep" ? "psychology_alt" : "psychology"))
                                iconSize: 14
                                color: AbyssStyle.accent
                            }
                            Repeater {
                                model: 3
                                Rectangle {
                                    required property int index
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 4
                                    height: 4
                                    radius: 2
                                    color: AbyssStyle.accent
                                    opacity: root.thinkingAnimTick === index ? 1.0 : 0.32
                                    scale: root.thinkingAnimTick === index ? 1.2 : 0.88
                                    Behavior on opacity {
                                        NumberAnimation {
                                            duration: 160
                                        }
                                    }
                                    Behavior on scale {
                                        NumberAnimation {
                                            duration: 160
                                        }
                                    }
                                }
                            }
                        }
                    }

                    StyledText {
                        id: thinkingPhaseLabel
                        objectName: "aquaThinkingLabel"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 88
                        clip: true
                        text: AquaMind.workStatusTitle
                        elide: Text.ElideRight
                        font.pixelSize: Appearance.font.pixelSize.smallest
                        font.weight: Font.DemiBold
                        color: AbyssStyle.textColor
                    }

                    Rectangle {
                        id: thinkingRouteBadge
                        objectName: "aquaThinkingRouteBadge"
                        visible: AquaMind.activeRoutedRoleLabel.length > 0
                        Layout.preferredWidth: implicitWidth
                        Layout.maximumWidth: 108
                        Layout.preferredHeight: 18
                        implicitWidth: Math.min(108, thinkingRouteBadgeRow.implicitWidth + 10)
                        implicitHeight: 18
                        radius: 9
                        clip: true
                        color: AquaMind.activeRoutedRole === "thinking" ? Qt.alpha(AbyssStyle.accent, 0.20) : root.colBoxElevated
                        border.width: 1
                        border.color: AquaMind.activeRoutedRole === "thinking" ? Qt.alpha(AbyssStyle.accent, 0.42) : Qt.alpha(AbyssStyle.textColor, 0.18)
                        HoverHandler {
                            id: thinkingRouteHover
                        }
                        StyledToolTip {
                            extraVisibleCondition: thinkingRouteHover.hovered && (AquaMind.activeRoutedReason.length > 0 || AquaMind.activeRoutedModelLabel.length > 0)
                            text: AquaMind.activeRoutedReason + (AquaMind.activeRoutedModelLabel.length > 0 ? (" · " + AquaMind.activeRoutedModelLabel) : "") + (AquaMind.activeRoutedDirective.length > 0 ? (" · " + AquaMind.activeRoutedDirective) : "")
                        }
                        Row {
                            id: thinkingRouteBadgeRow
                            anchors.centerIn: parent
                            spacing: 3
                            MaterialSymbol {
                                anchors.verticalCenter: parent.verticalCenter
                                text: AquaMind.activeRoutedRoleLabel === "Domain RAG" ? "menu_book" : (AquaMind.activeRoutedRole === "thinking" ? "psychology" : (AquaMind.activeRoutedRoleLabel === "Fast Chat" ? "chat_bubble" : "bolt"))
                                iconSize: 11
                                color: AquaMind.activeRoutedRole === "thinking" ? AbyssStyle.accent : AbyssStyle.textColor
                            }
                            StyledText {
                                id: thinkingRouteBadgeText
                                objectName: "aquaThinkingRouteText"
                                anchors.verticalCenter: parent.verticalCenter
                                width: Math.min(implicitWidth, 84)
                                elide: Text.ElideRight
                                text: AquaMind.activeRoutedRoleLabel
                                font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                font.weight: Font.DemiBold
                                color: AquaMind.activeRoutedRole === "thinking" ? AbyssStyle.accent : AbyssStyle.textColor
                            }
                        }
                    }

                    StyledText {
                        id: thinkingElapsedText
                        objectName: "aquaThinkingTimer"
                        visible: AquaMind.workElapsedLabel.length > 0
                        text: AquaMind.workElapsedLabel
                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                        color: Appearance.colors.colSubtext
                    }

                    RippleButton {
                        id: thinkingPreviewToggleBtn
                        objectName: "aquaThinkingTogglePreview"
                        visible: AquaMind.workStatusDetail.length > 0
                        Layout.preferredWidth: 20
                        Layout.preferredHeight: 20
                        implicitWidth: 20
                        implicitHeight: 20
                        buttonRadius: 10
                        colBackground: "transparent"
                        colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.14)
                        onClicked: AquaMind.toggleWorkActivityExpanded()
                        StyledToolTip {
                            extraVisibleCondition: thinkingPreviewToggleBtn.buttonHovered
                            text: AquaMind.workActivityExpanded ? "Show current step only" : "View activity log"
                        }
                        contentItem: MaterialSymbol {
                            anchors.centerIn: parent
                            text: AquaMind.workActivityExpanded ? "expand_less" : "expand_more"
                            iconSize: 14
                            color: Appearance.colors.colSubtext
                        }
                    }

                    RippleButton {
                        id: thinkingStopBtn
                        objectName: "aquaThinkingStopButton"
                        Layout.preferredHeight: 20
                        Layout.preferredWidth: 48
                        implicitHeight: 20
                        implicitWidth: 48
                        buttonRadius: 10
                        colBackground: Qt.alpha(Appearance.colors.colError, 0.16)
                        colBackgroundHover: Qt.alpha(Appearance.colors.colError, 0.28)
                        onClicked: AquaMind.cancel()
                        StyledToolTip {
                            extraVisibleCondition: thinkingStopBtn.buttonHovered
                            text: "Stop generation"
                        }
                        contentItem: Item {
                            Row {
                                anchors.centerIn: parent
                                spacing: 2
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "stop"
                                    iconSize: 12
                                    color: Appearance.colors.colError
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "Stop"
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                    font.weight: Font.DemiBold
                                    color: Appearance.colors.colError
                                }
                            }
                        }
                    }
                }

                Rectangle {
                    id: streamingPreviewBox
                    objectName: "aquaStreamingPreview"
                    visible: root.thinkingPreviewExpanded && AquaMind.workStatusDetail.length > 0
                    x: 0
                    y: 25
                    width: parent.width
                    height: implicitHeight
                    Layout.fillWidth: true
                    Layout.preferredHeight: AquaMind.workPhase === "drafting" ? Math.min(72, streamingPreviewTextItem.implicitHeight + 10) : (AquaMind.workActivityExpanded ? Math.min(108, streamingPreviewTextItem.implicitHeight + 10) : Math.min(24, streamingPreviewTextItem.implicitHeight + 10))
                    implicitHeight: Layout.preferredHeight
                    radius: 8
                    color: Qt.alpha(AbyssStyle.surfaceDeep, 0.45)
                    border.width: 1
                    border.color: Qt.alpha(AbyssStyle.textColor, 0.08)
                    clip: true

                    HoverHandler {
                        blocking: false
                        cursorShape: AquaMind.workPhase === "drafting" ? Qt.IBeamCursor : Qt.PointingHandCursor
                    }

                    TapHandler {
                        acceptedButtons: Qt.LeftButton
                        onTapped: {
                            if (AquaMind.workPhase !== "drafting" && String(streamingPreviewTextItem.selectedText ?? "").length === 0) {
                                AquaMind.toggleWorkActivityExpanded();
                            }
                        }
                    }

                    TextEdit {
                        id: streamingPreviewTextItem
                        objectName: "aquaStreamingPreviewText"
                        property string cachedSelectedText: ""
                        x: 7
                        y: (AquaMind.workActivityExpanded || String(streamingPreviewTextItem.selectedText ?? "").length > 0 || streamingPreviewPressHandler.active) ? 5 : Math.min(5, streamingPreviewBox.height - streamingPreviewTextItem.implicitHeight - 5)
                        width: Math.max(40, parent.width - 14)
                        text: AquaMind.workStatusDetail
                        textFormat: TextEdit.PlainText
                        wrapMode: (AquaMind.workPhase === "drafting" || AquaMind.workActivityExpanded) ? TextEdit.Wrap : TextEdit.NoWrap
                        readOnly: true
                        selectByMouse: true
                        selectByKeyboard: true
                        persistentSelection: true
                        leftPadding: 0
                        rightPadding: 0
                        topPadding: 0
                        bottomPadding: 0
                        renderType: TextEdit.QtRendering
                        color: AquaMind.workPhase === "drafting" ? AbyssStyle.textColor : Appearance.colors.colSubtext
                        selectionColor: Qt.alpha(AbyssStyle.accent, 0.38)
                        selectedTextColor: AbyssStyle.textColor
                        font.hintingPreference: Font.PreferDefaultHinting
                        font.family: Appearance.font.family.main ?? "Roboto Flex"
                        font.pixelSize: Appearance.font.pixelSize.smallest
                        font.variableAxes: Appearance.font.variableAxes.main
                        PointHandler {
                            id: streamingPreviewPressHandler
                            acceptedButtons: Qt.LeftButton
                        }
                        onSelectedTextChanged: {
                            const curSel = String(selectedText ?? "");
                            if (curSel.length > 0) {
                                cachedSelectedText = curSel;
                                root.activeSelectionBubbleIndex = -3;
                                root.clearOtherSelections(-3);
                            } else if (root.activeSelectionBubbleIndex === -3 && cachedSelectedText.length === 0) {
                                root.activeSelectionBubbleIndex = -1;
                            }
                        }
                        onActiveFocusChanged: {
                            root.focusedSelectableCount = Math.max(0, root.focusedSelectableCount + (activeFocus ? 1 : -1));
                        }
                        Keys.onPressed: event => {
                            if ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_C && (streamingPreviewTextItem.selectedText.length > 0 || streamingPreviewTextItem.cachedSelectedText.length > 0)) {
                                root.copyTextToClipboard(streamingPreviewTextItem.selectedText || streamingPreviewTextItem.cachedSelectedText, -3);
                                event.accepted = true;
                            } else if ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_A) {
                                streamingPreviewTextItem.selectAll();
                                event.accepted = true;
                            }
                        }
                    }
                }
            }
        }

        // Two-Tier Small File Editor Popup (expands Chatbox by +50% with sliding animation)
        Rectangle {
            id: editorPopupContainer
            objectName: "aquaEditorPopup"
            visible: root.editorMode
            x: 0
            y: 0
            width: content.width
            height: Math.max(120, content.height - (controlsColumn.visible ? controlsColumn.height + content.spacing : 0))
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: Math.max(10, Math.min(14, root.edgeRadius - 6))
            color: Qt.alpha(AbyssStyle.surfaceDeep, 0.72)
            border.width: 1
            border.color: AquaMind.editorDirty ? Qt.alpha(AbyssStyle.accent, 0.42) : Qt.alpha(AbyssStyle.textColor, 0.12)
            clip: true

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 8
                spacing: 6

                RowLayout {
                    id: editorToolbar
                    Layout.fillWidth: true
                    spacing: 6
                    MaterialSymbol {
                        text: "code"
                        iconSize: 16
                        color: AbyssStyle.accent
                    }
                    StyledText {
                        id: editorTitleLabel
                        objectName: "aquaEditorFileName"
                        text: AquaMind.editorFileName + (AquaMind.editorDirty ? " *" : "")
                        font.pixelSize: Appearance.font.pixelSize.small
                        font.weight: Font.DemiBold
                        color: AbyssStyle.textColor
                        elide: Text.ElideMiddle
                        Layout.fillWidth: true
                        Layout.minimumWidth: 40
                    }
                    StyledText {
                        objectName: "aquaEditorMetaLabel"
                        text: String(AquaMind.editorLineCount) + "L · " + root.formatBytes(AquaMind.editorByteSize) + (AquaMind.editorStatusMessage ? (" · " + AquaMind.editorStatusMessage) : "")
                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                        color: AquaMind.editorStatusMessage === "Saved" ? AbyssStyle.accent : Appearance.colors.colSubtext
                    }
                    RippleButton {
                        id: editorOpenExtBtn
                        objectName: "aquaEditorOpenExternalButton"
                        Layout.preferredHeight: 24
                        Layout.preferredWidth: 68
                        implicitHeight: 24
                        implicitWidth: 68
                        buttonRadius: 10
                        colBackground: root.colBoxElevated
                        colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.16)
                        onClicked: AquaMind.openFileInEditor(AquaMind.editorFilePath, true)
                        StyledToolTip {
                            extraVisibleCondition: editorOpenExtBtn.buttonHovered
                            text: "Open in system default editor"
                        }
                        contentItem: Item {
                            implicitWidth: editorOpenExtRow.implicitWidth
                            implicitHeight: editorOpenExtRow.implicitHeight
                            Row {
                                id: editorOpenExtRow
                                anchors.centerIn: parent
                                spacing: 3
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "open_in_new"
                                    iconSize: 12
                                    color: AbyssStyle.textColor
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: "Editor"
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                    color: AbyssStyle.textColor
                                }
                            }
                        }
                    }
                    RippleButton {
                        id: editorSaveBtn
                        objectName: "aquaEditorSaveButton"
                        Layout.preferredHeight: 24
                        Layout.preferredWidth: 56
                        implicitHeight: 24
                        implicitWidth: 56
                        buttonRadius: 10
                        enabled: !AquaMind.editorSaving
                        colBackground: AquaMind.editorDirty ? Qt.alpha(AbyssStyle.accent, 0.24) : root.colBoxElevated
                        colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.34)
                        onClicked: AquaMind.saveEditorPopup()
                        contentItem: StyledText {
                            anchors.centerIn: parent
                            text: AquaMind.editorSaving ? "..." : "Save"
                            font.pixelSize: Appearance.font.pixelSize.smallest
                            font.weight: Font.DemiBold
                            color: AquaMind.editorDirty ? AbyssStyle.accent : AbyssStyle.textColor
                        }
                    }
                    RippleButton {
                        id: editorCloseBtn
                        objectName: "aquaEditorCloseButton"
                        Layout.preferredHeight: 24
                        Layout.preferredWidth: 24
                        implicitHeight: 24
                        implicitWidth: 24
                        buttonRadius: 12
                        colBackground: root.colBoxElevated
                        colBackgroundHover: root.colBoxHover
                        onClicked: AquaMind.closeEditorPopup()
                        StyledToolTip {
                            extraVisibleCondition: editorCloseBtn.buttonHovered
                            text: "Back to chat"
                        }
                        contentItem: MaterialSymbol {
                            anchors.centerIn: parent
                            text: "close"
                            iconSize: 14
                            color: AbyssStyle.textColor
                        }
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    radius: 8
                    color: root.colBoxSubtle
                    border.width: 1
                    border.color: editorTextArea.activeFocus ? Qt.alpha(AbyssStyle.accent, 0.32) : Qt.alpha(AbyssStyle.textColor, 0.08)
                    clip: true

                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 4
                        spacing: 4

                        // Line-number gutter
                        Rectangle {
                            Layout.preferredWidth: 28
                            Layout.fillHeight: true
                            radius: 5
                            color: root.colBoxSubtle
                            clip: true
                            StyledText {
                                x: 4
                                y: 6 - editorFlickable.contentY
                                width: parent.width - 8
                                horizontalAlignment: Text.AlignRight
                                font.family: "monospace"
                                font.pixelSize: Appearance.font.pixelSize.smallest
                                color: Qt.alpha(AbyssStyle.textColor, 0.38)
                                text: {
                                    const n = Math.max(1, Math.min(300, AquaMind.editorLineCount));
                                    const lines = [];
                                    for (let i = 1; i <= n; ++i)
                                        lines.push(String(i));
                                    return lines.join("\n");
                                }
                            }
                        }

                        Flickable {
                            id: editorFlickable
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            contentWidth: width
                            contentHeight: Math.max(height, editorTextArea.implicitHeight + 12)
                            clip: true
                            boundsBehavior: Flickable.StopAtBounds

                            TextArea {
                                id: editorTextArea
                                objectName: "aquaEditorTextArea"
                                width: editorFlickable.width
                                height: Math.max(editorFlickable.height, implicitHeight)
                                text: AquaMind.editorContent
                                wrapMode: TextEdit.Wrap
                                selectByMouse: true
                                color: AbyssStyle.textColor
                                selectionColor: Qt.alpha(AbyssStyle.accent, 0.32)
                                selectedTextColor: AbyssStyle.textColor
                                font.family: "monospace"
                                font.pixelSize: Appearance.font.pixelSize.smallest
                                leftPadding: 6
                                rightPadding: 6
                                topPadding: 6
                                bottomPadding: 6
                                background: null
                                onActiveFocusChanged: if (activeFocus)
                                    root.wantsKeyboardFocus = true
                                onTextChanged: {
                                    if (text !== AquaMind.editorContent)
                                        AquaMind.updateEditorContent(text);
                                }
                                Keys.onPressed: event => {
                                    if ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_S) {
                                        event.accepted = true;
                                        AquaMind.saveEditorPopup();
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        Item {
            id: controlsColumn
            visible: root.controlsVisible
            x: 0
            y: root.editing ? Math.max(0, content.height - height) : ((todayContextHeader.visible ? todayContextHeader.height + content.spacing : 0) + (speechText.visible ? speechText.implicitHeight + content.spacing : 0) + (todayContextRows.visible ? todayContextRows.implicitHeight + content.spacing : 0))
            width: content.width
            readonly property real topPanelsHeight: (profileBox.visible ? profileBox.implicitHeight + spacing : 0) + (clarificationCard.visible ? clarificationCard.implicitHeight + spacing : 0) + (slashCommandPopup.visible ? slashCommandPopup.implicitHeight + spacing : 0) + (toastBanner.visible ? toastBanner.implicitHeight + spacing : 0)
            readonly property real targetHeight: root.editing ? composer.implicitHeight + topPanelsHeight : 28
            height: targetHeight
            implicitHeight: targetHeight
            Layout.fillWidth: true
            Layout.preferredHeight: targetHeight
            property real spacing: 5
            CheckInRow {
                visible: !root.editing && AquaMind.checkInStage === "mood"
                field: "mood"
                selectedValue: AquaMind.userMood
                options: [
                    {
                        value: "terrible",
                        label: Translation.tr("Awful")
                    },
                    {
                        value: "bad",
                        label: Translation.tr("Low")
                    },
                    {
                        value: "okay",
                        label: Translation.tr("Okay")
                    },
                    {
                        value: "good",
                        label: Translation.tr("Good")
                    },
                    {
                        value: "great",
                        label: Translation.tr("Great")
                    }
                ]
            }
            CheckInRow {
                visible: !root.editing && AquaMind.checkInStage === "energy"
                field: "energy"
                selectedValue: AquaMind.userEnergy
                options: [
                    {
                        value: "drained",
                        label: Translation.tr("Drained")
                    },
                    {
                        value: "low",
                        label: Translation.tr("Low")
                    },
                    {
                        value: "medium",
                        label: Translation.tr("Mid")
                    },
                    {
                        value: "high",
                        label: Translation.tr("High")
                    },
                    {
                        value: "peak",
                        label: Translation.tr("Peak")
                    }
                ]
            }
            Rectangle {
                id: profileBox
                objectName: "aquaProfilePanel"
                readonly property bool logicallyOpen: root.editing && ((root.profileStage === 1 && AquaMind.thinkingSupported) || root.profileStage === 2 || AquaMind.pendingDeleteStage > 0 || root.effortClosingHold)
                property real profileSlideProgress: logicallyOpen ? 1.0 : 0.0
                Behavior on profileSlideProgress {
                    enabled: root.visible && AquaMind.liveModelAutoDetectAllowed
                    NumberAnimation {
                        duration: 185
                        easing.type: Easing.OutCubic
                    }
                }
                visible: root.editing && (logicallyOpen || profileSlideProgress > 0.01)
                clip: true
                opacity: profileSlideProgress
                x: 0
                y: 0
                width: content.width
                height: implicitHeight
                Layout.fillWidth: true
                Layout.preferredHeight: implicitHeight
                implicitHeight: Math.round((profilePanel.syncImplicitHeight + 16) * profileSlideProgress)
                radius: Math.max(10, Math.min(14, root.edgeRadius - 6))
                color: root.colBoxLayer
                border.width: 1
                border.color: AquaMind.pendingDeleteStage > 0 ? Qt.alpha(Appearance.colors.colError, 0.45) : Qt.alpha(AbyssStyle.textColor, .08)
                Item {
                    id: profilePanel
                    x: 8
                    y: Math.round(8 - (1.0 - profileBox.profileSlideProgress) * 14)
                    width: parent.width - 16
                    readonly property real subPanelOffset: deleteConfirmBar.visible ? deleteConfirmBar.height + 5 : 0
                    readonly property real syncImplicitHeight: subPanelOffset + (effortPanel.visible ? effortPanel.implicitHeight : 0) + (modelPickerPanel.visible ? modelPickerPanel.implicitHeight : 0)
                    height: syncImplicitHeight
                    RowLayout {
                        id: deleteConfirmBar
                        objectName: "aquaDeleteConfirmBar"
                        visible: AquaMind.pendingDeleteStage > 0
                        width: parent.width
                        height: 26
                        spacing: 6
                        MaterialSymbol {
                            text: AquaMind.pendingDeleteStage === 2 ? "delete_forever" : "warning"
                            iconSize: 17
                            color: Appearance.colors.colError
                        }
                        StyledText {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            text: (AquaMind.pendingDeleteStage === 2 ? "Confirm 2/2 (Final): " : "Confirm 1/2: ") + AquaMind.pendingDeletePath.split("/").pop()
                            elide: Text.ElideMiddle
                            font.pixelSize: Appearance.font.pixelSize.smallest
                            font.weight: Font.DemiBold
                            color: Appearance.colors.colError
                        }
                        RippleButton {
                            id: confirmDelBtn
                            objectName: "aquaAgentConfirmDelete"
                            Layout.preferredWidth: AquaMind.pendingDeleteStage === 2 ? 78 : 68
                            Layout.preferredHeight: 26
                            implicitWidth: Layout.preferredWidth
                            implicitHeight: 26
                            buttonRadius: 13
                            colBackground: Qt.alpha(Appearance.colors.colError, 0.22)
                            colBackgroundHover: Qt.alpha(Appearance.colors.colError, 0.35)
                            onClicked: AquaMind.confirmAgentDelete()
                            contentItem: StyledText {
                                anchors.centerIn: parent
                                text: AquaMind.pendingDeleteStage === 2 ? "Delete 2/2" : "Confirm 1/2"
                                horizontalAlignment: Text.AlignHCenter
                                font.pixelSize: Appearance.font.pixelSize.smallest
                                font.weight: Font.DemiBold
                                color: Appearance.colors.colError
                            }
                        }
                        RippleButton {
                            id: cancelDelBtn
                            objectName: "aquaAgentCancelDelete"
                            Layout.preferredWidth: 26
                            Layout.preferredHeight: 26
                            implicitWidth: 26
                            implicitHeight: 26
                            buttonRadius: 13
                            colBackground: root.colBoxElevated
                            colBackgroundHover: root.colBoxHover
                            onClicked: AquaMind.cancelAgentDelete()
                            StyledToolTip {
                                extraVisibleCondition: cancelDelBtn.buttonHovered
                                text: "Cancel delete"
                            }
                            contentItem: MaterialSymbol {
                                anchors.centerIn: parent
                                text: "close"
                                iconSize: 15
                                color: AbyssStyle.textColor
                            }
                        }
                    }
                    Item {
                        id: effortPanel
                        objectName: "aquaEffortPanel"
                        visible: (root.profileStage === 1 || (root.profileStage === 0 && root.lastProfileStage === 1 && (root.effortClosingHold || profileBox.profileSlideProgress > 0.01))) && AquaMind.thinkingSupported
                        y: profilePanel.subPanelOffset
                        width: parent.width
                        height: implicitHeight
                        implicitHeight: 24 + effortMenu.implicitHeight
                        RowLayout {
                            width: parent.width
                            height: 20
                            spacing: 6
                            StyledText {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: "Thinking effort"
                                verticalAlignment: Text.AlignVCenter
                                font.pixelSize: Appearance.font.pixelSize.smallest
                                color: Appearance.colors.colSubtext
                            }
                            RippleButton {
                                id: autoEffortBtn
                                objectName: "aquaEffortOption-auto"
                                readonly property bool isSelected: AquaMind.effectiveThinkingEffort === "auto"
                                implicitWidth: 44
                                implicitHeight: 20
                                width: 44
                                height: 20
                                toggled: isSelected
                                enabled: !AquaMind.busy
                                buttonRadius: 10
                                colBackground: root.colBoxElevated
                                colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.16)
                                colBackgroundToggled: Qt.alpha(AbyssStyle.accent, 0.22)
                                colBackgroundToggledHover: Qt.alpha(AbyssStyle.accent, 0.28)
                                onClicked: {
                                    AquaMind.setThinkingEffort("auto");
                                    root.triggerEffortSlideClose();
                                }
                                contentItem: Item {
                                    StyledText {
                                        anchors.centerIn: parent
                                        text: "Auto"
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                        font.weight: autoEffortBtn.isSelected ? Font.DemiBold : Font.Normal
                                        color: autoEffortBtn.isSelected ? AbyssStyle.accent : Appearance.colors.colSubtext
                                    }
                                }
                            }
                            StyledText {
                                text: AquaMind.thinkingEffortLabel
                                verticalAlignment: Text.AlignVCenter
                                font.pixelSize: Appearance.font.pixelSize.smallest
                                font.weight: Font.DemiBold
                                color: Appearance.colors.colPrimary
                            }
                        }
                        Item {
                            id: effortMenu
                            objectName: "aquaThinkingEffort"
                            y: 24
                            width: parent.width
                            height: implicitHeight
                            implicitHeight: 36
                            readonly property bool autoActive: AquaMind.effectiveThinkingEffort === "auto"
                            opacity: autoActive ? 0.55 : 1.0
                            property bool draggingSlider: false
                            readonly property int stepCount: Math.max(1, effortRepeater.count)
                            readonly property real stepSlotWidth: width / stepCount
                            readonly property int activeStepIndex: {
                                const levels = AquaMind.thinkingLevels ?? [];
                                const cur = AquaMind.effectiveThinkingEffort;
                                for (let i = 0; i < levels.length; ++i) {
                                    const val = String(levels[i]?.value ?? "");
                                    if (val === cur || (cur === "off" && val === "instant"))
                                        return i;
                                }
                                return 0;
                            }
                            property real animatedStepIndex: activeStepIndex
                            Behavior on animatedStepIndex {
                                enabled: root.visible && AquaMind.liveModelAutoDetectAllowed
                                NumberAnimation {
                                    duration: 145
                                    easing.type: Easing.OutCubic
                                }
                            }
                            function stepIndexAtX(localX): int {
                                const count = Math.max(1, (AquaMind.thinkingLevels ?? []).length);
                                if (count <= 1 || width <= 0)
                                    return 0;
                                const pad = stepSlotWidth * 0.5;
                                const trackW = Math.max(1, width - stepSlotWidth);
                                const ratio = Math.max(0, Math.min(1, (localX - pad) / trackW));
                                return Math.max(0, Math.min(count - 1, Math.round(ratio * (count - 1))));
                            }
                            function applyEffortAtX(localX, closeAfter = false): bool {
                                const levels = AquaMind.thinkingLevels ?? [];
                                if (levels.length === 0 || AquaMind.busy)
                                    return false;
                                const idx = stepIndexAtX(localX);
                                const item = levels[idx];
                                if (item && item.value !== undefined) {
                                    AquaMind.setThinkingEffort(item.value);
                                }
                                if (closeAfter) {
                                    root.triggerEffortSlideClose();
                                }
                                return true;
                            }
                            Rectangle {
                                id: effortSliderTrackBg
                                objectName: "aquaThinkingEffortSliderTrack"
                                x: Math.round(effortMenu.stepSlotWidth * 0.5)
                                y: 9
                                width: Math.max(0, effortMenu.width - effortMenu.stepSlotWidth)
                                height: 4
                                radius: 2
                                color: Qt.alpha(AbyssStyle.textColor, 0.14)
                            }
                            Rectangle {
                                id: effortSliderTrackFill
                                x: effortSliderTrackBg.x
                                y: effortSliderTrackBg.y
                                width: effortMenu.autoActive ? 0 : (effortMenu.stepCount > 1 ? Math.round(effortSliderTrackBg.width * (effortMenu.animatedStepIndex / (effortMenu.stepCount - 1))) : 0)
                                height: 4
                                radius: 2
                                color: AbyssStyle.accent
                            }
                            Rectangle {
                                id: effortSliderThumb
                                objectName: "aquaThinkingEffortThumb"
                                visible: !effortMenu.autoActive
                                z: 5
                                width: 14
                                height: 14
                                radius: 7
                                x: Math.round((effortMenu.animatedStepIndex + 0.5) * effortMenu.stepSlotWidth - width / 2)
                                y: 4
                                color: AbyssStyle.accent
                                border.width: 2
                                border.color: Appearance.colors.colOnPrimary
                            }
                            Repeater {
                                id: effortRepeater
                                model: AquaMind.thinkingLevels
                                RippleButton {
                                    id: effortOption
                                    required property var modelData
                                    required property int index
                                    objectName: "aquaEffortOption-" + String(modelData.value)
                                    readonly property string shortStepLabel: modelData.value === "instant" || modelData.value === "off" ? "Instant" : modelData.value === "low" ? "Low" : modelData.value === "medium" ? "Med" : modelData.value === "high" ? "High" : modelData.value === "xhigh" ? "XHigh" : "Max"
                                    x: Math.round(index * effortMenu.stepSlotWidth)
                                    y: 0
                                    width: Math.max(28, Math.round(effortMenu.stepSlotWidth))
                                    height: 36
                                    implicitWidth: 32
                                    implicitHeight: 36
                                    buttonText: modelData.label
                                    toggled: AquaMind.effectiveThinkingEffort === modelData.value || (AquaMind.effectiveThinkingEffort === "off" && modelData.value === "instant")
                                    enabled: !AquaMind.busy
                                    buttonRadius: 8
                                    colBackground: "transparent"
                                    colBackgroundHover: Qt.alpha(AbyssStyle.accent, .10)
                                    colBackgroundToggled: "transparent"
                                    colBackgroundToggledHover: Qt.alpha(AbyssStyle.accent, .14)
                                    downAction: event => {
                                        effortMenu.draggingSlider = false;
                                    }
                                    moveAction: event => {
                                        if (effortOption.down) {
                                            effortMenu.draggingSlider = true;
                                            effortOption.suppressClickOnRelease = true;
                                            effortMenu.applyEffortAtX(effortOption.x + event.x, false);
                                        }
                                    }
                                    releaseAction: () => {
                                        if (effortMenu.draggingSlider) {
                                            effortMenu.draggingSlider = false;
                                            root.triggerEffortSlideClose();
                                        }
                                    }
                                    onClicked: {
                                        AquaMind.setThinkingEffort(modelData.value);
                                        root.triggerEffortSlideClose();
                                    }
                                    contentItem: Item {
                                        Rectangle {
                                            anchors.horizontalCenter: parent.horizontalCenter
                                            y: 6
                                            width: 10
                                            height: 10
                                            radius: 5
                                            visible: !effortOption.toggled
                                            color: (!effortMenu.autoActive && effortOption.index <= effortMenu.activeStepIndex) ? Qt.alpha(AbyssStyle.accent, 0.72) : Appearance.colors.colLayer2
                                            border.width: 1
                                            border.color: Qt.alpha(AbyssStyle.textColor, 0.28)
                                        }
                                        StyledText {
                                            objectName: "aquaEffortLabel-" + String(effortOption.modelData.value)
                                            anchors.horizontalCenter: parent.horizontalCenter
                                            y: 20
                                            height: 14
                                            text: effortOption.shortStepLabel
                                            horizontalAlignment: Text.AlignHCenter
                                            verticalAlignment: Text.AlignVCenter
                                            font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                            font.weight: effortOption.toggled ? Font.DemiBold : Font.Normal
                                            color: effortOption.toggled ? AbyssStyle.accent : Appearance.colors.colSubtext
                                        }
                                    }
                                }
                            }
                        }
                    }
                    Item {
                        id: modelPickerPanel
                        objectName: "aquaModelPicker"
                        visible: root.profileStage === 2 || (root.profileStage === 0 && root.lastProfileStage === 2 && !root.effortClosingHold && profileBox.profileSlideProgress > 0.01)
                        y: profilePanel.subPanelOffset
                        width: parent.width
                        height: implicitHeight
                        readonly property bool isCustomRoleMode: root.modelPickerRole === "action" || root.modelPickerRole === "thinking"
                        readonly property real optionsTopY: isCustomRoleMode ? 48 : 24
                        implicitHeight: optionsTopY + Math.max(0, modelRepeater.count * 34 + Math.max(0, modelRepeater.count - 1) * 4)

                        // Hidden compatibility anchors for tests
                        Item {
                            id: modelRouteStatusText
                            objectName: "aquaModelRouteStatus"
                            visible: false
                            property string text: AquaMind.routingSummaryLabel
                        }
                        Item {
                            id: autoRouteToggleBtn
                            objectName: "aquaAutoRouteToggle"
                            visible: false
                            property bool toggled: AquaMind.autoModelRoutingEnabled
                        }
                        Item {
                            id: mtpOptimizeToggleBtn
                            objectName: "aquaMtpOptimizeToggle"
                            visible: false
                            property bool toggled: AquaMind.mtpOptimizeEnabled
                        }

                        // Row 1: [Auto] [Custom] + [Reload & detect models] on the same line
                        Item {
                            id: modeHeaderRow
                            x: 0
                            y: 0
                            width: parent.width
                            height: 20
                            readonly property real refreshBtnW: 22
                            readonly property real modeTabW: Math.max(40, (width - refreshBtnW - 8) / 2)

                            RippleButton {
                                id: pickerModeAutoBtn
                                objectName: "aquaPickerRolePrimary"
                                x: 0
                                y: 0
                                width: modeHeaderRow.modeTabW
                                height: 20
                                implicitWidth: width
                                implicitHeight: 20
                                toggled: !modelPickerPanel.isCustomRoleMode
                                buttonRadius: 8
                                colBackground: root.colBoxLayer
                                colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.14)
                                colBackgroundToggled: Appearance.colors.colPrimaryContainer
                                colBackgroundToggledHover: Appearance.colors.colPrimaryContainerHover
                                onClicked: root.modelPickerRole = "primary"
                                contentItem: Item {
                                    StyledText {
                                        anchors.fill: parent
                                        leftPadding: 4
                                        rightPadding: 4
                                        text: "Auto"
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        elide: Text.ElideRight
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                        font.weight: pickerModeAutoBtn.toggled ? Font.DemiBold : Font.Normal
                                        color: pickerModeAutoBtn.toggled ? Appearance.colors.colOnPrimaryContainer : Appearance.colors.colSubtext
                                    }
                                }
                            }

                            RippleButton {
                                id: pickerModeCustomBtn
                                objectName: "aquaPickerRoleCustom"
                                x: modeHeaderRow.modeTabW + 4
                                y: 0
                                width: modeHeaderRow.modeTabW
                                height: 20
                                implicitWidth: width
                                implicitHeight: 20
                                toggled: modelPickerPanel.isCustomRoleMode
                                buttonRadius: 8
                                colBackground: root.colBoxLayer
                                colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.14)
                                colBackgroundToggled: Appearance.colors.colPrimaryContainer
                                colBackgroundToggledHover: Appearance.colors.colPrimaryContainerHover
                                onClicked: {
                                    if (!modelPickerPanel.isCustomRoleMode)
                                        root.modelPickerRole = "action";
                                }
                                contentItem: Item {
                                    StyledText {
                                        anchors.fill: parent
                                        leftPadding: 4
                                        rightPadding: 4
                                        text: "Custom"
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        elide: Text.ElideRight
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                        font.weight: pickerModeCustomBtn.toggled ? Font.DemiBold : Font.Normal
                                        color: pickerModeCustomBtn.toggled ? Appearance.colors.colOnPrimaryContainer : Appearance.colors.colSubtext
                                    }
                                }
                            }

                            RippleButton {
                                id: pickerRefreshBtn
                                objectName: "aquaPickerRefreshModelsButton"
                                x: Math.max(0, modeHeaderRow.width - width)
                                y: 0
                                width: modeHeaderRow.refreshBtnW
                                height: 20
                                implicitHeight: 20
                                implicitWidth: modeHeaderRow.refreshBtnW
                                enabled: !AquaMind.refreshingModels
                                buttonRadius: 8
                                colBackground: root.colBoxElevated
                                colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.16)
                                onClicked: AquaMind.refreshAvailableModels(true)
                                StyledToolTip {
                                    extraVisibleCondition: pickerRefreshBtn.buttonHovered
                                    text: "Auto-detect & refresh available models"
                                }
                                contentItem: Item {
                                    MaterialSymbol {
                                        anchors.centerIn: parent
                                        text: "sync"
                                        iconSize: 13
                                        color: AquaMind.refreshingModels ? Appearance.colors.colSubtext : AbyssStyle.accent
                                    }
                                }
                            }
                        }

                        // Row 2: [UI Action] [Deep Thinking] (only shown when Custom is selected)
                        Item {
                            id: customRoleSubRow
                            visible: modelPickerPanel.isCustomRoleMode
                            x: 0
                            y: 24
                            width: parent.width
                            height: 20
                            readonly property real subTabW: Math.max(40, (width - 4) / 2)

                            RippleButton {
                                id: pickerRoleActionBtn
                                objectName: "aquaPickerRoleAction"
                                x: 0
                                y: 0
                                width: customRoleSubRow.subTabW
                                height: 20
                                implicitWidth: width
                                implicitHeight: 20
                                toggled: root.modelPickerRole === "action"
                                buttonRadius: 8
                                colBackground: root.colBoxLayer
                                colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.14)
                                colBackgroundToggled: Appearance.colors.colPrimaryContainer
                                colBackgroundToggledHover: Appearance.colors.colPrimaryContainerHover
                                onClicked: root.modelPickerRole = "action"
                                contentItem: Item {
                                    StyledText {
                                        anchors.fill: parent
                                        leftPadding: 4
                                        rightPadding: 4
                                        text: "UI Action"
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        elide: Text.ElideRight
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                        font.weight: pickerRoleActionBtn.toggled ? Font.DemiBold : Font.Normal
                                        color: pickerRoleActionBtn.toggled ? Appearance.colors.colOnPrimaryContainer : Appearance.colors.colSubtext
                                    }
                                }
                            }

                            RippleButton {
                                id: pickerRoleThinkingBtn
                                objectName: "aquaPickerRoleThinking"
                                x: customRoleSubRow.subTabW + 4
                                y: 0
                                width: customRoleSubRow.subTabW
                                height: 20
                                implicitWidth: width
                                implicitHeight: 20
                                toggled: root.modelPickerRole === "thinking"
                                buttonRadius: 8
                                colBackground: root.colBoxLayer
                                colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.14)
                                colBackgroundToggled: Appearance.colors.colPrimaryContainer
                                colBackgroundToggledHover: Appearance.colors.colPrimaryContainerHover
                                onClicked: root.modelPickerRole = "thinking"
                                contentItem: Item {
                                    StyledText {
                                        anchors.fill: parent
                                        leftPadding: 4
                                        rightPadding: 4
                                        text: "Deep Thinking"
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        elide: Text.ElideRight
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                        font.weight: pickerRoleThinkingBtn.toggled ? Font.DemiBold : Font.Normal
                                        color: pickerRoleThinkingBtn.toggled ? Appearance.colors.colOnPrimaryContainer : Appearance.colors.colSubtext
                                    }
                                }
                            }
                        }

                        Repeater {
                            id: modelRepeater
                            model: root.modelPickerRole === "action" ? AquaMind.actionSelectableModels : (root.modelPickerRole === "thinking" ? AquaMind.thinkingSelectableModels : AquaMind.selectableModels)
                            RippleButton {
                                id: modelOption
                                required property var modelData
                                required property int index
                                objectName: "aquaModelOption-" + String(modelData.name)
                                x: 0
                                y: modelPickerPanel.optionsTopY + index * 38
                                width: modelPickerPanel.width
                                height: 34
                                implicitHeight: 34
                                buttonText: modelData.label ?? modelData.name
                                toggled: root.modelPickerRole === "action" ? (AquaMind.configuredActionModel === modelData.name) : (root.modelPickerRole === "thinking" ? (AquaMind.configuredThinkingModel === modelData.name) : (AquaMind.model === modelData.name))
                                enabled: !AquaMind.busy
                                buttonRadius: 12
                                colBackground: "transparent"
                                colBackgroundHover: Qt.alpha(AbyssStyle.accent, .10)
                                colBackgroundToggled: Appearance.colors.colPrimaryContainer
                                colBackgroundToggledHover: Appearance.colors.colPrimaryContainerHover
                                onClicked: {
                                    if (root.modelPickerRole === "action") {
                                        AquaMind.selectActionModel(modelData);
                                    } else if (root.modelPickerRole === "thinking") {
                                        AquaMind.selectThinkingModel(modelData);
                                    } else {
                                        AquaMind.selectModel(modelData);
                                        root.profileStage = 0;
                                        Qt.callLater(() => {
                                            if (!root._destroyed && root.editing && message)
                                                message.forceActiveFocus();
                                        });
                                    }
                                }
                                contentItem: Item {
                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.leftMargin: 12
                                        anchors.rightMargin: 12
                                        spacing: 8
                                        StyledText {
                                            objectName: "aquaModelLabel-" + String(modelOption.modelData.name)
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            Layout.alignment: Qt.AlignVCenter
                                            text: modelOption.buttonText
                                            verticalAlignment: Text.AlignVCenter
                                            elide: Text.ElideRight
                                            font.pixelSize: Appearance.font.pixelSize.small
                                            color: modelOption.toggled ? Appearance.colors.colOnPrimaryContainer : Appearance.colors.colOnLayer1
                                        }
                                        MaterialSymbol {
                                            visible: modelOption.toggled
                                            Layout.alignment: Qt.AlignVCenter
                                            text: "check"
                                            iconSize: 17
                                            color: Appearance.colors.colOnPrimaryContainer
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // Interactive Clarification Card (Codex / Antigravity / Claude Desktop style: 1-3 Ideas + Custom Input)
            Rectangle {
                id: clarificationCard
                objectName: "aquaClarificationCard"
                visible: root.editing && !root.editorMode && AquaMind.activeClarification !== null && Array.isArray(AquaMind.activeClarification?.options) && AquaMind.activeClarification.options.length > 0
                x: 0
                y: profileBox.visible ? profileBox.height + controlsColumn.spacing : 0
                width: content.width
                height: implicitHeight
                Layout.fillWidth: true
                Layout.preferredHeight: implicitHeight
                implicitHeight: clarificationInnerCol.implicitHeight + 16
                radius: Math.max(10, Math.min(14, root.edgeRadius - 6))
                color: Qt.rgba(Appearance.colors.colLayer1.r, Appearance.colors.colLayer1.g, Appearance.colors.colLayer1.b, 0.96)
                border.width: 1
                border.color: Qt.alpha(AbyssStyle.accent, 0.36)
                clip: true
                z: 25

                ColumnLayout {
                    id: clarificationInnerCol
                    x: 8
                    y: 8
                    width: Math.max(0, parent.width - 16)
                    spacing: 5

                    // Header: Question + Skip/Dismiss button
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        Rectangle {
                            Layout.preferredWidth: 20
                            Layout.preferredHeight: 20
                            Layout.alignment: Qt.AlignTop
                            implicitWidth: 20
                            implicitHeight: 20
                            radius: 6
                            color: Qt.alpha(AbyssStyle.accent, 0.16)
                            MaterialSymbol {
                                anchors.centerIn: parent
                                text: "psychology_alt"
                                iconSize: 14
                                color: AbyssStyle.accent
                            }
                        }

                        StyledText {
                            id: clarificationQuestionText
                            objectName: "aquaClarificationQuestion"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            text: String(AquaMind.activeClarification?.question ?? "")
                            textFormat: Text.PlainText
                            wrapMode: Text.WordWrap
                            maximumLineCount: 2
                            elide: Text.ElideRight
                            font.pixelSize: Appearance.font.pixelSize.smallest
                            font.weight: Font.DemiBold
                            color: AbyssStyle.textColor
                        }

                        RippleButton {
                            id: clarificationDismissBtn
                            objectName: "aquaClarificationDismiss"
                            Layout.preferredWidth: 22
                            Layout.preferredHeight: 22
                            Layout.alignment: Qt.AlignTop
                            implicitWidth: 22
                            implicitHeight: 22
                            buttonRadius: 11
                            colBackground: root.colBoxElevated
                            colBackgroundHover: root.colBoxHover
                            onClicked: AquaMind.dismissClarification()
                            StyledToolTip {
                                extraVisibleCondition: clarificationDismissBtn.buttonHovered
                                text: "Dismiss clarification"
                            }
                            contentItem: MaterialSymbol {
                                anchors.centerIn: parent
                                text: "close"
                                iconSize: 13
                                color: Appearance.colors.colSubtext
                            }
                        }
                    }

                    // 1-3 Selectable Idea Options
                    ColumnLayout {
                        id: clarificationOptionsColumn
                        objectName: "aquaClarificationOptions"
                        Layout.fillWidth: true
                        spacing: 4

                        Repeater {
                            id: clarificationOptionsRepeater
                            model: Array.isArray(AquaMind.activeClarification?.options) ? AquaMind.activeClarification.options.slice(0, 3) : []

                            RippleButton {
                                id: clarOptBtn
                                required property var modelData
                                required property int index
                                objectName: "aquaClarificationOption-" + String(index)
                                Layout.fillWidth: true
                                readonly property bool hasDesc: String(modelData?.description ?? "").trim().length > 0
                                readonly property bool isRecommended: Boolean(modelData?.recommended)
                                Layout.preferredHeight: hasDesc ? 38 : 26
                                implicitHeight: hasDesc ? 38 : 26
                                height: implicitHeight
                                enabled: !AquaMind.busy
                                buttonRadius: 8
                                colBackground: isRecommended ? Qt.alpha(AbyssStyle.accent, 0.12) : root.colBoxLayer
                                colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.22)
                                onClicked: AquaMind.selectClarificationOption(index)

                                Rectangle {
                                    anchors.fill: parent
                                    radius: 8
                                    color: "transparent"
                                    border.width: 1
                                    border.color: clarOptBtn.buttonHovered || clarOptBtn.isRecommended ? Qt.alpha(AbyssStyle.accent, clarOptBtn.buttonHovered ? 0.5 : 0.3) : Qt.alpha(AbyssStyle.textColor, 0.09)
                                }

                                contentItem: RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: 7
                                    anchors.rightMargin: 7
                                    spacing: 6

                                    Rectangle {
                                        Layout.preferredWidth: 18
                                        Layout.preferredHeight: 18
                                        implicitWidth: 18
                                        implicitHeight: 18
                                        radius: 5
                                        color: clarOptBtn.isRecommended ? AbyssStyle.accent : root.colBoxElevated
                                        StyledText {
                                            anchors.centerIn: parent
                                            text: String(clarOptBtn.index + 1)
                                            font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                            font.weight: Font.Bold
                                            color: clarOptBtn.isRecommended ? Appearance.colors.colOnPrimary : AbyssStyle.textColor
                                        }
                                    }

                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        spacing: 1

                                        RowLayout {
                                            Layout.fillWidth: true
                                            spacing: 5

                                            StyledText {
                                                objectName: "aquaClarificationOptionLabel-" + String(clarOptBtn.index)
                                                Layout.fillWidth: true
                                                Layout.minimumWidth: 0
                                                text: String(clarOptBtn.modelData?.label ?? "")
                                                textFormat: Text.PlainText
                                                elide: Text.ElideRight
                                                font.pixelSize: Appearance.font.pixelSize.smallest
                                                font.weight: Font.DemiBold
                                                color: AbyssStyle.textColor
                                            }

                                            Rectangle {
                                                objectName: "aquaClarificationRecommended-" + String(clarOptBtn.index)
                                                visible: clarOptBtn.isRecommended
                                                Layout.preferredWidth: recLabel.implicitWidth + 8
                                                Layout.preferredHeight: 15
                                                implicitWidth: recLabel.implicitWidth + 8
                                                implicitHeight: 15
                                                radius: 7
                                                color: Qt.alpha(AbyssStyle.accent, 0.18)
                                                StyledText {
                                                    id: recLabel
                                                    anchors.centerIn: parent
                                                    text: "Recommended"
                                                    font.pixelSize: Appearance.font.pixelSize.smallest - 3
                                                    font.weight: Font.DemiBold
                                                    color: AbyssStyle.accent
                                                }
                                            }
                                        }

                                        StyledText {
                                            visible: clarOptBtn.hasDesc
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            text: String(clarOptBtn.modelData?.description ?? "")
                                            textFormat: Text.PlainText
                                            elide: Text.ElideRight
                                            font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                            color: Appearance.colors.colSubtext
                                        }
                                    }

                                    MaterialSymbol {
                                        text: "north_east"
                                        iconSize: 13
                                        color: clarOptBtn.buttonHovered ? AbyssStyle.accent : Appearance.colors.colSubtext
                                    }
                                }
                            }
                        }
                    }

                    // Custom Idea Input Box (1 custom chat input for user's own idea)
                    RowLayout {
                        id: clarificationCustomRow
                        objectName: "aquaClarificationCustomRow"
                        visible: AquaMind.activeClarification?.allowCustom !== false
                        Layout.fillWidth: true
                        Layout.preferredHeight: 28
                        spacing: 5

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            Layout.preferredHeight: 26
                            implicitHeight: 26
                            radius: 8
                            color: root.colBoxLayer
                            border.width: 1
                            border.color: clarificationCustomField.activeFocus ? Qt.alpha(AbyssStyle.accent, 0.48) : Qt.alpha(AbyssStyle.textColor, 0.10)

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 7
                                anchors.rightMargin: 6
                                spacing: 5

                                MaterialSymbol {
                                    text: "edit_note"
                                    iconSize: 15
                                    color: clarificationCustomField.activeFocus ? AbyssStyle.accent : Appearance.colors.colSubtext
                                }

                                MaterialTextField {
                                    id: clarificationCustomField
                                    objectName: "aquaClarificationCustomInput"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    Layout.preferredHeight: 24
                                    implicitHeight: 24
                                    maximumLength: 600
                                    enableSettingsSearch: false
                                    placeholderText: String(AquaMind.activeClarification?.customPlaceholder ?? "Type your own idea or custom instructions...")
                                    font.pixelSize: Appearance.font.pixelSize.smallest
                                    background: Rectangle {
                                        color: "transparent"
                                        border.width: 0
                                    }
                                    onActiveFocusChanged: if (activeFocus)
                                        root.wantsKeyboardFocus = true
                                    onAccepted: {
                                        const val = text.trim();
                                        if (val.length > 0 && !AquaMind.busy) {
                                            text = "";
                                            AquaMind.submitClarificationCustom(val);
                                        }
                                    }
                                }
                            }
                        }

                        RippleButton {
                            id: clarificationCustomSubmitBtn
                            objectName: "aquaClarificationCustomSubmit"
                            Layout.preferredWidth: 26
                            Layout.preferredHeight: 26
                            implicitWidth: 26
                            implicitHeight: 26
                            buttonRadius: 13
                            enabled: clarificationCustomField.text.trim().length > 0 && !AquaMind.busy
                            colBackground: enabled ? AbyssStyle.accent : root.colBoxElevated
                            colBackgroundHover: Qt.lighter(AbyssStyle.accent, 1.08)
                            onClicked: {
                                const val = clarificationCustomField.text.trim();
                                if (val.length > 0) {
                                    clarificationCustomField.text = "";
                                    AquaMind.submitClarificationCustom(val);
                                }
                            }
                            StyledToolTip {
                                extraVisibleCondition: clarificationCustomSubmitBtn.buttonHovered
                                text: "Send custom idea"
                            }
                            contentItem: MaterialSymbol {
                                anchors.centerIn: parent
                                text: "arrow_upward"
                                iconSize: 15
                                color: clarificationCustomSubmitBtn.enabled ? Appearance.colors.colOnPrimary : Appearance.colors.colSubtext
                            }
                        }
                    }
                }
            }

            // Interactive Slash Command Menu (Antigravity / Claude Desktop / ChatGPT style)
            Rectangle {
                id: slashCommandPopup
                objectName: "aquaSlashCommandMenu"
                visible: root.slashMenuOpen
                x: 0
                y: (profileBox.visible ? profileBox.height + controlsColumn.spacing : 0) + (clarificationCard.visible ? clarificationCard.height + controlsColumn.spacing : 0)
                width: content.width
                height: implicitHeight
                readonly property real maxSlashPopupHeight: Math.max(96, content.height - (thinkingCard.visible ? thinkingCard.implicitHeight + content.spacing : 0) - (profileBox.visible ? profileBox.implicitHeight + controlsColumn.spacing : 0) - (clarificationCard.visible ? clarificationCard.implicitHeight + controlsColumn.spacing : 0) - (toastBanner.visible ? toastBanner.implicitHeight + controlsColumn.spacing : 0) - composer.implicitHeight - controlsColumn.spacing - 8)
                implicitHeight: Math.min(182, maxSlashPopupHeight, 26 + Math.min(5, Math.max(1, root.filteredSlashCommands.length)) * 30 + 8)
                radius: Math.max(10, Math.min(14, root.edgeRadius - 6))
                color: Qt.rgba(Appearance.colors.colLayer1.r, Appearance.colors.colLayer1.g, Appearance.colors.colLayer1.b, 0.96)
                border.width: 1
                border.color: Qt.alpha(AbyssStyle.accent, 0.34)
                clip: true
                z: 30

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 6
                    spacing: 4

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 16
                        spacing: 5
                        MaterialSymbol {
                            text: "terminal"
                            iconSize: 13
                            color: AbyssStyle.accent
                        }
                        StyledText {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            text: root.slashQuery.length > 0 ? ("Matching /" + root.slashQuery + " (" + root.filteredSlashCommands.length + ")") : ("Slash Commands & Learned Skills (" + root.filteredSlashCommands.length + ")")
                            font.pixelSize: Appearance.font.pixelSize.smallest - 1
                            font.weight: Font.DemiBold
                            color: Appearance.colors.colSubtext
                            elide: Text.ElideRight
                        }
                        StyledText {
                            text: "↑↓ · Tab · Enter"
                            font.pixelSize: Appearance.font.pixelSize.smallest - 2
                            color: Appearance.colors.colSubtext
                        }
                    }

                    ListView {
                        id: slashMenuList
                        objectName: "aquaSlashCommandList"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        spacing: 2
                        model: root.filteredSlashCommands
                        boundsBehavior: Flickable.StopAtBounds

                        delegate: Rectangle {
                            id: slashItemRow
                            required property var modelData
                            required property int index
                            objectName: "aquaSlashCmd-" + String(modelData.name)
                            width: slashMenuList.width
                            height: 28
                            radius: 7
                            readonly property bool isCurrent: index === root.slashSelectedIndex
                            color: isCurrent ? Qt.alpha(AbyssStyle.accent, 0.22) : (slashItemMouse.containsMouse ? Qt.alpha(AbyssStyle.accent, 0.12) : "transparent")
                            border.width: isCurrent ? 1 : 0
                            border.color: isCurrent ? Qt.alpha(AbyssStyle.accent, 0.42) : "transparent"

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 7
                                anchors.rightMargin: 7
                                spacing: 6

                                MaterialSymbol {
                                    text: String(slashItemRow.modelData.icon ?? "terminal")
                                    iconSize: 15
                                    color: slashItemRow.isCurrent ? AbyssStyle.accent : Appearance.colors.colPrimary
                                }

                                StyledText {
                                    text: String(slashItemRow.modelData.cmd)
                                    font.pixelSize: Appearance.font.pixelSize.smallest
                                    font.weight: Font.DemiBold
                                    color: AbyssStyle.textColor
                                }

                                StyledText {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    text: String(slashItemRow.modelData.desc ?? "")
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                    color: Appearance.colors.colSubtext
                                    elide: Text.ElideRight
                                }

                                Rectangle {
                                    Layout.preferredWidth: implicitWidth
                                    Layout.preferredHeight: 16
                                    implicitWidth: catBadgeText.implicitWidth + 8
                                    implicitHeight: 16
                                    radius: 8
                                    color: Qt.alpha(AbyssStyle.accent, 0.12)
                                    StyledText {
                                        id: catBadgeText
                                        anchors.centerIn: parent
                                        text: String(slashItemRow.modelData.category ?? "Agent")
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                        color: AbyssStyle.accent
                                    }
                                }
                            }

                            MouseArea {
                                id: slashItemMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onEntered: root.slashSelectedIndex = slashItemRow.index
                                onClicked: root.selectSlashCommand(slashItemRow.modelData, true)
                            }
                        }
                    }
                }
            }

            Rectangle {
                id: toastBanner
                objectName: "aquaChatToastBanner"
                visible: root.editing && !root.voiceStageActive && String(AquaMind.statusBannerMessage ?? "").trim().length > 0
                x: 0
                y: (profileBox.visible ? profileBox.height + controlsColumn.spacing : 0) + (clarificationCard.visible ? clarificationCard.height + controlsColumn.spacing : 0) + (slashCommandPopup.visible ? slashCommandPopup.height + controlsColumn.spacing : 0)
                width: content.width
                height: visible ? implicitHeight : 0
                implicitHeight: toastBannerRow.implicitHeight + 10
                radius: Math.max(9, Math.min(12, root.edgeRadius - 6))
                readonly property bool isError: AquaMind.statusBannerKind === "error"
                readonly property bool isWarning: AquaMind.statusBannerKind === "warning"
                readonly property bool needsSettingsShortcut: /\b(?:model|provider|stt|whisper|endpoint|local-only|settings|lm\s*studio|guardrail|memory|quant|http\s*4\d\d|api\s*key|auth|unauthorized)\b/i.test(String(AquaMind.statusBannerMessage ?? ""))
                color: isError
                    ? Qt.alpha(Appearance.colors.colError, 0.16)
                    : (isWarning ? Qt.alpha(AbyssStyle.accent, 0.15) : root.colBoxLayer)
                border.width: 1
                border.color: isError
                    ? Qt.alpha(Appearance.colors.colError, 0.45)
                    : (isWarning ? Qt.alpha(AbyssStyle.accent, 0.42) : Qt.alpha(AbyssStyle.accent, 0.25))
                Timer {
                    id: toastAutoDismissTimer
                    interval: toastBanner.isError ? 12000 : 4500
                    repeat: false
                    onTriggered: AquaMind.dismissStatusBanner()
                }
                Connections {
                    target: AquaMind
                    function onStatusBannerMessageChanged(): void {
                        if (String(AquaMind.statusBannerMessage ?? "").trim().length > 0)
                            toastAutoDismissTimer.restart();
                        else
                            toastAutoDismissTimer.stop();
                    }
                }
                RowLayout {
                    id: toastBannerRow
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.leftMargin: 8
                    anchors.rightMargin: 6
                    spacing: 6
                    MaterialSymbol {
                        text: toastBanner.isError ? "error_outline" : (toastBanner.isWarning ? "warning_amber" : "info")
                        iconSize: 15
                        textRenderType: Text.CurveRendering
                        color: toastBanner.isError ? Appearance.colors.colError : AbyssStyle.accent
                    }
                    StyledText {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: String(AquaMind.statusBannerMessage ?? "")
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        maximumLineCount: toastBanner.isError ? 3 : 2
                        elide: Text.ElideRight
                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                        color: AbyssStyle.textColor
                    }
                    RippleButton {
                        id: toastSettingsBtn
                        objectName: "aquaToastSettingsBtn"
                        visible: toastBanner.needsSettingsShortcut
                        Layout.preferredWidth: toastSettingsLbl.implicitWidth + 12
                        Layout.preferredHeight: 20
                        implicitWidth: Layout.preferredWidth
                        implicitHeight: 20
                        buttonRadius: 10
                        colBackground: Qt.alpha(AbyssStyle.accent, 0.18)
                        colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.30)
                        onClicked: {
                            AquaMind.dismissStatusBanner();
                            if (typeof GlobalStates !== "undefined" && typeof GlobalStates.openSettingsPage === "function" && typeof SettingsPageRegistry !== "undefined" && Array.isArray(SettingsPageRegistry.pages)) {
                                const idx = SettingsPageRegistry.pages.findIndex(p => p && p.key === "companion");
                                if (idx >= 0) {
                                    GlobalStates.openSettingsPage(idx);
                                    return;
                                }
                            }
                            if (AquaMind.liveModelAutoDetectAllowed)
                                Quickshell.execDetached([Quickshell.shellPath("scripts/alis"), "settings-window"]);
                        }
                        contentItem: StyledText {
                            id: toastSettingsLbl
                            anchors.fill: parent
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            text: "Settings"
                            font.pixelSize: Appearance.font.pixelSize.smallest - 2
                            font.weight: Font.DemiBold
                            color: AbyssStyle.accent
                        }
                    }
                    RippleButton {
                        id: toastDismissBtn
                        objectName: "aquaToastDismissBtn"
                        Layout.preferredWidth: 20
                        Layout.preferredHeight: 20
                        implicitWidth: 20
                        implicitHeight: 20
                        buttonRadius: 10
                        colBackground: "transparent"
                        colBackgroundHover: root.colBoxHover
                        onClicked: AquaMind.dismissStatusBanner()
                        contentItem: Item {
                            MaterialSymbol {
                                anchors.centerIn: parent
                                text: "close"
                                iconSize: 13
                                textRenderType: Text.CurveRendering
                                color: Appearance.colors.colSubtext
                            }
                        }
                    }
                }
            }

            Rectangle {
                id: crashRecoveryBanner
                objectName: "aquaCrashRecoveryBanner"
                visible: root.editing && !root.voiceStageActive && AquaMind.crashRecoveryVisible === true
                x: 0
                y: (profileBox.visible ? profileBox.height + controlsColumn.spacing : 0) + (clarificationCard.visible ? clarificationCard.height + controlsColumn.spacing : 0) + (slashCommandPopup.visible ? slashCommandPopup.height + controlsColumn.spacing : 0) + (toastBanner.visible ? toastBanner.height + controlsColumn.spacing : 0)
                width: content.width
                height: visible ? implicitHeight : 0
                Layout.fillWidth: true
                Layout.preferredHeight: visible ? implicitHeight : 0
                implicitHeight: crashRow.implicitHeight + 10
                radius: Math.max(9, Math.min(12, root.edgeRadius - 6))
                color: Qt.alpha(Appearance.colors.colError, 0.14)
                border.width: 1
                border.color: Qt.alpha(Appearance.colors.colError, 0.36)
                clip: true

                RowLayout {
                    id: crashRow
                    anchors.fill: parent
                    anchors.leftMargin: 8
                    anchors.rightMargin: 6
                    anchors.topMargin: 5
                    anchors.bottomMargin: 5
                    spacing: 5

                    MaterialSymbol {
                        text: "healing"
                        iconSize: 15
                        textRenderType: Text.CurveRendering
                        color: Appearance.colors.colError
                    }
                    StyledText {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: String(AquaMind.crashRecoveryMessage || "Companion turn failed.")
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                        color: AbyssStyle.textColor
                    }
                    RippleButton {
                        objectName: "aquaCrashRetryBtn"
                        Layout.preferredWidth: retryLbl.implicitWidth + 10
                        Layout.preferredHeight: 20
                        implicitHeight: 20
                        buttonRadius: 10
                        colBackground: Qt.alpha(AbyssStyle.accent, 0.22)
                        colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.34)
                        onClicked: AquaMind.retryLastTurn()
                        contentItem: StyledText {
                            id: retryLbl
                            anchors.fill: parent
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            text: "Retry"
                            font.pixelSize: Appearance.font.pixelSize.smallest - 2
                            font.weight: Font.DemiBold
                            color: AbyssStyle.accent
                        }
                    }
                    RippleButton {
                        objectName: "aquaCrashLocalBtn"
                        visible: !AquaMind.localOnly
                        Layout.preferredWidth: localBtnLbl.implicitWidth + 10
                        Layout.preferredHeight: 20
                        implicitHeight: 20
                        buttonRadius: 10
                        colBackground: root.colBoxLayer
                        colBackgroundHover: root.colBoxHover
                        onClicked: AquaMind.switchToLocalFallbackAndRetry()
                        contentItem: StyledText {
                            id: localBtnLbl
                            anchors.fill: parent
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            text: "Local"
                            font.pixelSize: Appearance.font.pixelSize.smallest - 2
                            color: AbyssStyle.textColor
                        }
                    }
                    RippleButton {
                        objectName: "aquaCrashDiagBtn"
                        Layout.preferredWidth: diagBtnLbl.implicitWidth + 10
                        Layout.preferredHeight: 20
                        implicitHeight: 20
                        buttonRadius: 10
                        enabled: !AquaMind.crashDiagnoseBusy
                        colBackground: root.colBoxLayer
                        colBackgroundHover: root.colBoxHover
                        onClicked: AquaMind.runAlisLogsDiagnose()
                        contentItem: StyledText {
                            id: diagBtnLbl
                            anchors.fill: parent
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            text: AquaMind.crashDiagnoseBusy ? "…" : "Diagnose"
                            font.pixelSize: Appearance.font.pixelSize.smallest - 2
                            color: AbyssStyle.textColor
                        }
                    }
                    RippleButton {
                        objectName: "aquaCrashDismissBtn"
                        Layout.preferredWidth: 20
                        Layout.preferredHeight: 20
                        implicitWidth: 20
                        implicitHeight: 20
                        buttonRadius: 10
                        colBackground: "transparent"
                        colBackgroundHover: root.colBoxHover
                        onClicked: AquaMind.dismissCrashRecovery()
                        contentItem: Item {
                            MaterialSymbol {
                                anchors.centerIn: parent
                                text: "close"
                                iconSize: 13
                                textRenderType: Text.CurveRendering
                                color: Appearance.colors.colSubtext
                            }
                        }
                    }
                }
            }

            Rectangle {
                id: composer
                objectName: "aquaChatComposer"
                visible: root.editing
                x: 0
                y: (profileBox.visible ? profileBox.height + controlsColumn.spacing : 0) + (clarificationCard.visible ? clarificationCard.height + controlsColumn.spacing : 0) + (slashCommandPopup.visible ? slashCommandPopup.height + controlsColumn.spacing : 0) + (toastBanner.visible ? toastBanner.height + controlsColumn.spacing : 0) + (crashRecoveryBanner.visible ? crashRecoveryBanner.height + controlsColumn.spacing : 0)
                width: content.width
                height: implicitHeight
                Layout.fillWidth: true
                Layout.preferredHeight: implicitHeight
                implicitHeight: composerContent.height + 10
                radius: Math.max(12, Math.min(18, root.edgeRadius - 4))
                color: root.voiceStageActive ? ColorUtils.transparentize(ColorUtils.mix(root.voiceLayer1Color, root.voiceContainerColor, 0.78), 0.08) : root.colBoxLayer
                border.width: 1
                border.color: (chatImageDropArea.containsDrag || chatBodyDropArea.containsDrag) ? AbyssStyle.accent : (root.voiceStageActive ? ColorUtils.transparentize(root.voiceAccentColor, 0.45) : (root.slashMenuOpen ? Qt.alpha(AbyssStyle.accent, 0.35) : Qt.alpha(AbyssStyle.textColor, .09)))
                Behavior on color {
                    enabled: Appearance.animationsEnabled
                    ColorAnimation {
                        duration: 160
                        easing.type: Easing.OutCubic
                    }
                }
                Behavior on border.color {
                    enabled: Appearance.animationsEnabled
                    ColorAnimation {
                        duration: 160
                        easing.type: Easing.OutCubic
                    }
                }
                DropArea {
                    id: chatImageDropArea
                    objectName: "aquaChatDropArea"
                    anchors.fill: parent
                    onEntered: drag => {
                        drag.accepted = false;
                        if (root._acceptsFileDrag(drag))
                            drag.accept(Qt.CopyAction);
                    }
                    onPositionChanged: drag => {
                        drag.accepted = false;
                        if (root._acceptsFileDrag(drag))
                            drag.accept(Qt.CopyAction);
                    }
                    onDropped: drop => {
                        drop.accepted = false;
                        root._attachDroppedEventToChat(drop);
                    }
                }
                Item {
                    id: composerContent
                    x: 6
                    y: 4
                    width: Math.max(0, parent.width - 12)
                    readonly property real imgPreviewOffset: (!root.voiceStageActive && attachedImagesStrip.visible) ? (attachedImagesStrip.height + 4) : 0
                    readonly property real filePreviewOffset: (!root.voiceStageActive && attachedFilesStrip.visible) ? (attachedFilesStrip.height + 4) : 0
                    readonly property real previewOffset: imgPreviewOffset + filePreviewOffset
                    readonly property real activeInputHeight: AquaMind.pendingSudoPassword ? sudoPasswordField.height : messageInputFlickable.height
                    readonly property real standardTextInputStageHeight: 40 + 2 + composerRow.height
                    height: root.voiceStageActive ? voiceStage.height : (previewOffset + activeInputHeight + 2 + composerRow.height)
                    implicitHeight: height
                    Item {
                        id: attachedImagesStrip
                        objectName: "aquaChatImagePreviewRow"
                        visible: !root.voiceStageActive && Array.isArray(AquaMind.attachedImages) && AquaMind.attachedImages.length > 0
                        x: 0
                        y: 0
                        width: parent.width
                        height: visible ? 34 : 0
                        Row {
                            anchors.fill: parent
                            spacing: 6
                            Repeater {
                                model: AquaMind.attachedImages
                                delegate: Rectangle {
                                    id: imgChip
                                    required property var modelData
                                    required property int index
                                    objectName: "aquaAttachedImageCard-" + index
                                    width: Math.min(126, Math.max(76, imgNameText.implicitWidth + 54))
                                    height: 32
                                    radius: 8
                                    color: Qt.alpha(AbyssStyle.accent, 0.12)
                                    border.width: 1
                                    border.color: Qt.alpha(AbyssStyle.accent, 0.28)
                                    Rectangle {
                                        x: 4
                                        y: 4
                                        width: 24
                                        height: 24
                                        radius: 5
                                        clip: true
                                        color: root.colBoxElevated
                                        Image {
                                            anchors.fill: parent
                                            fillMode: Image.PreserveAspectCrop
                                            asynchronous: true
                                            sourceSize: Qt.size(48, 48)
                                            source: String(imgChip.modelData?.url ?? "")
                                        }
                                    }
                                    StyledText {
                                        id: imgNameText
                                        objectName: "aquaAttachedImageName-" + imgChip.index
                                        x: 32
                                        y: 0
                                        width: Math.max(20, imgChip.width - 54)
                                        height: parent.height
                                        text: String(imgChip.modelData?.name ?? "image.png")
                                        verticalAlignment: Text.AlignVCenter
                                        elide: Text.ElideMiddle
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                        color: AbyssStyle.textColor
                                    }
                                    RippleButton {
                                        id: removeImgBtn
                                        objectName: "aquaAttachedImageRemove-" + imgChip.index
                                        x: imgChip.width - 20
                                        y: 7
                                        width: 18
                                        height: 18
                                        implicitWidth: 18
                                        implicitHeight: 18
                                        buttonRadius: 9
                                        colBackground: root.colBoxElevated
                                        colBackgroundHover: Qt.alpha(Appearance.colors.colError, 0.24)
                                        onClicked: AquaMind.removeAttachedImage(imgChip.index)
                                        contentItem: Item {
                                            MaterialSymbol {
                                                anchors.centerIn: parent
                                                text: "close"
                                                iconSize: 12
                                                color: AbyssStyle.textColor
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                    Item {
                        id: attachedFilesStrip
                        objectName: "aquaChatFilePreviewRow"
                        visible: !root.voiceStageActive && Array.isArray(AquaMind.attachedFiles) && AquaMind.attachedFiles.length > 0
                        x: 0
                        y: composerContent.imgPreviewOffset
                        width: parent.width
                        height: visible ? 28 : 0
                        Row {
                            anchors.fill: parent
                            spacing: 6
                            Repeater {
                                model: AquaMind.attachedFiles
                                delegate: Rectangle {
                                    id: fileChip
                                    required property var modelData
                                    required property int index
                                    objectName: "aquaAttachedFileCard-" + index
                                    width: Math.min(136, Math.max(76, fileNameText.implicitWidth + 46))
                                    height: 26
                                    radius: 7
                                    color: Qt.alpha(AbyssStyle.accent, 0.12)
                                    border.width: 1
                                    border.color: Qt.alpha(AbyssStyle.accent, 0.28)
                                    MaterialSymbol {
                                        x: 6
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: "description"
                                        iconSize: 14
                                        color: AbyssStyle.accent
                                    }
                                    StyledText {
                                        id: fileNameText
                                        objectName: "aquaAttachedFileName-" + fileChip.index
                                        x: 24
                                        y: 0
                                        width: Math.max(20, fileChip.width - 44)
                                        height: parent.height
                                        text: String(fileChip.modelData?.name ?? "file.txt")
                                        verticalAlignment: Text.AlignVCenter
                                        elide: Text.ElideMiddle
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                        color: AbyssStyle.textColor
                                    }
                                    RippleButton {
                                        id: removeFileBtn
                                        objectName: "aquaAttachedFileRemove-" + fileChip.index
                                        x: fileChip.width - 20
                                        y: 4
                                        width: 18
                                        height: 18
                                        implicitWidth: 18
                                        implicitHeight: 18
                                        buttonRadius: 9
                                        colBackground: root.colBoxElevated
                                        colBackgroundHover: Qt.alpha(Appearance.colors.colError, 0.24)
                                        onClicked: AquaMind.removeAttachedFile(fileChip.index)
                                        contentItem: Item {
                                            MaterialSymbol {
                                                anchors.centerIn: parent
                                                text: "close"
                                                iconSize: 12
                                                color: AbyssStyle.textColor
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                    Flickable {
                        id: messageInputFlickable
                        visible: !root.voiceStageActive && !AquaMind.pendingSudoPassword
                        x: 0
                        y: composerContent.previewOffset
                        width: parent.width
                        height: visible ? Math.min(124, Math.max(40, message.implicitHeight)) : 0
                        contentWidth: width
                        contentHeight: Math.max(height, message.implicitHeight)
                        clip: true
                        boundsBehavior: Flickable.StopAtBounds
                        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AlwaysOff; visible: false; width: 0 }

                        TextArea {
                            id: message
                            objectName: "aquaChatInput"
                            signal accepted()
                            property int maximumLength: 8000
                            visible: !root.voiceStageActive && !AquaMind.pendingSudoPassword
                            width: messageInputFlickable.width
                            height: Math.max(messageInputFlickable.height, implicitHeight)
                            wrapMode: TextEdit.Wrap
                            selectByMouse: true
                            color: AbyssStyle.textColor
                            selectionColor: Qt.alpha(AbyssStyle.accent, 0.32)
                            selectedTextColor: AbyssStyle.textColor
                            placeholderTextColor: Appearance.colors.colSubtext
                            font.family: Appearance.font.family.main
                            font.pixelSize: Appearance.font.pixelSize.small
                            leftPadding: 8
                            rightPadding: 8
                            topPadding: 8
                            bottomPadding: 8
                            placeholderText: root.editing ? (AquaMind.voiceErrorNotice.length > 0 ? AquaMind.voiceErrorNotice : "Ask Companion or type / for commands...") : AquaMind.voiceErrorNotice
                            Accessible.name: "Message"
                            background: null
                            onCursorRectangleChanged: {
                                if (cursorRectangle.y < messageInputFlickable.contentY) {
                                    messageInputFlickable.contentY = Math.max(0, cursorRectangle.y);
                                } else if (cursorRectangle.y + cursorRectangle.height > messageInputFlickable.contentY + messageInputFlickable.height) {
                                    messageInputFlickable.contentY = Math.min(
                                        Math.max(0, messageInputFlickable.contentHeight - messageInputFlickable.height),
                                        cursorRectangle.y + cursorRectangle.height - messageInputFlickable.height + 4
                                    );
                                }
                            }
                            onActiveFocusChanged: if (activeFocus)
                                root.wantsKeyboardFocus = true
                            TapHandler {
                                onPressedChanged: if (pressed) {
                                    root.wantsKeyboardFocus = true;
                                    if (!message.activeFocus)
                                        Qt.callLater(() => {
                                            if (root.editing && !root.voiceStageActive && message.visible && message.enabled)
                                                message.forceActiveFocus();
                                        });
                                }
                            }
                            onTextChanged: {
                                if (text.length > message.maximumLength) {
                                    const keepCur = Math.min(cursorPosition, message.maximumLength);
                                    text = text.slice(0, message.maximumLength);
                                    cursorPosition = keepCur;
                                    return;
                                }
                                if (text.trim().length === 0 && AquaMind.pendingVoiceInputTurn) {
                                    AquaMind.pendingVoiceInputTurn = false;
                                }
                                if (text.length > 0 && AquaMind.voiceErrorNotice.length > 0) {
                                    AquaMind.voiceErrorNotice = "";
                                }
                                if (text.startsWith("/")) {
                                    if (!/^\/[^\s]*\s/.test(text)) {
                                        root.slashMenuDismissed = false;
                                    }
                                    root.slashSelectedIndex = 0;
                                } else {
                                    root.slashMenuDismissed = false;
                                    root.slashSelectedIndex = 0;
                                }
                            }
                            onAccepted: {
                                if (root.slashMenuOpen && root.filteredSlashCommands.length > 0) {
                                    const idx = Math.max(0, Math.min(root.filteredSlashCommands.length - 1, root.slashSelectedIndex));
                                    const chosen = root.filteredSlashCommands[idx];
                                    if (chosen && (chosen.needsArgs || root.slashRawInput.trim().toLowerCase() !== chosen.cmd)) {
                                        root.selectSlashCommand(chosen, !chosen.needsArgs);
                                        return;
                                    }
                                }
                                root.submit();
                            }
                            Keys.onDownPressed: event => {
                                if (root.slashMenuOpen && root.filteredSlashCommands.length > 0) {
                                    event.accepted = true;
                                    root.slashSelectedIndex = (root.slashSelectedIndex + 1) % root.filteredSlashCommands.length;
                                    slashMenuList.positionViewAtIndex(root.slashSelectedIndex, ListView.Contain);
                                    return;
                                }
                                if (root.promptHistoryIndex >= 0 && root.userPromptHistory.length > 0 && (!message.text.includes("\n") || message.cursorPosition >= message.text.length)) {
                                    event.accepted = true;
                                    if (root.promptHistoryIndex < root.userPromptHistory.length - 1) {
                                        root.promptHistoryIndex += 1;
                                        message.text = String(root.userPromptHistory[root.promptHistoryIndex] ?? "");
                                    } else {
                                        root.promptHistoryIndex = -1;
                                        message.text = root.promptHistoryDraft;
                                    }
                                    message.cursorPosition = message.text.length;
                                }
                            }
                            Keys.onUpPressed: event => {
                                if (root.slashMenuOpen && root.filteredSlashCommands.length > 0) {
                                    event.accepted = true;
                                    root.slashSelectedIndex = (root.slashSelectedIndex - 1 + root.filteredSlashCommands.length) % root.filteredSlashCommands.length;
                                    slashMenuList.positionViewAtIndex(root.slashSelectedIndex, ListView.Contain);
                                    return;
                                }
                                if (root.userPromptHistory.length > 0 && (!message.text.includes("\n") || message.cursorPosition === 0 || root.promptHistoryIndex >= 0)) {
                                    event.accepted = true;
                                    if (root.promptHistoryIndex < 0) {
                                        root.promptHistoryDraft = message.text;
                                        root.promptHistoryIndex = root.userPromptHistory.length - 1;
                                    } else if (root.promptHistoryIndex > 0) {
                                        root.promptHistoryIndex -= 1;
                                    }
                                    message.text = String(root.userPromptHistory[root.promptHistoryIndex] ?? "");
                                    message.cursorPosition = message.text.length;
                                }
                            }
                            Keys.onTabPressed: event => {
                                if (root.slashMenuOpen && root.filteredSlashCommands.length > 0) {
                                    event.accepted = true;
                                    const idx = Math.max(0, Math.min(root.filteredSlashCommands.length - 1, root.slashSelectedIndex));
                                    root.selectSlashCommand(root.filteredSlashCommands[idx], false);
                                }
                            }
                            Keys.onReturnPressed: event => {
                                if (event.modifiers & Qt.ShiftModifier) {
                                    const pos = Math.max(0, message.cursorPosition);
                                    message.text = message.text.slice(0, pos) + "\n" + message.text.slice(pos);
                                    message.cursorPosition = pos + 1;
                                    event.accepted = true;
                                    return;
                                }
                                event.accepted = true;
                                message.accepted();
                            }
                            Keys.onEnterPressed: event => {
                                if (event.modifiers & Qt.ShiftModifier) {
                                    const pos = Math.max(0, message.cursorPosition);
                                    message.text = message.text.slice(0, pos) + "\n" + message.text.slice(pos);
                                    message.cursorPosition = pos + 1;
                                    event.accepted = true;
                                    return;
                                }
                                event.accepted = true;
                                message.accepted();
                            }
                            Keys.onPressed: event => {
                                if (root.handleChatboxShortcut(event))
                                    return;
                                if ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_C && String(message.selectedText ?? "").length === 0 && root.copyActiveSelection()) {
                                    event.accepted = true;
                                    return;
                                }
                                if (event.key === Qt.Key_PageUp) {
                                    if (root.scrollByPage(-1))
                                        event.accepted = true;
                                    return;
                                }
                                if (event.key === Qt.Key_PageDown) {
                                    if (root.scrollByPage(1))
                                        event.accepted = true;
                                    return;
                                }
                                if ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_V) {
                                    let clipVal = "";
                                    try {
                                        if (typeof Quickshell !== "undefined" && Quickshell && "clipboardText" in Quickshell)
                                            clipVal = String(Quickshell.clipboardText ?? "").trim();
                                    } catch (e) {}
                                    if (clipVal.length === 0) {
                                        if (AquaMind.tryPasteClipboardImage()) {
                                            event.accepted = true;
                                            return;
                                        }
                                    }
                                    const lines = clipVal.split(/\r?\n/).map(l => l.trim().replace(/^['"`]+|['"`]+$/g, "").trim()).filter(l => l.length > 0 && !l.startsWith("#"));
                                    if (lines.length > 0 && lines.length <= 4 && lines.every(l => /^(?:\/|~\/|file:\/\/).+\.(?:png|jpe?g|webp|gif|bmp|svg|pdf|docx|xlsx|csv|md|txt|json|py|js|ts|qml|rs)$/i.test(l))) {
                                        let attachedAny = false;
                                        for (const ln of lines) {
                                            if (AquaMind.attachFile(ln))
                                                attachedAny = true;
                                        }
                                        if (attachedAny) {
                                            event.accepted = true;
                                            return;
                                        }
                                    }
                                }
                                if (clarificationCard.visible && message.text.length === 0 && !(event.modifiers & (Qt.ControlModifier | Qt.AltModifier))) {
                                    const opts = Array.isArray(AquaMind.activeClarification?.options) ? AquaMind.activeClarification.options : [];
                                    const numIdx = event.key - Qt.Key_1;
                                    if (numIdx >= 0 && numIdx < Math.min(9, opts.length)) {
                                        AquaMind.selectClarificationOption(numIdx);
                                        event.accepted = true;
                                        return;
                                    }
                                }
                            }
                            Keys.onEscapePressed: event => {
                                if (root.handleEscape())
                                    event.accepted = true;
                            }
                        }
                    }
                    MaterialTextField {
                        id: sudoPasswordField
                        objectName: "aquaSudoPasswordInput"
                        visible: !root.voiceStageActive && AquaMind.pendingSudoPassword
                        x: 0
                        y: composerContent.previewOffset
                        width: parent.width
                        height: visible ? implicitHeight : 0
                        maximumLength: 512
                        enableSettingsSearch: false
                        echoMode: TextInput.Password
                        placeholderText: "Enter sudo password (or type 'cancel')..."
                        Accessible.name: "Sudo password"
                        background: Rectangle {
                            color: "transparent"
                            border.width: 0
                        }
                        onActiveFocusChanged: if (activeFocus)
                            root.wantsKeyboardFocus = true
                        onTextChanged: {
                            if (AquaMind.pendingSudoPassword && message.text !== text)
                                message.text = text;
                        }
                        onAccepted: root.submit()
                        Keys.onEscapePressed: event => {
                            if (root.handleEscape())
                                event.accepted = true;
                        }
                    }
                    Item {
                        id: composerRow
                        objectName: "aquaChatComposerRow"
                        visible: !root.voiceStageActive
                        x: 0
                        y: (AquaMind.pendingSudoPassword ? (sudoPasswordField.y + sudoPasswordField.height) : (messageInputFlickable.y + messageInputFlickable.height)) + 2
                        width: parent.width
                        height: 32
                        property real spacing: 6
                        RippleButton {
                            id: attachImageBtn
                            objectName: "aquaChatAttachImage"
                            x: 0
                            y: Math.round((composerRow.height - height) / 2)
                            width: 30
                            height: 30
                            implicitWidth: 30
                            implicitHeight: 30
                            enabled: !AquaMind.busy
                            buttonRadius: 15
                            colBackground: (AquaMind.attachedImages.length > 0 || AquaMind.attachedFiles.length > 0) ? Qt.alpha(AbyssStyle.accent, 0.20) : root.colBoxElevated
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.24)
                            onClicked: AquaMind.pickAndAttachFile()
                            StyledToolTip {
                                extraVisibleCondition: attachImageBtn.buttonHovered
                                text: "Attach image or file (PNG, JPG, PDF, DOCX, XLSX, CSV, Code, Text)"
                            }
                            contentItem: Item {
                                MaterialSymbol {
                                    anchors.centerIn: parent
                                    text: "attach_file"
                                    iconSize: 16
                                    color: (AquaMind.attachedImages.length > 0 || AquaMind.attachedFiles.length > 0) ? AbyssStyle.accent : Appearance.colors.colPrimary
                                }
                            }
                        }
                        RippleButton {
                            id: modelSelectorBtn
                            objectName: "aquaModelSelector"
                            x: attachImageBtn.width + composerRow.spacing
                            y: Math.round((composerRow.height - height) / 2)
                            width: 30
                            height: 30
                            implicitWidth: 30
                            implicitHeight: 30
                            enabled: !AquaMind.busy && AquaMind.selectableModels.length > 0
                            toggled: root.profileStage === 2
                            buttonRadius: 15
                            colBackground: root.profileStage === 2 ? Qt.alpha(AbyssStyle.accent, 0.22) : root.colBoxElevated
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.24)
                            colBackgroundToggled: Qt.alpha(AbyssStyle.accent, 0.22)
                            colBackgroundToggledHover: Qt.alpha(AbyssStyle.accent, 0.30)
                            onClicked: {
                                if (root.profileStage === 2) {
                                    root.profileStage = 0;
                                    Qt.callLater(() => {
                                        if (!root._destroyed && root.editing && message)
                                            message.forceActiveFocus();
                                    });
                                } else {
                                    if (AquaMind.liveModelAutoDetectAllowed)
                                        AquaMind.refreshAvailableModels(false);
                                    root.profileStage = 2;
                                }
                            }
                            Keys.onEscapePressed: event => {
                                if (root.profileStage !== 0) {
                                    event.accepted = true;
                                    root.profileStage = 0;
                                    Qt.callLater(() => {
                                        if (!root._destroyed && root.editing && !root.voiceStageActive)
                                            root.focusPrimaryInput();
                                    });
                                } else if (root.handleEscape()) {
                                    event.accepted = true;
                                }
                            }
                            StyledToolTip {
                                objectName: "aquaModelSelectorToolTip"
                                extraVisibleCondition: modelSelectorBtn.buttonHovered && root.profileStage !== 2
                                text: AquaMind.compactModelTooltipLabel
                            }
                            contentItem: Item {
                                MaterialSymbol {
                                    anchors.centerIn: parent
                                    text: "smart_toy"
                                    iconSize: 16
                                    color: root.profileStage === 2 ? AbyssStyle.accent : Appearance.colors.colPrimary
                                }
                            }
                        }
                        RippleButton {
                            id: effortSelectorBtn
                            objectName: "aquaModelEffort"
                            visible: AquaMind.thinkingSupported
                            TextMetrics {
                                id: effortTextMetrics
                                font: effortLabel.font
                                text: AquaMind.thinkingEffortShortLabel
                            }
                            readonly property real targetWidth: Math.max(54, Math.min(82, Math.ceil(effortTextMetrics.advanceWidth) + 32))
                            x: modelSelectorBtn.x + modelSelectorBtn.width + composerRow.spacing
                            y: Math.round((composerRow.height - height) / 2)
                            width: targetWidth
                            height: 30
                            implicitWidth: targetWidth
                            implicitHeight: 30
                            enabled: !AquaMind.busy && AquaMind.thinkingSupported
                            toggled: root.profileStage === 1
                            buttonRadius: 15
                            colBackground: root.profileStage === 1 ? Qt.alpha(AbyssStyle.accent, 0.22) : root.colBoxElevated
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.24)
                            colBackgroundToggled: Qt.alpha(AbyssStyle.accent, 0.22)
                            colBackgroundToggledHover: Qt.alpha(AbyssStyle.accent, 0.30)
                            onClicked: {
                                if (root.profileStage === 1) {
                                    root.profileStage = 0;
                                    Qt.callLater(() => {
                                        if (!root._destroyed && root.editing && message)
                                            message.forceActiveFocus();
                                    });
                                } else {
                                    root.profileStage = 1;
                                }
                            }
                            Keys.onEscapePressed: event => {
                                if (root.profileStage !== 0) {
                                    event.accepted = true;
                                    root.profileStage = 0;
                                    Qt.callLater(() => {
                                        if (!root._destroyed && root.editing && !root.voiceStageActive)
                                            root.focusPrimaryInput();
                                    });
                                } else if (root.handleEscape()) {
                                    event.accepted = true;
                                }
                            }
                            contentItem: Item {
                                Row {
                                    id: effortBtnRow
                                    objectName: "aquaModelEffortRow"
                                    anchors.centerIn: parent
                                    spacing: 4
                                    MaterialSymbol {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: AquaMind.effectiveThinkingEffort === "instant" || AquaMind.effectiveThinkingEffort === "off" ? "bolt" : (AquaMind.effectiveThinkingEffort === "auto" || AquaMind.effectiveThinkingEffort === "xhigh" || AquaMind.effectiveThinkingEffort === "max") ? "auto_awesome" : "psychology"
                                        iconSize: 15
                                        color: root.profileStage === 1 ? AbyssStyle.accent : Appearance.colors.colPrimary
                                    }
                                    StyledText {
                                        id: effortLabel
                                        objectName: "aquaModelEffortLabel"
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: AquaMind.thinkingEffortShortLabel
                                        verticalAlignment: Text.AlignVCenter
                                        font.pixelSize: Appearance.font.pixelSize.smallest
                                        font.weight: Font.Medium
                                        color: root.profileStage === 1 ? AbyssStyle.accent : Appearance.colors.colOnLayer1
                                    }
                                }
                            }
                        }
                        RippleButton {
                            id: voiceBtn
                            objectName: "aquaChatVoiceButton"
                            x: Math.max(0, sendBtn.x - width - 6)
                            y: Math.round((composerRow.height - height) / 2)
                            width: 30
                            height: 30
                            implicitWidth: 30
                            implicitHeight: 30
                            enabled: !AquaMind.busy
                            toggled: root.voiceStageActive
                            buttonRadius: 15
                            colBackground: root.voiceStageActive ? ColorUtils.transparentize(root.voiceContainerColor, 0.15) : root.colBoxElevated
                            colBackgroundHover: Qt.alpha(AbyssStyle.accent, 0.24)
                            colBackgroundToggled: ColorUtils.transparentize(root.voiceContainerColor, 0.15)
                            colBackgroundToggledHover: Appearance.colors.colPrimaryContainerHover
                            onClicked: AquaMind.openVoiceMode(null, !root.embeddedMode)
                            Item {
                                objectName: "aquaVoiceMicButton"
                                anchors.fill: parent
                                visible: voiceBtn.visible
                                function clicked(): void {
                                    voiceBtn.clicked();
                                }
                            }
                            StyledToolTip {
                                extraVisibleCondition: voiceBtn.buttonHovered
                                text: "Voice"
                            }
                            contentItem: Item {
                                MaterialSymbol {
                                    anchors.centerIn: parent
                                    text: root.voiceStageActive ? "graphic_eq" : "mic"
                                    iconSize: 16
                                    color: root.voiceStageActive ? root.voiceAccentColor : Appearance.colors.colPrimary
                                }
                            }
                        }
                        RippleButton {
                            id: sendBtn
                            objectName: "aquaChatSend"
                            x: Math.max(0, composerRow.width - width)
                            y: Math.round((composerRow.height - height) / 2)
                            width: 30
                            height: 30
                            implicitWidth: 30
                            implicitHeight: 30
                            enabled: (!AquaMind.busy || AquaMind.canInterruptWithPrompt(message.text)) && (message.text.trim().length > 0 || AquaMind.attachedImages.length > 0 || AquaMind.attachedFiles.length > 0)
                            buttonRadius: 15
                            onClicked: root.submit()
                            contentItem: Item {
                                MaterialSymbol {
                                    anchors.centerIn: parent
                                    text: "arrow_upward"
                                    iconSize: 18
                                    color: Appearance.colors.colPrimary
                                }
                            }
                        }
                    }

                    // -----------------------------------------------------------------
                    // VOICE INPUT STAGE (replaces text input & toolbar row)
                    // -----------------------------------------------------------------
                    Item {
                        id: voiceStage
                        objectName: "aquaVoiceStage"
                        visible: root.voiceStageActive
                        x: 0
                        y: 0
                        width: parent.width
                        height: visible ? composerContent.standardTextInputStageHeight : 0
                        implicitHeight: height
                        clip: true
                        readonly property color voiceAccentColor: root.voiceAccentColor
                        readonly property color voiceContainerColor: root.voiceContainerColor
                        readonly property color voiceOnAccentColor: root.voiceOnAccentColor
                        readonly property color voiceOnContainerColor: root.voiceOnContainerColor

                        // Solid-tonal Voice Stage Backdrop (no Gradient overlays)
                        Rectangle {
                            id: voiceStageBackdrop
                            objectName: "aquaVoiceStageBackdrop"
                            anchors.fill: parent
                            radius: Math.max(10, composer.radius - 4)
                            color: ColorUtils.transparentize(ColorUtils.mix(root.voiceLayer1Color, root.voiceContainerColor, 0.36), 0.14)
                        }

                        // Top Header Row: Status Badge + Live Elapsed Timer
                        Item {
                            id: voiceStageHeader
                            x: 4
                            y: 1
                            width: Math.max(0, parent.width - 8)
                            height: 17

                            Rectangle {
                                id: statusBadgePill
                                objectName: "aquaVoiceStatusPill"
                                x: 0
                                y: 0
                                height: 17
                                width: Math.max(44, Math.min(parent.width - timerBadgePill.width - 6, statusBadgeRow.implicitWidth + 12))
                                radius: 8.5
                                clip: true
                                color: AquaMind.voiceErrorNotice.length > 0 ? ColorUtils.transparentize(Appearance.colors.colErrorContainer ?? root.voiceContainerColor, 0.30) : ColorUtils.transparentize(root.voiceContainerColor, 0.35)
                                border.width: 1
                                border.color: AquaMind.voiceErrorNotice.length > 0 ? ColorUtils.transparentize(Appearance.colors.colError, 0.45) : ColorUtils.transparentize(root.voiceAccentColor, 0.55)
                                StyledToolTip {
                                    extraVisibleCondition: AquaMind.voiceErrorNotice.length > 0
                                    text: AquaMind.voiceErrorNotice
                                }

                                Row {
                                    id: statusBadgeRow
                                    x: 6
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: 5

                                    Rectangle {
                                        id: statusPulseDot
                                        objectName: "aquaVoiceStatusDot"
                                        width: 6
                                        height: 6
                                        radius: 3
                                        anchors.verticalCenter: parent.verticalCenter
                                        color: AquaMind.voiceErrorNotice.length > 0 ? Appearance.colors.colError : root.voiceAccentColor
                                        opacity: (root.hasVoiceAudioInput || AquaMind.voiceTranscribing) ? (0.55 + 0.45 * Math.abs(Math.sin(root.voiceWavePhase * 1.4))) : 0.78
                                    }

                                    StyledText {
                                        id: voiceStatusLabel
                                        objectName: "aquaVoiceStatusLabel"
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: Math.max(24, Math.min(220, voiceStageHeader.width - timerBadgePill.width - 30, implicitWidth))
                                        text: AquaMind.voiceTranscribing ? "Transcribing..." : (AquaMind.voiceErrorNotice.length > 0 ? (AquaMind.cloudSttBlockedByLocalOnly ? "Local-only (STT blocked)" : "STT unavailable") : "Listening")
                                        elide: Text.ElideRight
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                        font.weight: Font.DemiBold
                                        color: AquaMind.voiceErrorNotice.length > 0 ? Appearance.colors.colError : root.voiceOnContainerColor
                                    }
                                }
                            }

                            Rectangle {
                                id: timerBadgePill
                                objectName: "aquaVoiceTimerPill"
                                x: Math.max(0, parent.width - width)
                                y: 0
                                height: 17
                                width: timerBadgeRow.implicitWidth + 12
                                radius: 8.5
                                color: ColorUtils.transparentize(root.voiceLayer2Color, 0.15)
                                border.width: 1
                                border.color: ColorUtils.transparentize(Appearance.colors.colOutlineVariant, 0.45)

                                Row {
                                    id: timerBadgeRow
                                    anchors.centerIn: parent
                                    spacing: 3

                                    MaterialSymbol {
                                        id: timerBadgeIcon
                                        objectName: "aquaVoiceTimerIcon"
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: AquaMind.voiceTranscribing ? "auto_awesome" : "graphic_eq"
                                        iconSize: 11
                                        color: root.voiceAccentColor
                                    }

                                    StyledText {
                                        id: voiceTimerLabel
                                        objectName: "aquaVoiceTimerLabel"
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: root.formatVoiceTimer(AquaMind.voiceElapsedSeconds)
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 2
                                        font.family: Appearance.font.family.monospace
                                        font.weight: Font.DemiBold
                                        color: Appearance.colors.colOnLayer2
                                    }
                                }
                            }
                        }

                        // Center Visualizer Stage: Pulsing Voice Core Orb + 32-Bar Frequency Equalizer
                        Item {
                            id: voiceVisualizerStage
                            x: 4
                            y: 20
                            width: Math.max(0, parent.width - 8)
                            height: 26

                            Item {
                                id: voiceCoreOrb
                                objectName: "aquaVoiceCoreOrb"
                                x: 2
                                anchors.verticalCenter: parent.verticalCenter
                                width: 26
                                height: 26

                                // Outer sonar ring
                                Rectangle {
                                    id: orbOuterSonar
                                    objectName: "aquaVoiceOrbOuterSonar"
                                    anchors.centerIn: parent
                                    readonly property real pulseScale: (root.hasVoiceAudioInput || AquaMind.voiceTranscribing) ? (0.82 + 0.18 * (0.5 + 0.5 * Math.sin(root.voiceWavePhase * 1.35))) : 0.88
                                    width: Math.round(26 * pulseScale)
                                    height: width
                                    radius: width / 2
                                    color: ColorUtils.transparentize(root.voiceContainerColor, 0.55)
                                    border.width: 1
                                    border.color: ColorUtils.transparentize(root.voiceAccentColor, 0.58)
                                }

                                // Mid harmonic ring
                                Rectangle {
                                    id: orbMidRing
                                    objectName: "aquaVoiceOrbMidRing"
                                    anchors.centerIn: parent
                                    readonly property real midScale: (root.hasVoiceAudioInput || AquaMind.voiceTranscribing) ? (0.72 + 0.14 * (0.5 + 0.5 * Math.cos(root.voiceWavePhase * 2.1))) : 0.76
                                    width: Math.round(22 * midScale)
                                    height: width
                                    radius: width / 2
                                    color: ColorUtils.transparentize(root.voiceContainerColor, 0.30)
                                    border.width: 1
                                    border.color: ColorUtils.transparentize(root.voiceAccentColor, 0.35)
                                }

                                // Inner core orb
                                Rectangle {
                                    id: orbCoreCircle
                                    objectName: "aquaVoiceOrbCoreCircle"
                                    anchors.centerIn: parent
                                    width: 16
                                    height: 16
                                    radius: 8
                                    color: root.voiceAccentColor

                                    MaterialSymbol {
                                        id: orbCoreIcon
                                        objectName: "aquaVoiceOrbCoreIcon"
                                        anchors.centerIn: parent
                                        text: AquaMind.voiceTranscribing ? "auto_awesome" : "mic"
                                        iconSize: 11
                                        color: root.voiceOnAccentColor
                                    }
                                }
                            }

                            Item {
                                id: voiceWaveform
                                objectName: "aquaVoiceWaveform"
                                x: voiceCoreOrb.x + voiceCoreOrb.width + 8
                                y: 1
                                width: Math.max(80, parent.width - x - 2)
                                height: 24
                                clip: true
                                property int barCount: 32

                                // Subtle center axis hairline
                                Rectangle {
                                    x: 0
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: parent.width
                                    height: 1
                                    color: ColorUtils.transparentize(Appearance.colors.colOutlineVariant, 0.55)
                                }

                                Row {
                                    id: waveBarRow
                                    anchors.centerIn: parent
                                    spacing: Math.max(1.5, Math.min(4, (voiceWaveform.width - voiceWaveform.barCount * 2.5) / Math.max(1, voiceWaveform.barCount - 1)))

                                    Repeater {
                                        model: voiceWaveform.barCount
                                        delegate: Rectangle {
                                            id: waveBar
                                            required property int index
                                            objectName: "aquaVoiceWaveBar-" + index
                                            readonly property real barFraction: index / Math.max(1, voiceWaveform.barCount - 1)
                                            readonly property real targetBarHeight: root.voiceBarHeight(index, voiceWaveform.barCount, root.voiceWavePhase, AquaMind.voiceRecording, AquaMind.voiceTranscribing, root.activeVoiceLevel, AquaMind.voiceInputHasBands ? AquaMind.voiceInputBands : null)
                                            width: Math.max(2.0, Math.min(5.0, (voiceWaveform.width - (voiceWaveform.barCount - 1) * waveBarRow.spacing) / voiceWaveform.barCount))
                                            height: targetBarHeight
                                            Behavior on height {
                                                enabled: root.visible && waveBar.targetBarHeight < waveBar.height
                                                NumberAnimation {
                                                    duration: 24
                                                    easing.type: Easing.OutQuad
                                                }
                                            }
                                            anchors.verticalCenter: parent.verticalCenter
                                            radius: width / 2
                                            color: ColorUtils.mix(root.voiceAccentColor, root.voiceOnContainerColor, 0.65 - 0.30 * waveBar.barFraction)
                                        }
                                    }
                                }
                            }
                        }

                        // Bottom Action Deck: Cancel · Auto-Send Toggle · Retry · Finish/Send CTA
                        Item {
                            id: voiceActionDeck
                            objectName: "aquaVoiceActionDeck"
                            x: 4
                            y: 48
                            width: Math.max(0, parent.width - 8)
                            height: 24
                            readonly property bool compactDeck: width < 316
                            readonly property bool ultraCompactDeck: width < 260
                            readonly property real btnSpacing: compactDeck ? 4 : 6

                            RippleButton {
                                id: voiceCancelBtn
                                objectName: "aquaVoiceCancelButton"
                                x: 0
                                y: 0
                                height: 24
                                width: voiceActionDeck.ultraCompactDeck ? 24 : (cancelBtnRow.implicitWidth + (voiceActionDeck.compactDeck ? 10 : 14))
                                implicitWidth: width
                                implicitHeight: 24
                                focusPolicy: Qt.NoFocus
                                Keys.forwardTo: [root]
                                buttonRadius: 12
                                colBackground: ColorUtils.transparentize(Appearance.colors.colErrorContainer ?? root.voiceLayer2Color, 0.45)
                                colBackgroundHover: ColorUtils.transparentize(Appearance.colors.colErrorContainer ?? root.voiceLayer2Color, 0.25)
                                onClicked: AquaMind.cancelVoiceMode()
                                StyledToolTip {
                                    extraVisibleCondition: voiceCancelBtn.buttonHovered
                                    text: "Discard voice capture and return to text input (Esc)"
                                }
                                contentItem: Item {
                                    Row {
                                        id: cancelBtnRow
                                        anchors.centerIn: parent
                                        spacing: 3
                                        MaterialSymbol {
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: "close"
                                            iconSize: 13
                                            color: Appearance.colors.colError
                                        }
                                        StyledText {
                                            visible: !voiceActionDeck.ultraCompactDeck
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: "Cancel"
                                            font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                            font.weight: Font.Medium
                                            color: Appearance.colors.colOnErrorContainer ?? Appearance.colors.colError
                                        }
                                    }
                                }
                            }

                            RippleButton {
                                id: voiceAutoSendBtn
                                objectName: "aquaVoiceAutoSendToggle"
                                x: voiceCancelBtn.x + voiceCancelBtn.width + voiceActionDeck.btnSpacing
                                y: 0
                                height: 24
                                width: autoSendBtnRow.implicitWidth + (voiceActionDeck.compactDeck ? 10 : 14)
                                implicitWidth: width
                                implicitHeight: 24
                                focusPolicy: Qt.NoFocus
                                Keys.forwardTo: [root]
                                toggled: AquaMind.voiceAutoSend
                                buttonRadius: 12
                                colBackground: AquaMind.voiceAutoSend ? ColorUtils.transparentize(Appearance.colors.colPrimaryContainer, 0.15) : root.voiceLayer2Color
                                colBackgroundHover: AquaMind.voiceAutoSend ? Appearance.colors.colPrimaryContainerHover : Appearance.colors.colLayer2Hover
                                colBackgroundToggled: ColorUtils.transparentize(Appearance.colors.colPrimaryContainer, 0.15)
                                colBackgroundToggledHover: Appearance.colors.colPrimaryContainerHover
                                onClicked: {
                                    AquaMind.setVoiceAutoSend(!AquaMind.voiceAutoSend);
                                    if (root.voiceStageActive)
                                        root.forceActiveFocus();
                                }
                                StyledToolTip {
                                    extraVisibleCondition: voiceAutoSendBtn.buttonHovered
                                    text: AquaMind.voiceAutoSend ? "Mode: Auto-send prompt after transcription (click to insert into composer instead)" : "Mode: Insert transcript into text input for review before sending"
                                }
                                contentItem: Item {
                                    Row {
                                        id: autoSendBtnRow
                                        anchors.centerIn: parent
                                        spacing: 3
                                        MaterialSymbol {
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: AquaMind.voiceAutoSend ? "bolt" : "edit_note"
                                            iconSize: 13
                                            color: AquaMind.voiceAutoSend ? Appearance.colors.colPrimary : Appearance.colors.colSubtext
                                        }
                                        StyledText {
                                            id: voiceAutoSendLabel
                                            objectName: "aquaVoiceAutoSendLabel"
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: voiceActionDeck.ultraCompactDeck ? (AquaMind.voiceAutoSend ? "Auto" : "Input") : (AquaMind.voiceAutoSend ? "Auto-send" : "To input")
                                            font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                            font.weight: Font.Medium
                                            color: AquaMind.voiceAutoSend ? Appearance.colors.colOnPrimaryContainer : Appearance.colors.colSubtext
                                        }
                                    }
                                }
                            }

                            RippleButton {
                                id: voiceRetryBtn
                                objectName: "aquaVoiceRetryButton"
                                x: voiceAutoSendBtn.x + voiceAutoSendBtn.width + voiceActionDeck.btnSpacing
                                y: 0
                                width: 24
                                height: 24
                                implicitWidth: 24
                                implicitHeight: 24
                                focusPolicy: Qt.NoFocus
                                Keys.forwardTo: [root]
                                enabled: !AquaMind.voiceTranscribing
                                opacity: enabled ? 1.0 : 0.55
                                buttonRadius: 12
                                colBackground: root.voiceLayer2Color
                                colBackgroundHover: Appearance.colors.colLayer2Hover
                                buttonColor: enabled ? (buttonHovered ? colBackgroundHover : colBackground) : ColorUtils.transparentize(colBackground, 0.25)
                                onClicked: {
                                    AquaMind.restartVoiceMode(!root.embeddedMode);
                                    if (root.voiceStageActive)
                                        root.forceActiveFocus();
                                }
                                StyledToolTip {
                                    extraVisibleCondition: voiceRetryBtn.buttonHovered
                                    text: "Restart voice capture"
                                }
                                contentItem: Item {
                                    MaterialSymbol {
                                        anchors.centerIn: parent
                                        text: "refresh"
                                        iconSize: 14
                                        color: Appearance.colors.colOnLayer2
                                    }
                                }
                            }

                            RippleButton {
                                id: voiceDoneBtn
                                objectName: "aquaVoiceDoneButton"
                                readonly property real minLeftX: voiceRetryBtn.x + voiceRetryBtn.width + voiceActionDeck.btnSpacing
                                readonly property real availableRightWidth: Math.max(44, parent.width - minLeftX)
                                x: Math.max(minLeftX, parent.width - width)
                                y: 0
                                height: 24
                                width: Math.min(availableRightWidth, doneBtnRow.implicitWidth + (voiceActionDeck.compactDeck ? 10 : 16))
                                implicitWidth: width
                                implicitHeight: 24
                                focusPolicy: Qt.NoFocus
                                Keys.forwardTo: [root]
                                enabled: !AquaMind.voiceTranscribing
                                opacity: enabled ? 1.0 : 0.85
                                buttonRadius: 12
                                colBackground: AquaMind.voiceTranscribing ? ColorUtils.transparentize(root.voiceContainerColor, 0.25) : root.voiceAccentColor
                                colBackgroundHover: AquaMind.voiceTranscribing ? root.voiceContainerColor : Appearance.colors.colPrimaryHover
                                buttonColor: enabled ? (buttonHovered ? colBackgroundHover : colBackground) : colBackground
                                onClicked: {
                                    AquaMind.finishVoiceMode(AquaMind.voiceAutoSend);
                                    if (root.voiceStageActive)
                                        root.forceActiveFocus();
                                }
                                StyledToolTip {
                                    extraVisibleCondition: voiceDoneBtn.buttonHovered
                                    text: AquaMind.voiceAutoSend ? "Finish recording, transcribe, and send immediately (Enter)" : "Finish recording and insert transcript into composer (Enter)"
                                }
                                contentItem: Item {
                                    clip: true
                                    Row {
                                        id: doneBtnRow
                                        anchors.centerIn: parent
                                        spacing: voiceActionDeck.compactDeck ? 3 : 4
                                        MaterialSymbol {
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: AquaMind.voiceTranscribing ? "hourglass_top" : (AquaMind.voiceAutoSend ? "arrow_upward" : "check")
                                            iconSize: 13
                                            color: AquaMind.voiceTranscribing ? root.voiceOnContainerColor : root.voiceOnAccentColor
                                        }
                                        StyledText {
                                            id: voiceDoneLabel
                                            objectName: "aquaVoiceDoneLabel"
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: AquaMind.voiceTranscribing ? (voiceActionDeck.ultraCompactDeck ? "..." : "Working...") : (voiceActionDeck.ultraCompactDeck ? (AquaMind.voiceAutoSend ? "Send" : "Done") : (AquaMind.voiceAutoSend ? "Finish & Send" : "Transcribe"))
                                            font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                            font.weight: Font.Bold
                                            color: AquaMind.voiceTranscribing ? root.voiceOnContainerColor : root.voiceOnAccentColor
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        DropArea {
            id: chatBodyDropArea
            objectName: "aquaChatBodyDropArea"
            anchors.fill: parent
            z: 40
            enabled: root.editing && !root.pocketOpen && !root.wardrobeOpen
            onEntered: drag => {
                drag.accepted = false;
                if (root._acceptsFileDrag(drag))
                    drag.accept(Qt.CopyAction);
            }
            onPositionChanged: drag => {
                drag.accepted = false;
                if (root._acceptsFileDrag(drag))
                    drag.accept(Qt.CopyAction);
            }
            onDropped: drop => {
                drop.accepted = false;
                root._attachDroppedEventToChat(drop);
            }
        }
        Rectangle {
            id: chatDropOverlay
            objectName: "aquaChatDropOverlay"
            anchors.fill: parent
            z: 41
            visible: chatBodyDropArea.containsDrag || chatImageDropArea.containsDrag
            radius: 12
            color: Qt.alpha(AbyssStyle.accent, 0.10)
            border.width: 2
            border.color: AbyssStyle.accent
            Rectangle {
                anchors.centerIn: parent
                height: 30
                width: Math.min(parent.width - 20, chatDropPillRow.implicitWidth + 20)
                radius: 15
                color: root.colBoxLayer
                border.width: 1
                border.color: AbyssStyle.accent
                RowLayout {
                    id: chatDropPillRow
                    anchors.centerIn: parent
                    spacing: 6
                    MaterialSymbol {
                        text: "attach_file"
                        iconSize: 15
                        color: AbyssStyle.accent
                    }
                    StyledText {
                        text: Translation.tr("Drop to attach to Chat")
                        font.pixelSize: Appearance.font.pixelSize.smaller
                        font.weight: Font.DemiBold
                        color: AbyssStyle.textColor
                    }
                }
            }
        }
    }
    // Draggable edge resize handle for Chatbox Right Swarm Sidebar
    Item {
        id: swarmRightResizeHandle
        objectName: "aquaSwarmSidebarResizeHandle"
        visible: swarmPaneContainer.visible && !root.swarmOverlayInNarrowEmbedded && root.swarmOpen && root.effectiveSwarmProgress > 0.95
        x: swarmPaneContainer.x - 10
        y: swarmPaneContainer.y
        width: 10
        height: swarmPaneContainer.height
        z: 15
        readonly property bool dragging: swarmResizeMouse.pressed
        readonly property bool hovered: swarmResizeMouse.containsMouse

        Rectangle {
            anchors.centerIn: parent
            width: parent.dragging || parent.hovered ? 3 : 2
            height: parent.dragging ? Math.max(36, parent.height * 0.55) : (parent.hovered ? Math.max(28, parent.height * 0.35) : 24)
            radius: 1.5
            color: parent.dragging ? AbyssStyle.accent : (parent.hovered ? Qt.alpha(AbyssStyle.accent, 0.72) : Qt.alpha(AbyssStyle.textColor, 0.16))
        }

        MouseArea {
            id: swarmResizeMouse
            objectName: "aquaSwarmSidebarResizeMouse"
            anchors.fill: parent
            hoverEnabled: true
            preventStealing: true
            cursorShape: Qt.SplitHCursor
            property real pressStartSceneX: 0
            property real pressStartWidth: 320
            onPressed: mouse => {
                const gp = swarmResizeMouse.mapToItem(null, mouse.x, mouse.y);
                pressStartSceneX = gp.x;
                pressStartWidth = root.swarmSidebarTargetWidth;
            }
            onPositionChanged: mouse => {
                if (!pressed)
                    return;
                const gp = swarmResizeMouse.mapToItem(null, mouse.x, mouse.y);
                const delta = pressStartSceneX - gp.x;
                root.resizeSwarmSidebarTo(pressStartWidth + delta);
            }
            onDoubleClicked: root.resizeSwarmSidebarTo(320)
        }
    }
    Item {
        id: swarmPaneContainer
        objectName: "aquaSwarmRightSidebar"
        readonly property real fullPaneWidth: root.swarmOverlayInNarrowEmbedded
            ? Math.max(0, parent.width - 24)
            : root.swarmSidebarTargetWidth
        readonly property real maxAvailableSlotWidth: root.swarmOverlayInNarrowEmbedded
            ? fullPaneWidth
            : Math.max(0, Math.floor(parent.width - 24 - root.sidebarOffset - 120))
        readonly property real clippedWidth: root.swarmVisualActive
            ? Math.max(0, Math.min(maxAvailableSlotWidth, root.swarmSlotWidth))
            : 0
        x: Math.round(parent.width - 12 - clippedWidth)
        y: root.bodyTop
        z: 3
        width: clippedWidth
        height: Math.max(0, parent.height - root.bodyTop - 12 - (root.swarmOverlayInNarrowEmbedded && controlsColumn.visible ? (composer.implicitHeight + content.spacing) : 0))
        clip: true
        visible: swarmPaneLoader.active
        enabled: root.swarmOpen
        opacity: Math.max(0.0, Math.min(1.0, root.effectiveSwarmProgress * 1.35))

        Loader {
            id: swarmPaneLoader
            x: 0
            y: 0
            width: swarmPaneContainer.fullPaneWidth
            height: swarmPaneContainer.height
            active: root.swarmVisualActive
            asynchronous: status !== Loader.Ready && (typeof Quickshell === "undefined" || Quickshell.env("QT_QUICK_BACKEND") !== "software")
            visible: active
            sourceComponent: Component {
                AquaSwarmPane {
                    actor: root.actor
                    embeddedMode: root.embeddedMode
                    onCloseRequested: root.swarmOpen = false
                    onPrefillChatRequested: text => {
                        message.text = text;
                        Qt.callLater(() => {
                            if (!root._destroyed && message) {
                                message.forceActiveFocus();
                                message.cursorPosition = message.text.length;
                            }
                        });
                    }
                }
            }
        }
    }
    Loader {
        id: pocketPaneLoader
        x: 12
        y: root.bodyTop
        width: parent.width - 24
        height: Math.max(0, parent.height - root.bodyTop - 12)
        active: root.pocketOpen
        asynchronous: status !== Loader.Ready && (typeof Quickshell === "undefined" || Quickshell.env("QT_QUICK_BACKEND") !== "software")
        sourceComponent: Component {
            AquaPocketPane {
                actor: root.actor
                embeddedMode: root.embeddedMode
                onCloseRequested: root.embeddedPocketOpen = false
            }
        }
    }
    Loader {
        id: wardrobePaneLoader
        x: 12
        y: root.bodyTop
        width: parent.width - 24
        height: Math.max(0, parent.height - root.bodyTop - 12)
        active: root.wardrobeOpen
        asynchronous: status !== Loader.Ready && (typeof Quickshell === "undefined" || Quickshell.env("QT_QUICK_BACKEND") !== "software")
        sourceComponent: Component {
            AquaWardrobePane {
                actor: root.actor
                embeddedMode: root.embeddedMode
                onCloseRequested: root.wardrobeOpen = false
            }
        }
    }
    function openSwarm(): void {
        root.wardrobeOpen = false;
        if (root.pocketOpen) {
            if (root.embeddedMode)
                root.embeddedPocketOpen = false;
            else
                AquaPocket.close();
        }
        if (!root.embeddedMode && !AquaMind.conversationOpen)
            AquaMind.openChat();
        if (AquaMind.editorPopupOpen)
            AquaMind.closeEditorPopup();
        if (!root.canShowBothSidebarsSideBySide && root.sidebarOpen)
            root.sidebarOpen = false;
        root.swarmOpen = true;
        root.wantsKeyboardFocus = true;
        Qt.callLater(() => {
            if (!root._destroyed && root.editing && !root.voiceStageActive && message && message.visible && message.enabled)
                message.forceActiveFocus();
        });
    }
    function openPocket(): void {
        if (!AquaPocket.permitted)
            return;
        root.swarmOpen = false;
        root.wardrobeOpen = false;
        if (root.embeddedMode) {
            root.embeddedPocketOpen = true;
            AquaPocket.refresh();
            root.sidebarOpen = false;
            if (AquaMind.editorPopupOpen)
                AquaMind.closeEditorPopup();
            return;
        }
        if (AquaPocket.opened || AquaPocket.show()) {
            root.sidebarOpen = false;
            if (AquaMind.editorPopupOpen)
                AquaMind.closeEditorPopup();
            AquaMind.dismiss();
        } else if (AquaPocket.busy) {
            AquaPocket.opened = true;
            root.sidebarOpen = false;
            if (AquaMind.editorPopupOpen)
                AquaMind.closeEditorPopup();
            AquaMind.dismiss();
        }
    }
    function openWardrobe(): void {
        root.swarmOpen = false;
        if (root.embeddedMode) {
            root.embeddedPocketOpen = false;
        } else {
            AquaPocket.close();
            if (AquaMind.conversationOpen)
                AquaMind.dismiss();
        }
        root.sidebarOpen = false;
        if (AquaMind.editorPopupOpen)
            AquaMind.closeEditorPopup();
        root.wardrobeOpen = true;
        if (typeof AquaGamification !== "undefined" && AquaGamification?.refresh)
            AquaGamification.refresh();
    }
    Connections {
        target: AquaMind
        function onSwarmOpenRequested(): void {
            if (root.embeddedMode !== AquaMind.sidebarChatOpen)
                return;
            root.openSwarm();
        }
        function onConversationOpenChanged(): void {
            if (AquaMind.conversationOpen) {
                root.wardrobeOpen = false;
                AquaPocket.close();
                Qt.callLater(() => {
                    if (typeof root !== "undefined" && root)
                        root.scrollToLatestMessage();
                });
            } else if (!root.embeddedMode) {
                root.swarmOpen = false;
            }
        }
        function onSidebarChatOpenChanged(): void {
            if (AquaMind.sidebarChatOpen && root.editing) {
                Qt.callLater(() => {
                    if (typeof root !== "undefined" && root)
                        root.scrollToLatestMessage();
                });
            }
        }
        function onActiveThreadIdChanged(): void {
            root._renderedCodeBlockRegistry = ({});
            root.resetSelectionState();
            Qt.callLater(() => {
                if (typeof root !== "undefined" && root)
                    root.scrollToLatestMessage();
            });
        }
        function onHistoryChanged(): void {
            if (!Array.isArray(AquaMind.history) || AquaMind.history.length === 0)
                root._renderedCodeBlockRegistry = ({});
        }
        function onPendingSudoPasswordChanged(): void {
            if (AquaMind.pendingSudoPassword) {
                sudoPasswordField.text = "";
                if (root.editing && !root.voiceStageActive)
                    Qt.callLater(() => {
                        if (typeof root !== "undefined" && root && typeof sudoPasswordField !== "undefined" && sudoPasswordField
                                && AquaMind.pendingSudoPassword && sudoPasswordField.visible)
                            sudoPasswordField.forceActiveFocus();
                    });
            } else {
                sudoPasswordField.text = "";
                if (root.editing && !root.voiceStageActive && root.wantsKeyboardFocus)
                    Qt.callLater(() => {
                        if (typeof root !== "undefined" && root && typeof message !== "undefined" && message
                                && !AquaMind.pendingSudoPassword && message.visible)
                            message.forceActiveFocus();
                    });
            }
        }
        function onHistoryLoadedChanged(): void {
            if (AquaMind.historyLoaded && root.editing) {
                Qt.callLater(() => {
                    if (typeof root !== "undefined" && root)
                        root.scrollToLatestMessage();
                });
            }
        }
        function onCustomSidebarWidthChanged(): void {
            if (AquaMind.customSidebarWidth > 0 && root.customSidebarWidth !== AquaMind.customSidebarWidth) {
                root.customSidebarWidth = AquaMind.customSidebarWidth;
            }
        }
        function onVoiceTranscriptReady(transcript: string, autoSent: bool): void {
            if (!root.editing)
                return;
            if (!autoSent && String(transcript ?? "").trim().length > 0) {
                const existing = String(message.text ?? "").trim();
                message.text = existing.length > 0 ? (existing + " " + String(transcript).trim()) : String(transcript).trim();
                Qt.callLater(() => {
                    if (typeof root !== "undefined" && root && typeof message !== "undefined" && message
                            && root.editing && !root.voiceStageActive) {
                        message.forceActiveFocus();
                        message.cursorPosition = message.text.length;
                    }
                });
            }
        }
    }
    function submit(): void {
        const raw = String(message.text ?? "").trim();
        root.slashMenuDismissed = true;
        root.promptHistoryIndex = -1;
        root.promptHistoryDraft = "";
        if (raw.length > 0 && !AquaMind.pendingSudoPassword) {
            const hist = Array.isArray(root.userPromptHistory) ? root.userPromptHistory.slice() : [];
            if (hist.length === 0 || hist[hist.length - 1] !== raw) {
                hist.push(raw);
                if (hist.length > 40)
                    hist.shift();
                root.userPromptHistory = hist;
            }
        }
        if (/^\/(?:clear|clean|cls)(?:\s+.*)?$/i.test(raw)) {
            AquaMind.clearConversation();
            message.text = "";
            sudoPasswordField.text = "";
            return;
        }
        if (AquaMind.sendMessage(message.text)) {
            message.text = "";
            sudoPasswordField.text = "";
        }
    }
    onVisibleChanged: {
        if (visible && editing) {
            root.scrollToLatestMessage();
        }
    }
    onEditingChanged: {
        if (editing) {
            root.wantsKeyboardFocus = true;
            root.scrollToLatestMessage();
            Qt.callLater(() => {
                if (!root._destroyed && root.editing && root.wantsKeyboardFocus) {
                    root.scrollToLatestMessage();
                    if (!root.voiceStageActive && !root.hasSidebarInputFocus && !root._pendingFocusSidebarSearch)
                        root.focusPrimaryInput();
                }
            });
        } else {
            root.wantsKeyboardFocus = false;
            root.profileStage = 0;
            root.chatCheckInField = "";
            root.slashMenuDismissed = false;
            root.resetSelectionState();
            if (!AquaMind.conversationOpen && !AquaMind.sidebarChatOpen && (AquaMind.voiceModeOpen || AquaMind.voiceRecording || AquaMind.voiceTranscribing))
                AquaMind.cancelVoiceMode();
        }
    }
    onControlsVisibleChanged: if (!controlsVisible) {
        root.wantsKeyboardFocus = false;
        root.profileStage = 0;
        root.slashMenuDismissed = false;
        message.focus = false;
    }
}
