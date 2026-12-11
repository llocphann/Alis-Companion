pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import qs.services
import "../../services"
import qs.modules.common
import qs.modules.common.widgets
import "../abyss/companion"
import qs.modules.abyss.looks
import "../abyss/companion/AquaPreferences.js" as Preferences
import "../abyss/companion/CompanionCast.js" as Cast

ContentPage {
    id: root
    settingsPageIndex: 37
    settingsPageName: Translation.tr("Companion")
    property string activeSection: "overview"
    property bool _destroyed: false
    Component.onDestruction: _destroyed = true
    readonly property bool isOverviewTab: activeSection !== "ai"
    function activateSettingsSearchSection(section: string): bool {
        const label = String(section ?? "").toLowerCase();
        if (label.includes("render") || label.includes("quality") || label.includes("size")) {
            root.activeSection = "overview";
            root.scrollToIrisSection("Rendering");
            return true;
        }
        if (label.includes("place") || label.includes("ambient") || label.includes("pocket")) {
            root.activeSection = "overview";
            root.scrollToIrisSection("Placement & Ambient");
            return true;
        }
        if (label.includes("proactive") || label.includes("reminder") || label.includes("quiet")) {
            root.activeSection = "overview";
            root.scrollToIrisSection("Proactive & Reminders");
            return true;
        }
        if (label.includes("dialog") || label.includes("context")) {
            root.activeSection = "overview";
            root.scrollToIrisSection("Dialogue & Context");
            return true;
        }
        if (label.includes("behav") || label.includes("person") || label.includes("freq") || label.includes("voice")) {
            root.activeSection = "overview";
            root.scrollToIrisSection("Behavior");
            return true;
        }
        if (label.includes("ai") || label.includes("local") || label.includes("model") || label.includes("memory")) {
            if (root.embedded) {
                root.activeSection = "ai";
                return true;
            }
            root.activeSection = "overview";
            root.scrollToIrisSection("Proactive & Reminders");
            return true;
        }
        root.activeSection = "overview";
        root.scrollToIrisSection("Overview");
        return true;
    }

    onActiveSectionChanged: {
        if (activeSection === "ai") {
            Ai.ensureInitialized();
            if (AquaMind.liveModelAutoDetectAllowed) {
                AquaMind.refreshAvailableModels(false);
                AquaMind.refreshThinkingRouterStatus();
            }
            if (!Quickshell.env("AQUA_TEST_ENDPOINT") && !Quickshell.env("AI_FIXTURE_URL"))
                AquaMind.refreshAgentStatus();
        }
    }
    Component.onCompleted: {
        if (AquaMind.liveModelAutoDetectAllowed) {
            AquaMind.refreshAvailableModels(false);
            AquaMind.refreshAgentStatus();
            AquaMind.refreshThinkingRouterStatus();
        }
    }
    readonly property string companionActiveModelLabel: AquaMind.currentModelLabel
    readonly property string companionRoutingSummaryLabel: AquaMind.compactRoutingSummaryLabel
    readonly property bool companionActiveModelReady: AquaMind.available
    readonly property bool companionRefreshingModels: AquaMind.refreshingModels
    function refreshCompanionModels(): void {
        AquaMind.refreshAvailableModels(true);
    }
    readonly property bool companionActiveModelLocal: {
        void Ai.modelList;
        const activeId = String(AquaMind.model ?? "").trim();
        const lowerId = activeId.toLowerCase();
        if (lowerId.startsWith("gguf:") || lowerId.startsWith("lmstudio-") || lowerId.startsWith("ollama-") || lowerId === "local" || lowerId.startsWith("local-") || lowerId.startsWith("local:"))
            return true;
        const m = (activeId && Ai.models) ? Ai.models[activeId] : null;
        if (m) {
            return Boolean(m.local === true || !m.requires_key);
        }
        if (AquaMind.localOnly)
            return true;
        const fallbackModel = (typeof Ai.getModel === "function") ? Ai.getModel() : null;
        return fallbackModel ? Boolean(fallbackModel.local || !fallbackModel.requires_key) : false;
    }
    readonly property string companionSystemPrompt: AquaMind.companionSystemPrompt
    readonly property string defaultCompanionSystemPrompt: AquaMind.defaultCompanionSystemPrompt
    readonly property string companionRulesText: AquaMind.rulesText
    readonly property string defaultCompanionRulesText: AquaMind.defaultRulesText
    function setCompanionSystemPrompt(value, syncBackend = true) {
        AquaMind.setCompanionSystemPrompt(value, syncBackend);
    }
    function resetCompanionSystemPrompt() {
        AquaMind.resetCompanionSystemPrompt();
    }
    function setCompanionRulesText(value, syncBackend = true) {
        AquaMind.setRulesText(value, syncBackend);
    }
    function resetCompanionRulesText() {
        AquaMind.resetRulesText();
    }
    property string previewExpression: "idle"
    property string previewMotion: ""
    property string memoryDraft: ""
    property string memoryScope: "shared"
    property int memoryTtlDays: 7
    property double memoryEditingId: 0
    property bool confirmForgetMemories: false
    property string activeStorageTab: "skills"
    property real targetEmbeddedHeight: 0
    readonly property real availableRowWidth: root.embedded ? Math.max(0, root.width) : Math.max(0, root.width - 2 * root._horizontalMargin - 48)
    readonly property var preferences: Preferences.normalize(Config.options?.abyss?.companion)
    readonly property var personalityOptions: [
        {
            displayName: Translation.tr("Calm"),
            value: "calm"
        },
        {
            displayName: Translation.tr("Balanced"),
            value: "balanced"
        },
        {
            displayName: Translation.tr("Energetic"),
            value: "energetic"
        }
    ]
    readonly property var frequencyOptions: [
        {
            displayName: Translation.tr("Always visible"),
            value: "always"
        },
        {
            displayName: Translation.tr("Every minute"),
            value: "frequent"
        },
        {
            displayName: Translation.tr("Every 3 minutes"),
            value: "occasional"
        },
        {
            displayName: Translation.tr("Every 10 minutes"),
            value: "rare"
        }
    ]
    readonly property var qualityOptions: [
        {
            displayName: Translation.tr("Performance"),
            value: "performance"
        },
        {
            displayName: Translation.tr("Balanced"),
            value: "quality"
        },
        {
            displayName: Translation.tr("Quality"),
            value: "detailed"
        }
    ]
    readonly property var expressionOptions: [
        {
            displayName: Translation.tr("Idle"),
            value: "idle"
        },
        {
            displayName: Translation.tr("Happy"),
            value: "happy"
        },
        {
            displayName: Translation.tr("Excited"),
            value: "excited"
        },
        {
            displayName: Translation.tr("Thinking"),
            value: "thinking"
        },
        {
            displayName: Translation.tr("Working"),
            value: "working"
        },
        {
            displayName: Translation.tr("Surprised"),
            value: "surprised"
        },
        {
            displayName: Translation.tr("Sleepy"),
            value: "sleepy"
        },
        {
            displayName: Translation.tr("Sad"),
            value: "sad"
        },
        {
            displayName: Translation.tr("Alert"),
            value: "alert"
        }
    ]
    readonly property var motionOptions: [
        {
            displayName: Translation.tr("Rest"),
            value: ""
        },
        {
            displayName: Translation.tr("Walk"),
            value: "walk"
        },
        {
            displayName: Translation.tr("Run"),
            value: "run"
        },
        {
            displayName: Translation.tr("Fly"),
            value: "fly"
        },
        {
            displayName: Translation.tr("Jump"),
            value: "jump"
        },
        {
            displayName: Translation.tr("Dragged"),
            value: "drag"
        },
        {
            displayName: Translation.tr("Reach"),
            value: "reach"
        },
        {
            displayName: Translation.tr("Inspect"),
            value: "inspect"
        },
        {
            displayName: Translation.tr("Wave"),
            value: "wave"
        }
    ]

    function setPreference(key, value): void {
        Config.setNestedValue("abyss.companion." + key, value);
    }

    function resetPreferences(): void {
        const values = {};
        const defaults = Preferences.defaults();
        for (const key of Object.keys(defaults))
            values["abyss.companion." + key] = defaults[key];
        Config.setNestedValues(values);
    }

    component CompactToggle: SettingsSwitch {
        id: compactToggle
        property string tooltipText: ""
        readonly property real naturalWidth: Math.ceil(toggleTextMetrics.advanceWidth) + (buttonIcon ? 84 : 58)
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        implicitWidth: naturalWidth
        autoToggle: false
        activeFocusOnTab: true
        Accessible.description: description.length > 0 ? description : tooltipText
        TextMetrics {
            id: toggleTextMetrics
            font: compactToggle.font
            text: compactToggle.text
        }
        StyledToolTip {
            text: compactToggle.tooltipText.length > 0 ? compactToggle.tooltipText : compactToggle.text
            extraVisibleCondition: compactToggle.hovered && text.length > 0
        }
    }

    component ToggleGrid: GridLayout {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        readonly property real effectiveWidth: width > 0 ? Math.min(width, root.availableRowWidth) : root.availableRowWidth
        // The caption, icon and switch must fit together in each equal column.
        readonly property real widestToggle: {
            let widest = 0;
            for (const control of children)
                widest = Math.max(widest, control.naturalWidth ?? 0);
            return widest;
        }
        columns: effectiveWidth >= 2 * widestToggle + columnSpacing ? 2 : 1
        uniformCellWidths: columns > 1
        columnSpacing: 10
        rowSpacing: 8
    }

    component CompactIconButton: RippleButton {
        id: iconBtn
        property string iconName: ""
        property string tooltipText: ""
        implicitWidth: 34
        implicitHeight: 34
        buttonRadius: 17
        activeFocusOnTab: true
        colBackground: SettingsMaterialPreset.controlSurface
        colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
        Accessible.name: tooltipText
        contentItem: MaterialSymbol {
            anchors.centerIn: parent
            text: iconBtn.iconName
            iconSize: 18
            color: iconBtn.toggled ? SettingsMaterialPreset.pillSelectedTextColor : (iconBtn.enabled ? SettingsMaterialPreset.textColor : SettingsMaterialPreset.secondaryTextColor)
        }
        StyledToolTip {
            text: iconBtn.tooltipText
            extraVisibleCondition: iconBtn.hovered && text.length > 0
        }
    }

    component CompactIconToggle: RippleButton {
        id: iconToggle
        property string buttonIcon: ""
        property string tooltipText: ""
        signal toggledByUser(bool checked)
        implicitWidth: 36
        implicitHeight: 36
        buttonRadius: 11
        activeFocusOnTab: true
        toggled: iconToggle.checked
        colBackground: SettingsMaterialPreset.controlSurface
        colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
        colBackgroundToggled: SettingsMaterialPreset.pillSelectedColor
        colBackgroundToggledHover: SettingsMaterialPreset.pillSelectedHoverColor
        Accessible.checkable: true
        Accessible.checked: iconToggle.checked
        Accessible.name: iconToggle.text
        Accessible.description: iconToggle.tooltipText
        onClicked: iconToggle.toggledByUser(!iconToggle.checked)
        Rectangle {
            anchors.fill: parent
            radius: iconToggle.buttonRadius
            color: "transparent"
            border.width: 1
            border.color: iconToggle.checked ? SettingsMaterialPreset.accentBorder : SettingsMaterialPreset.controlBorderColor
        }
        contentItem: MaterialSymbol {
            anchors.centerIn: parent
            text: iconToggle.buttonIcon
            iconSize: 18
            color: !iconToggle.enabled
                ? Qt.alpha(SettingsMaterialPreset.secondaryTextColor, 0.45)
                : iconToggle.checked
                    ? SettingsMaterialPreset.pillSelectedTextColor
                    : SettingsMaterialPreset.secondaryTextColor
        }
        StyledToolTip {
            text: iconToggle.text + " (" + (iconToggle.checked ? "On" : "Off") + ")" + (iconToggle.tooltipText.length > 0 ? " · " + iconToggle.tooltipText : "")
            extraVisibleCondition: iconToggle.hovered
        }
    }

    component InlineChoice: RowLayout {
        id: inlineChoice
        property string label: ""
        property string description: ""
        property var options: []
        property var currentValue: ""
        property int comboMinWidth: 112
        signal selected(var value)
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        spacing: 8
        StyledText {
            visible: inlineChoice.label.length > 0
            text: inlineChoice.label
            color: Appearance.colors.colSubtext
            font.pixelSize: Appearance.font.pixelSize.smaller
        }
        StyledComboBox {
            id: inlineCombo
            objectName: inlineChoice.objectName ? inlineChoice.objectName + "Control" : ""
            Layout.fillWidth: true
            Layout.minimumWidth: Math.min(220, Math.round(inlineChoice.comboMinWidth * Appearance.fontSizeScale))
            Layout.preferredWidth: Math.round(inlineChoice.comboMinWidth * Appearance.fontSizeScale)
            popupMinimumWidth: Math.max(156, Math.round(inlineChoice.comboMinWidth * Appearance.fontSizeScale))
            model: inlineChoice.options
            textRole: "displayName"
            settingsSearchLabel: inlineChoice.label
            settingsSearchDescription: inlineChoice.description
            currentIndex: Math.max(0, inlineChoice.options.findIndex(o => o.value === inlineChoice.currentValue))
            Binding {
                target: inlineCombo
                property: "currentIndex"
                value: Math.max(0, inlineChoice.options.findIndex(o => o.value === inlineChoice.currentValue))
            }
            onActivated: index => inlineChoice.selected(inlineChoice.options[index].value)
        }
    }

    component CompactChoice: ColumnLayout {
        id: compactChoice
        property string label: ""
        property string description: ""
        property var options: []
        property var currentValue: ""
        property int comboMinWidth: 132
        signal selected(var value)
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        spacing: 4
        StyledText {
            Layout.fillWidth: true
            text: compactChoice.label
            color: Appearance.colors.colSubtext
            font.pixelSize: Appearance.font.pixelSize.smaller
            elide: Text.ElideRight
        }
        StyledComboBox {
            id: compactCombo
            objectName: compactChoice.objectName ? compactChoice.objectName + "Control" : ""
            Layout.fillWidth: true
            Layout.minimumWidth: Math.min(200, Math.round(compactChoice.comboMinWidth * Appearance.fontSizeScale))
            popupMinimumWidth: Math.max(176, Math.round(compactChoice.comboMinWidth * Appearance.fontSizeScale))
            model: compactChoice.options
            textRole: "displayName"
            settingsSearchLabel: compactChoice.label
            settingsSearchDescription: compactChoice.description
            currentIndex: Math.max(0, compactChoice.options.findIndex(o => o.value === compactChoice.currentValue))
            Binding {
                target: compactCombo
                property: "currentIndex"
                value: Math.max(0, compactChoice.options.findIndex(o => o.value === compactChoice.currentValue))
            }
            onActivated: index => compactChoice.selected(compactChoice.options[index].value)
        }
    }

    SettingsTaskNavigator {
        showIntro: false
        showTabBar: false
        currentValue: root.isOverviewTab ? "overview" : "ai"
        onSelected: value => {
            if (!root.embedded && value === "ai")
                return;
            root.activeSection = value;
        }
        options: [
            {
                displayName: Translation.tr("Overview"),
                icon: "water_drop",
                value: "overview"
            }
        ]
    }

    GridLayout {
        id: unifiedOverviewGrid
        objectName: "companionUnifiedOverviewGrid"
        Layout.fillWidth: true
        visible: true
        columns: 1
        uniformCellWidths: true
        columnSpacing: SettingsMaterialPreset.pageSpacing
        rowSpacing: SettingsMaterialPreset.pageSpacing

        ColumnLayout {
            id: leftOverviewColumn
            visible: root.isOverviewTab
            Layout.preferredWidth: 1
            Layout.fillWidth: true
            Layout.fillHeight: false
            Layout.alignment: Qt.AlignTop
            spacing: SettingsMaterialPreset.pageSpacing

            SettingsCardSection {
                id: overviewCard
                property bool _preventBentoReparent: true
                Layout.preferredWidth: 1
                Layout.fillWidth: true
                Layout.fillHeight: false
                Layout.alignment: Qt.AlignTop
                settingsTaskSection: "overview"
                visible: root.isOverviewTab
                expanded: true
                title: Translation.tr("Overview")
                icon: "water_drop"

                Rectangle {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    implicitHeight: hero.implicitHeight + 24
                    radius: 12
                    color: SettingsMaterialPreset.controlSurface
                    border.width: 1
                    border.color: SettingsMaterialPreset.controlBorderColor
                    GridLayout {
                        id: hero
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 12
                        columns: overviewCard.width >= 480 ? 2 : 1
                        columnSpacing: 14
                        rowSpacing: 10
                        Rectangle {
                            Layout.fillWidth: hero.columns === 1
                            Layout.fillHeight: false
                            Layout.preferredWidth: 180
                            Layout.preferredHeight: 168
                            Layout.minimumHeight: 164
                            radius: 10
                            color: SettingsMaterialPreset.cardColor
                            HoverHandler {
                                id: previewHover
                            }
                            WaterDropletBody {
                                id: preview
                                character: root.preferences.character
                                objectName: "companionPreview"
                                anchors.centerIn: parent
                                width: 76
                                height: 92
                                scale: Math.min(1.95, 1.68 * root.preferences.size)
                                transformOrigin: Item.Center
                                expression: root.previewExpression
                                motionAction: root.previewMotion
                                thinking: root.previewExpression === "thinking"
                                thinkingStage: root.previewExpression === "thinking" ? "thinking" : ""
                                grounded: !["fly", "jump", "drag"].includes(root.previewMotion)
                                motionScale: Preferences.motionScale(root.preferences.personality)
                                motionEnabled: root.preferences.animationsEnabled && AbyssStyle.motionEnabled && visible
                                effectsEnabled: root.preferences.effectsEnabled && Appearance.effectsEnabled && AbyssRenderPolicy.aquaQuality !== "performance"
                                powerProfile: AbyssRenderPolicy.powerProfile
                                bubblesEnabled: root.preferences.effectsEnabled && Appearance.effectsEnabled
                                nearbyInteraction: previewHover.hovered || preview.hovered || root.previewMotion !== "" || root.previewExpression === "thinking"
                                renderQuality: AbyssRenderPolicy.aquaQuality
                                translucency: root.preferences.translucency
                                equippedAccessory: AquaGamification.equippedAccessory
                                equippedClothes: String(AquaGamification.equippedClothes ?? "none")
                                equippedAura: AquaGamification.equippedAura
                                equippedEffect: String(AquaGamification.equippedEffect ?? "none")
                                equippedBehavior: String(AquaGamification.equippedBehavior ?? "none")
                                celebrationSeq: AquaGamification.celebrationSeq
                                celebrationKind: AquaGamification.celebrationKind
                                trickSeq: AquaGamification.trickSeq
                                trickKind: AquaGamification.trickKind
                                actionSeq: Number(AquaGamification.actionSeq ?? 0)
                                actionId: String(AquaGamification.actionId ?? "")
                                onPetted: ch => AquaGamification.recordPet(ch)
                            }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            Layout.alignment: Qt.AlignTop
                            spacing: 6
                            RowLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                spacing: 8
                                StyledText {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    elide: Text.ElideRight
                                    text: Cast.meta(root.preferences.character).name
                                    font.pixelSize: 20
                                    font.weight: Font.DemiBold
                                }
                                CompactIconButton {
                                    objectName: "companionReset"
                                    enabled: Config.ready
                                    iconName: "restart_alt"
                                    tooltipText: Translation.tr("Reset Companion settings")
                                    onClicked: root.resetPreferences()
                                }
                            }
                            StyledText {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: Cast.meta(root.preferences.character).summary
                                font.pixelSize: Appearance.font.pixelSize.smaller
                                color: Appearance.colors.colSubtext
                                wrapMode: Text.WordWrap
                            }
                            GridLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                columns: width > 320 ? 2 : 1
                                uniformCellWidths: columns > 1
                                columnSpacing: 10
                                rowSpacing: 6
                                CompactChoice {
                                    objectName: "companionPreviewExpression"
                                    label: Translation.tr("Preview expression")
                                    options: root.expressionOptions
                                    currentValue: root.previewExpression
                                    onSelected: value => root.previewExpression = value
                                }
                                CompactChoice {
                                    objectName: "companionPreviewMotion"
                                    label: Translation.tr("Preview movement")
                                    options: root.motionOptions
                                    currentValue: root.previewMotion
                                    onSelected: value => root.previewMotion = value
                                }
                            }
                            Flow {
                                Layout.fillWidth: true
                                spacing: 8
                                RippleButton {
                                    id: playTrickBtn
                                    objectName: "companionPlayTrickBtn"
                                    implicitHeight: 30
                                    implicitWidth: trickBtnRow.implicitWidth + 18
                                    buttonRadius: 9
                                    colBackground: SettingsMaterialPreset.controlSurface
                                    colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                                    onClicked: {
                                        const trick = AquaGamification.triggerTrick(root.preferences.character)
                                        preview.triggerTrick(trick)
                                        if (typeof AlisCompanion !== "undefined" && AlisCompanion?.trick)
                                            AlisCompanion.trick(root.preferences.character)
                                    }
                                    contentItem: Item {
                                        implicitWidth: trickBtnRow.implicitWidth
                                        implicitHeight: trickBtnRow.implicitHeight
                                        Row {
                                            id: trickBtnRow
                                            anchors.centerIn: parent
                                            spacing: 5
                                            MaterialSymbol { anchors.verticalCenter: parent.verticalCenter; text: "auto_awesome"; iconSize: 15; color: Appearance.colors.colPrimary }
                                            StyledText { anchors.verticalCenter: parent.verticalCenter; text: Translation.tr("Play Trick") + " · " + Cast.meta(root.preferences.character).signatureLabel; font.pixelSize: Appearance.font.pixelSize.smaller }
                                        }
                                    }
                                }
                                RippleButton {
                                    id: previewTurnBtn
                                    objectName: "companionPreviewTurnBtn"
                                    implicitHeight: 30
                                    implicitWidth: turnBtnRow.implicitWidth + 18
                                    buttonRadius: 9
                                    colBackground: SettingsMaterialPreset.controlSurface
                                    colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                                    onClicked: {
                                        if (typeof AlisCompanion !== "undefined" && AlisCompanion?.previewTurn)
                                            AlisCompanion.previewTurn()
                                    }
                                    contentItem: Item {
                                        implicitWidth: turnBtnRow.implicitWidth
                                        implicitHeight: turnBtnRow.implicitHeight
                                        Row {
                                            id: turnBtnRow
                                            anchors.centerIn: parent
                                            spacing: 5
                                            MaterialSymbol { anchors.verticalCenter: parent.verticalCenter; text: "swap_horiz"; iconSize: 15; color: Appearance.colors.colPrimary }
                                            StyledText { anchors.verticalCenter: parent.verticalCenter; text: Translation.tr("Preview Take-Turns"); font.pixelSize: Appearance.font.pixelSize.smaller }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                SettingsGroup {
                    enabled: Config.ready
                    CompactChoice {
                        objectName: "companionCharacter"
                        label: Translation.tr("Companion")
                        options: Cast.optionsList()
                        currentValue: root.preferences.character
                        onSelected: value => root.setPreference("character", value)
                    }
                    ToggleGrid {
                        objectName: "companionOverviewTogglesGrid"
                        CompactToggle {
                            objectName: "companionEnabled"
                            buttonIcon: "visibility"
                            text: Translation.tr("Enable Companion")
                            tooltipText: Translation.tr("Let your companion join the desktop. Right-click to open these settings.")
                            checked: root.preferences.enabled
                            onToggledByUser: checked => root.setPreference("enabled", checked)
                        }
                        CompactToggle {
                            objectName: "companionAlternate"
                            buttonIcon: "swap_horiz"
                            text: Translation.tr("Take turns on the desktop")
                            tooltipText: "Alternate across all marine companions during desktop visits."
                            checked: root.preferences.alternateCompanions
                            onToggledByUser: checked => root.setPreference("alternateCompanions", checked)
                        }
                        CompactToggle {
                            objectName: "companionInteractive"
                            buttonIcon: "touch_app"
                            text: Translation.tr("Respond to Click")
                            tooltipText: Translation.tr("Highlight on hover, react to clicks, and drag your companion around the screen.")
                            checked: root.preferences.interactive
                            onToggledByUser: checked => root.setPreference("interactive", checked)
                        }
                        CompactToggle {
                            objectName: "companionFullscreen"
                            buttonIcon: "fullscreen_exit"
                            text: Translation.tr("Always hide in fullscreen")
                            tooltipText: Translation.tr("Otherwise, follow the screen edge fullscreen setting.")
                            checked: root.preferences.hideInFullscreen
                            onToggledByUser: checked => root.setPreference("hideInFullscreen", checked)
                        }
                    }
                }
            }

            SettingsCardSection {
                id: renderingCard
                property bool _preventBentoReparent: true
                Layout.fillWidth: true
                Layout.fillHeight: false
                Layout.alignment: Qt.AlignTop
                settingsTaskSection: "rendering"
                visible: root.isOverviewTab
                expanded: true
                title: Translation.tr("Rendering")
                icon: "diamond"
                SettingsGroup {
                    enabled: Config.ready
                    ColumnLayout {
                        objectName: "companionRenderingTogglesGrid"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: 8

                        ConfigSelectionArray {
                            id: companionQualitySelector
                            objectName: "companionQuality"
                            Layout.fillWidth: true
                            enabled: !root.preferences.autoQuality
                            currentValue: root.preferences.autoQuality ? AbyssRenderPolicy.aquaQuality : root.preferences.renderQuality
                            options: root.qualityOptions
                            onSelected: value => root.setPreference("renderQuality", value)
                        }

                        GridLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            columns: renderingCard.width >= 420 ? 2 : 1
                            uniformCellWidths: columns > 1
                            columnSpacing: 10
                            rowSpacing: 6

                            CompactToggle {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                buttonIcon: "speed"
                                text: "Auto quality"
                                tooltipText: Translation.tr("Use Performance in Power Saver, Balanced in Balanced, and Quality in Performance power profile.")
                                checked: root.preferences.autoQuality
                                onToggledByUser: checked => root.setPreference("autoQuality", checked)
                            }

                            CompactToggle {
                                objectName: "companionEffects"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                buttonIcon: "auto_fix_high"
                                text: "More details"
                                tooltipText: Translation.tr("Add floating bubbles and sparkle around your companion. Respects the shell effects setting.")
                                checked: root.preferences.effectsEnabled
                                onToggledByUser: checked => root.setPreference("effectsEnabled", checked)
                            }
                        }
                    }

                    SettingsDivider {}

                    GridLayout {
                        objectName: "companionRenderingSlidersGrid"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        columns: 1
                        rowSpacing: 10
                        SettingsPresetRow {
                            objectName: "companionSize"
                            icon: "open_in_full"
                            text: Translation.tr("Companion size")
                            description: Translation.tr("Keep your companion small or give it a little more room.")
                            from: 50
                            to: 125
                            stepSize: 1
                            value: Math.round(root.preferences.size * 100)
                            displayValue: Math.round(liveValue) + "%"
                            presets: [
                                { label: "50%", value: 50 },
                                { label: "75%", value: 75 },
                                { label: "100%", value: 100 },
                                { label: "125%", value: 125 }
                            ]
                            onMoved: nextValue => root.setPreference("size", Math.round(nextValue) / 100.0)
                        }
                        SettingsMetricControl {
                            objectName: "companionTranslucency"
                            icon: "opacity"
                            text: Translation.tr("Translucency")
                            description: "Subtle liquid see-through; eyes stay clear"
                            from: 0
                            to: 35
                            stepSize: 1
                            unit: "%"
                            currentValue: Math.round(root.preferences.translucency * 100)
                            onMoved: nextValue => root.setPreference("translucency", Math.round(nextValue) / 100.0)
                        }
                    }
                }
            }

            SettingsCardSection {
                id: placementCard
                property bool _preventBentoReparent: true
                Layout.fillWidth: true
                Layout.fillHeight: false
                Layout.alignment: Qt.AlignTop
                settingsTaskSection: "overview"
                visible: root.isOverviewTab
                expanded: true
                title: "Placement & Ambient"
                icon: "dock_to_bottom"
                SettingsGroup {
                    enabled: Config.ready
                    GridLayout {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        columns: placementCard.width >= 440 ? 2 : 1
                        uniformCellWidths: columns > 1
                        columnSpacing: 12
                        rowSpacing: 8

                        CompactChoice {
                            objectName: "companionScreenEdge"
                            label: "Home screen edge"
                            options: [
                                { displayName: "Auto", value: "auto" },
                                { displayName: "Bottom", value: "bottom" },
                                { displayName: "Top", value: "top" },
                                { displayName: "Left", value: "left" },
                                { displayName: "Right", value: "right" }
                            ]
                            currentValue: root.preferences.edge
                            onSelected: value => root.setPreference("edge", value)
                        }

                        CompactChoice {
                            objectName: "companionOutput"
                            label: "Target display"
                            description: "Preferred monitor for Companion placement"
                            options: [{ displayName: "Primary / Auto", value: "" }].concat(
                                (Quickshell.screens ?? []).map(s => ({
                                    displayName: String(s?.name ?? ""),
                                    value: String(s?.name ?? "")
                                })).filter(o => o.value.length > 0)
                            )
                            currentValue: root.preferences.output
                            onSelected: value => root.setPreference("output", String(value ?? ""))
                        }
                    }

                    SettingsPresetRow {
                        objectName: "companionEdgeAlong"
                        icon: "straighten"
                        text: "Edge position"
                        description: "Resting position along the selected screen edge."
                        from: 8
                        to: 92
                        stepSize: 1
                        value: Math.round(root.preferences.along * 100)
                        displayValue: Math.round(liveValue) + "%"
                        presets: [
                            { label: "20%", value: 20 },
                            { label: "50%", value: 50 },
                            { label: "80%", value: 80 }
                        ]
                        onMoved: nextValue => root.setPreference("along", Math.round(nextValue) / 100.0)
                    }

                    SettingsDivider {}

                    ToggleGrid {

                        CompactToggle {
                            objectName: "companionPocketShelf"
                            buttonIcon: "inventory_2"
                            text: "AquaPocket shelf"
                            tooltipText: "Show the quick Pocket drop shelf inside the Companion panel."
                            checked: root.preferences.pocketEnabled
                            onToggledByUser: checked => root.setPreference("pocketEnabled", checked)
                        }

                        CompactToggle {
                            objectName: "companionAmbientReactions"
                            buttonIcon: "sensors"
                            text: "Ambient reactions"
                            tooltipText: "React gently to desktop activity without interrupting work."
                            checked: root.preferences.ambientEnabled
                            onToggledByUser: checked => root.setPreference("ambientEnabled", checked)
                        }

                        CompactToggle {
                            objectName: "companionAmbientMedia"
                            buttonIcon: "music_note"
                            text: "React to media"
                            tooltipText: "Sway and react softly while music or audio is playing."
                            checked: root.preferences.ambientMediaEnabled
                            onToggledByUser: checked => root.setPreference("ambientMediaEnabled", checked)
                        }

                        CompactToggle {
                            objectName: "companionAmbientMascotChat"
                            buttonIcon: "forum"
                            text: "Mascot desktop chat"
                            tooltipText: "Show short ephemeral contextual remarks above Companion while using an already-loaded local model (never saved to chatbox)."
                            checked: AquaMind.ambientMascotEnabled
                            onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.ambientMascotEnabled", checked)
                        }

                        CompactToggle {
                            objectName: "companionAmbientVisualPeek"
                            buttonIcon: "visibility"
                            text: "Visual mascot peek"
                            tooltipText: "Optional (off by default): let a warm local vision model glance at a temporary downscaled screenshot (<=480px) when the screen changes, for richer varied remarks; deleted immediately and never saved."
                            checked: AquaMind.ambientVisualPeek
                            onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.ambientVisualPeek", checked)
                        }

                        CompactToggle {
                            objectName: "companionAmbientOcclusion"
                            buttonIcon: "blur_on"
                            text: "3D occlusion fade"
                            tooltipText: "Softly screen-door dissolve ambient bubbles over app inputs and cursor, clicking straight through; hover Companion to reveal clearly and interact."
                            checked: AquaMind.ambientOcclusionFade
                            onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.ambientOcclusionFade", checked)
                        }

                        CompactToggle {
                            objectName: "companionAmbientClickThrough"
                            buttonIcon: "touch_app"
                            text: "Always click-through"
                            tooltipText: "Keep ambient remarks click-through everywhere, even over empty desktop."
                            checked: AquaMind.ambientBubbleClickThrough
                            onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.ambientBubbleClickThrough", checked)
                        }
                    }
                }
            }
        }

        ColumnLayout {
            id: rightOverviewColumn
            visible: root.isOverviewTab
            Layout.preferredWidth: 1
            Layout.fillWidth: true
            Layout.fillHeight: false
            Layout.alignment: Qt.AlignTop
            spacing: 12

            SettingsCardSection {
                id: behaviorCard
                property bool _preventBentoReparent: true
                Layout.fillWidth: true
                Layout.fillHeight: false
                Layout.alignment: Qt.AlignTop
                settingsTaskSection: "behavior"
                visible: root.isOverviewTab
                expanded: true
                title: Translation.tr("Behavior")
                icon: "sentiment_satisfied"
                SettingsGroup {
                    enabled: Config.ready
                    GridLayout {
                        objectName: "companionBehaviorChoicesGrid"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        columns: behaviorCard.width > 360 ? 2 : 1
                        uniformCellWidths: columns > 1
                        columnSpacing: 14
                        rowSpacing: 8
                        CompactChoice {
                            objectName: "companionPersonality"
                            label: Translation.tr("Personality")
                            description: Translation.tr("Calm moves gently. Balanced feels natural. Energetic reacts with bigger movements and more frequent expressions.")
                            options: root.personalityOptions
                            currentValue: root.preferences.personality
                            onSelected: value => root.setPreference("personality", value)
                        }
                        CompactChoice {
                            objectName: "companionFrequency"
                            label: Translation.tr("Appearance frequency")
                            description: Translation.tr("Scheduled visits last 20 seconds. Your companion stays while you interact or a task is running.")
                            options: root.frequencyOptions
                            currentValue: root.preferences.appearanceFrequency
                            onSelected: value => root.setPreference("appearanceFrequency", value)
                        }
                        CompactChoice {
                            objectName: "companionAmbientLiveliness"
                            label: Translation.tr("Ambient liveliness")
                            description: Translation.tr("Controls how often Companion performs idle props and micro-reactions.")
                            options: [
                                { displayName: Translation.tr("Quiet"), value: "quiet" },
                                { displayName: Translation.tr("Balanced"), value: "balanced" },
                                { displayName: Translation.tr("Lively"), value: "lively" }
                            ]
                            currentValue: root.preferences.ambientLiveliness
                            onSelected: value => root.setPreference("ambientLiveliness", value)
                        }
                    }

                    SettingsDivider {}

                    ToggleGrid {
                        id: companionBehaviorTogglesGrid
                        objectName: "companionBehaviorTogglesGrid"
                        CompactToggle {
                            objectName: "companionMotion"
                            buttonIcon: "animation"
                            text: Translation.tr("Companion animations")
                            tooltipText: Translation.tr("Walk on surfaces, float through open space, and react naturally. Respects the shell motion setting.")
                            checked: root.preferences.animationsEnabled
                            onToggledByUser: checked => root.setPreference("animationsEnabled", checked)
                        }
                        CompactToggle {
                            objectName: "companionExploreFeatures"
                            buttonIcon: "explore"
                            text: Translation.tr("Explore Abyss features")
                            tooltipText: Translation.tr("Occasionally open and explore panels, then close them. Your companion leaves them open when you start using them.")
                            checked: root.preferences.exploreFeatures
                            onToggledByUser: checked => root.setPreference("exploreFeatures", checked)
                        }
                        CompactToggle {
                            objectName: "companionAmbientFocus"
                            buttonIcon: "timer"
                            text: Translation.tr("Follow Focus sessions")
                            tooltipText: Translation.tr("Uses the existing Focus timer; stays quiet during work.")
                            checked: root.preferences.ambientFocusEnabled
                            onToggledByUser: checked => root.setPreference("ambientFocusEnabled", checked)
                        }
                        CompactToggle {
                            objectName: "companionBehaviorTalkClouds"
                            buttonIcon: "chat_bubble"
                            text: Translation.tr("Talk clouds")
                            tooltipText: "Show speech bubbles and quick chat above your companion."
                            checked: AquaMind.talkEnabled
                            onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.talkEnabled", checked)
                        }
                        CompactToggle {
                            objectName: "companionAmbientBattery"
                            buttonIcon: "battery_charging_full"
                            text: "Battery cues"
                            tooltipText: "React subtly when battery gets low or charging starts."
                            checked: root.preferences.ambientBatteryEnabled
                            onToggledByUser: checked => root.setPreference("ambientBatteryEnabled", checked)
                        }
                        CompactToggle {
                            objectName: "companionSoundEffects"
                            buttonIcon: "volume_up"
                            text: Translation.tr("Companion earcons")
                            tooltipText: "Play subtle audio chimes during ambient reactions and voice states."
                            checked: root.preferences.soundEnabled
                            onToggledByUser: checked => root.setPreference("soundEnabled", checked)
                        }
                        CompactToggle {
                            objectName: "companionVoiceAutoSend"
                            buttonIcon: "bolt"
                            text: "Auto-send voice input"
                            tooltipText: "Send dictated voice prompts automatically after transcription."
                            checked: AquaMind.voiceAutoSend
                            onToggledByUser: checked => AquaMind.setVoiceAutoSend(checked)
                        }
                        CompactToggle {
                            objectName: "companionVoiceTts"
                            buttonIcon: "record_voice_over"
                            text: "Spoken replies (TTS)"
                            tooltipText: "Speak Companion chat replies aloud when voice output is enabled."
                            checked: AquaMind.voiceTtsEnabled
                            onToggledByUser: checked => AquaMind.setVoiceTtsEnabled(checked)
                        }
                    }

                    GridLayout {
                        objectName: "companionVoiceDiagnosticsRow"
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        columns: width >= 540 * Appearance.fontSizeScale ? 2 : 1
                        uniformCellWidths: columns > 1
                        columnSpacing: 12
                        rowSpacing: 8

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            spacing: 8

                            Rectangle {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                implicitHeight: 32
                                radius: 10
                                color: SettingsMaterialPreset.controlSurface
                                border.width: 1
                                border.color: SettingsMaterialPreset.controlBorderColor

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: 10
                                    anchors.rightMargin: 10
                                    spacing: 6
                                    MaterialSymbol {
                                        text: (AquaMind.offlineSttReady || AquaMind.cloudSttAvailable) ? "mic" : "mic_off"
                                        iconSize: 16
                                        color: (AquaMind.offlineSttReady || AquaMind.cloudSttAvailable) ? Appearance.colors.colPrimary : Appearance.colors.colError
                                    }
                                    StyledText {
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        wrapMode: Text.WordWrap
                                        font.pixelSize: Appearance.font.pixelSize.smaller
                                        color: SettingsMaterialPreset.textColor
                                        text: {
                                            const sttState = AquaMind.offlineSttReady
                                                ? ("offline (" + AquaMind.offlineSttBackend + ")")
                                                : (AquaMind.cloudSttAvailable
                                                    ? "cloud"
                                                    : (AquaMind.cloudSttBlockedByLocalOnly ? "blocked (local-only)" : "unavailable"));
                                            const ttsState = AquaMind.ttsReady
                                                ? ("ready (" + (AquaMind.voiceLocalOnly ? "local offline" : "cloud/local") + ")")
                                                : "missing";
                                            return "STT: " + sttState + " · TTS: " + ttsState;
                                        }
                                    }
                                }
                            }

                            RippleButton {
                                id: voiceRefreshBtn
                                objectName: "aquaVoiceRefreshButton"
                                Layout.preferredHeight: 32
                                Layout.preferredWidth: voiceRefreshRow.implicitWidth + 18
                                implicitHeight: 32
                                implicitWidth: Layout.preferredWidth
                                buttonRadius: 10
                                colBackground: SettingsMaterialPreset.controlSurface
                                colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                                onClicked: AquaMind.refreshVoiceStatus()
                                StyledToolTip {
                                    extraVisibleCondition: voiceRefreshBtn.hovered
                                    text: "Probe STT & TTS backend readiness"
                                }
                                contentItem: Item {
                                    implicitWidth: voiceRefreshRow.implicitWidth
                                    implicitHeight: voiceRefreshRow.implicitHeight
                                    Row {
                                        id: voiceRefreshRow
                                        anchors.centerIn: parent
                                        spacing: 4
                                        MaterialSymbol {
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: "refresh"
                                            iconSize: 15
                                            color: Appearance.colors.colPrimary
                                        }
                                        StyledText {
                                            anchors.verticalCenter: parent.verticalCenter
                                            verticalAlignment: Text.AlignVCenter
                                            text: "Refresh"
                                            font.pixelSize: Appearance.font.pixelSize.smaller
                                            color: SettingsMaterialPreset.textColor
                                        }
                                    }
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            spacing: 8

                            StyledText {
                                Layout.minimumWidth: 0
                                text: "Local STT URL"
                                color: SettingsMaterialPreset.secondaryTextColor
                                font.pixelSize: Appearance.font.pixelSize.smaller
                            }

                            Rectangle {
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                Layout.minimumWidth: 0
                                implicitWidth: 140
                                implicitHeight: 32
                                radius: 10
                                color: SettingsMaterialPreset.controlSurface
                                border.width: 1
                                border.color: localSttEndpointInput.activeFocus
                                    ? SettingsMaterialPreset.accentBorder
                                    : SettingsMaterialPreset.controlBorderColor

                                StyledTextInput {
                                    id: localSttEndpointInput
                                    objectName: "aquaLocalSttEndpointInput"
                                    property string placeholderText: "http://127.0.0.1:8178/v1/audio/transcriptions"
                                    anchors.fill: parent
                                    anchors.leftMargin: 10
                                    anchors.rightMargin: 10
                                    verticalAlignment: Text.AlignVCenter
                                    clip: true
                                    selectByMouse: true
                                    activeFocusOnTab: true
                                    maximumLength: 240
                                    text: Config.options?.abyss?.companionMind?.localSttEndpoint ?? ""
                                    onAccepted: {
                                        Config.setNestedValue("abyss.companionMind.localSttEndpoint", text.trim());
                                        if (AquaMind.liveModelAutoDetectAllowed)
                                            AquaMind.refreshVoiceStatus();
                                    }
                                    onEditingFinished: {
                                        const nextVal = text.trim();
                                        if (nextVal !== String(Config.options?.abyss?.companionMind?.localSttEndpoint ?? "").trim()) {
                                            Config.setNestedValue("abyss.companionMind.localSttEndpoint", nextVal);
                                            if (AquaMind.liveModelAutoDetectAllowed)
                                                AquaMind.refreshVoiceStatus();
                                        }
                                    }
                                }
                                StyledText {
                                    anchors.fill: localSttEndpointInput
                                    verticalAlignment: Text.AlignVCenter
                                    visible: localSttEndpointInput.text.length === 0
                                    clip: true
                                    text: localSttEndpointInput.placeholderText
                                    color: SettingsMaterialPreset.secondaryTextColor
                                    font.pixelSize: Appearance.font.pixelSize.smaller
                                }
                            }
                        }
                    }

                    StyledText {
                        visible: !AquaMind.offlineSttReady && !AquaMind.cloudSttAvailable
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        font.pixelSize: Appearance.font.pixelSize.smallest
                        color: AquaMind.cloudSttBlockedByLocalOnly ? Appearance.colors.colError : SettingsMaterialPreset.secondaryTextColor
                        text: AquaMind.voiceInstallHint || "Hint: Install whisper-cli + a .ggml model, enter a Local STT HTTP endpoint URL above, or enable Allow cloud voice (STT/TTS) below."
                    }

                    ToggleGrid {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        CompactToggle {
                            objectName: "companionContinuousVoice"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            buttonIcon: "hearing"
                            text: Translation.tr("Continuous voice follow-up")
                            tooltipText: "Automatically listen for a follow-up voice prompt after Companion finishes speaking (opt-in)."
                            checked: AquaMind.continuousVoice
                            onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.continuousVoice", checked)
                        }
                        CompactToggle {
                            objectName: "companionAllowCloudVoice"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            buttonIcon: "cloud_queue"
                            text: Translation.tr("Allow cloud voice (STT/TTS)")
                            tooltipText: "Allow Gemini/Groq/OpenAI speech-to-text and Edge Neural TTS even while Local-only chat is enabled."
                            checked: AquaMind.allowCloudVoice
                            onToggledByUser: checked => {
                                Config.setNestedValue("abyss.companionMind.allowCloudVoice", checked);
                                if (AquaMind.liveModelAutoDetectAllowed)
                                    AquaMind.refreshVoiceStatus();
                            }
                        }
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        columns: width >= 500 * Appearance.fontSizeScale ? 2 : 1
                        uniformCellWidths: columns > 1
                        columnSpacing: 12
                        rowSpacing: 8

                        InlineChoice {
                            objectName: "aquaSttLanguageChoice"
                            Layout.preferredWidth: 1
                            label: "Voice STT language"
                            description: "Preferred speech recognition language"
                            comboMinWidth: 132
                            options: [
                                { displayName: "Auto", value: "auto" },
                                { displayName: "Vietnamese", value: "vi" },
                                { displayName: "English", value: "en" }
                            ]
                            currentValue: String(Config.options?.abyss?.companionMind?.sttLanguage ?? "auto")
                            onSelected: value => Config.setNestedValue("abyss.companionMind.sttLanguage", String(value))
                        }

                        InlineChoice {
                            objectName: "aquaAmbientLanguageChoice"
                            Layout.preferredWidth: 1
                            label: "Commentary language"
                            description: "Ambient mascot commentary language"
                            comboMinWidth: 132
                            options: [
                                { displayName: "Auto", value: "auto" },
                                { displayName: "Vietnamese", value: "vi" },
                                { displayName: "English", value: "en" }
                            ]
                            currentValue: String(Config.options?.abyss?.companionMind?.ambientLanguage ?? "auto")
                            onSelected: value => Config.setNestedValue("abyss.companionMind.ambientLanguage", String(value))
                        }

                        InlineChoice {
                            objectName: "aquaAmbientBubblePlacementChoice"
                            Layout.preferredWidth: 1
                            label: "Ambient anchor"
                            description: "Anchor floating remarks cleanly beside or above Companion"
                            comboMinWidth: 132
                            options: [
                                { displayName: "Beside mascot (auto)", value: "smart" },
                                { displayName: "Beside mascot", value: "side" },
                                { displayName: "Above mascot", value: "above" }
                            ]
                            currentValue: AquaMind.ambientBubblePlacement
                            onSelected: value => Config.setNestedValue("abyss.companionMind.ambientBubblePlacement", String(value))
                        }
                    }
                }
            }

            SettingsCardSection {
                id: proactiveCard
                property bool _preventBentoReparent: true
                Layout.preferredWidth: 1
                Layout.fillWidth: true
                Layout.fillHeight: false
                Layout.alignment: Qt.AlignTop
                settingsTaskSection: "behavior"
                visible: root.isOverviewTab
                expanded: true
                title: "Proactive & Reminders"
                icon: "notifications_active"
                SettingsGroup {
                    enabled: Config.ready

                    GridLayout {
                        objectName: "aquaQuietHoursGrid"
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        columns: Math.min(width > 0 ? width : root.availableRowWidth, root.availableRowWidth) >= 2 * Math.max(proactiveToggle.naturalWidth, 310 * Appearance.fontSizeScale) + columnSpacing ? 2 : 1
                        uniformCellWidths: columns === 2
                        columnSpacing: 12
                        rowSpacing: 8

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            Layout.alignment: Qt.AlignTop
                            spacing: 6
                            CompactToggle {
                                id: proactiveToggle
                                objectName: "aquaEnableProactive"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                buttonIcon: "notifications_active"
                                text: Translation.tr("Allow proactive check-ins and reminders")
                                tooltipText: Translation.tr("Off by default. Pauses during Focus, fullscreen, games, dialogs and quiet hours. Repeatedly ignored offers pause until you interact or the next day.")
                                checked: AquaMind.options.proactiveEnabled === true
                                enabled: AquaMind.options.proactiveEnabled !== undefined
                                onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.proactiveEnabled", checked)
                            }
                            InlineChoice {
                                objectName: "aquaProactiveFrequency"
                                Layout.fillWidth: true
                                Layout.maximumWidth: 350 * Appearance.fontSizeScale
                                Layout.alignment: Qt.AlignLeft | Qt.AlignVCenter
                                label: Translation.tr("Frequency")
                                comboMinWidth: 204
                                description: Translation.tr("Check-ins and reminders")
                                options: [
                                    {
                                        displayName: Translation.tr("Rarely while idle"),
                                        value: "rare"
                                    },
                                    {
                                        displayName: Translation.tr("Occasionally while idle"),
                                        value: "occasional"
                                    },
                                    {
                                        displayName: Translation.tr("Regularly while idle"),
                                        value: "regular"
                                    },
                                    {
                                        displayName: Translation.tr("Often while idle"),
                                        value: "often"
                                    },
                                    {
                                        displayName: Translation.tr("Only when I chat"),
                                        value: "manual"
                                    }
                                ]
                                currentValue: AquaMind.proactive
                                onSelected: value => Config.setNestedValue("abyss.companionMind.proactive", value)
                            }
                        }

                        GridLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            Layout.alignment: Qt.AlignTop
                            columns: Math.min(width > 0 ? width : root.availableRowWidth, root.availableRowWidth) >= quietToggle.naturalWidth + 332 * Appearance.fontSizeScale ? 2 : 1
                            columnSpacing: 12
                            rowSpacing: 6
                            CompactToggle {
                                id: quietToggle
                                objectName: "aquaQuietHoursToggle"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                buttonIcon: "bedtime"
                                text: Translation.tr("Quiet hours")
                                tooltipText: "Pause automatic check-ins and reminders during your quiet hours."
                                checked: AquaMind.options.proactiveQuietEnabled !== false
                                onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.proactiveQuietEnabled", checked)
                            }
                            GridLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.maximumWidth: 320 * Appearance.fontSizeScale
                                Layout.alignment: Qt.AlignLeft | Qt.AlignVCenter
                                columns: Math.min(width > 0 ? width : root.availableRowWidth, root.availableRowWidth) >= 300 * Appearance.fontSizeScale ? 2 : 1
                                uniformCellWidths: columns > 1
                                columnSpacing: 12
                                rowSpacing: 6
                                InlineChoice {
                                    objectName: "aquaQuietHoursStart"
                                    Layout.fillWidth: true
                                    label: "Start"
                                    comboMinWidth: 104
                                    options: [
                                        { displayName: "20:00", value: 1200 },
                                        { displayName: "22:00", value: 1320 },
                                        { displayName: "00:00", value: 0 }
                                    ]
                                    currentValue: AquaMind.options.proactiveQuietStart ?? 1320
                                    onSelected: value => Config.setNestedValue("abyss.companionMind.proactiveQuietStart", value)
                                }
                                InlineChoice {
                                    objectName: "aquaQuietHoursEnd"
                                    Layout.fillWidth: true
                                    label: "End"
                                    comboMinWidth: 104
                                    options: [
                                        { displayName: "06:00", value: 360 },
                                        { displayName: "08:00", value: 480 },
                                        { displayName: "10:00", value: 600 }
                                    ]
                                    currentValue: AquaMind.options.proactiveQuietEnd ?? 480
                                    onSelected: value => Config.setNestedValue("abyss.companionMind.proactiveQuietEnd", value)
                                }
                            }
                        }
                    }

                    SettingsDivider {}

                    ToggleGrid {
                        objectName: "aquaReminderSourcesGrid"

                        CompactToggle {
                            objectName: "aquaPlannerReminders"
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            buttonIcon: "event_upcoming"
                            text: "Read Weekly Planner events"
                            tooltipText: "Use scheduled events from your Alis Weekly Planner for proactive reminders."
                            checked: AquaMind.plannerRemindersEnabled
                            onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.calendarRemindersEnabled", checked)
                            Item {
                                objectName: "aquaCalendarReminders"
                                visible: false
                            }
                        }

                        CompactToggle {
                            objectName: "aquaTodoReminders"
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            buttonIcon: "checklist"
                            text: Translation.tr("Read Todo items for reminders")
                            tooltipText: "Use timed tasks from your Alis Todo list for proactive reminders."
                            checked: AquaMind.todoRemindersEnabled
                            onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.todoRemindersEnabled", checked)
                        }

                        CompactToggle {
                            objectName: "aquaReminderNotifications"
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            buttonIcon: "notifications"
                            text: Translation.tr("Show reminder notifications")
                            tooltipText: Translation.tr("Also send consented reminders to the notification center. Off by default.")
                            checked: AquaMind.reminderNotificationsEnabled
                            onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.reminderNotificationsEnabled", checked)
                        }

                        CompactToggle {
                            objectName: "companionOverviewMemoryOptIn"
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            buttonIcon: "bookmark"
                            text: Translation.tr("Use saved memories with local models")
                            tooltipText: Translation.tr("Only entries you save here are remembered. No automatic extraction from chat. Turning this off stops use and keeps your records available for review or deletion.")
                            checked: AquaMind.memoryEnabled
                            enabled: AquaMind.options.memoryEnabled !== undefined && !AquaMind.busy
                            onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.memoryEnabled", checked)
                        }
                    }

                    SettingsDivider {}

                    GridLayout {
                        objectName: "aquaProactiveQuotaGrid"
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        columns: Math.min(width > 0 ? width : root.availableRowWidth, root.availableRowWidth) >= 360 * Appearance.fontSizeScale ? 2 : 1
                        uniformCellWidths: columns === 2
                        columnSpacing: 12
                        rowSpacing: 8

                        CompactChoice {
                            objectName: "aquaProactiveDailyCap"
                            label: Translation.tr("Daily offer limit")
                            description: Translation.tr("Daily offer limit")
                            options: [
                                { displayName: "2", value: 2 },
                                { displayName: "4", value: 4 },
                                { displayName: "6", value: 6 },
                                { displayName: "10", value: 10 }
                            ]
                            currentValue: AquaMind.options.proactiveDailyCap ?? 6
                            onSelected: value => Config.setNestedValue("abyss.companionMind.proactiveDailyCap", value)
                        }

                        CompactChoice {
                            objectName: "aquaProactiveEventCap"
                            label: Translation.tr("Limit for each kind of offer")
                            description: Translation.tr("Limit for each kind of offer")
                            options: [
                                { displayName: "1", value: 1 },
                                { displayName: "2", value: 2 },
                                { displayName: "3", value: 3 }
                            ]
                            currentValue: AquaMind.options.proactiveEventCap ?? 3
                            onSelected: value => Config.setNestedValue("abyss.companionMind.proactiveEventCap", value)
                        }
                    }
                }
            }

            SettingsCardSection {
                id: dialoguePrivacyCard
                property bool _preventBentoReparent: true
                Layout.preferredWidth: 1
                Layout.fillWidth: true
                Layout.fillHeight: false
                Layout.alignment: Qt.AlignTop
                settingsTaskSection: "behavior"
                visible: root.isOverviewTab
                expanded: true
                title: "Dialogue & Context"
                icon: "mood"
                SettingsGroup {
                    enabled: Config.ready

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: 8
                        CompactToggle {
                            objectName: "aquaDialogueConsent"
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            buttonIcon: "mood"
                            text: Translation.tr("Personalize local dialogue")
                            tooltipText: Translation.tr("Use your chosen tone and today's explicit check-in for local replies. Familiarity is your choice. No relationship score, penalties for absence or pressure to return.")
                            checked: AquaMind.options.bondEnabled === true
                            enabled: AquaMind.options.bondEnabled !== undefined
                            onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.bondEnabled", checked)
                        }
                        CompactIconButton {
                            objectName: "aquaResetDialogue"
                            iconName: "restart_alt"
                            tooltipText: Translation.tr("Reset dialogue preferences")
                            onClicked: AquaMind.resetDialogue()
                        }
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        columns: dialoguePrivacyCard.width >= 440 ? 2 : 1
                        uniformCellWidths: columns > 1
                        columnSpacing: 12
                        rowSpacing: 8

                        CompactChoice {
                            objectName: "aquaDialogueTone"
                            label: Translation.tr("Dialogue tone")
                            description: Translation.tr("Dialogue tone")
                            options: [
                                { displayName: Translation.tr("Gentle"), value: "gentle" },
                                { displayName: Translation.tr("Witty"), value: "witty" },
                                { displayName: Translation.tr("Concise"), value: "concise" }
                            ]
                            currentValue: AquaMind.options.dialogueTone ?? "gentle"
                            onSelected: value => Config.setNestedValue("abyss.companionMind.dialogueTone", value)
                        }

                        CompactChoice {
                            objectName: "aquaDialogueFamiliarity"
                            label: Translation.tr("Familiarity")
                            description: Translation.tr("Familiarity")
                            options: [
                                { displayName: Translation.tr("Neutral"), value: "neutral" },
                                { displayName: Translation.tr("Familiar coworker"), value: "familiar" }
                            ]
                            currentValue: AquaMind.options.familiarity ?? "neutral"
                            onSelected: value => Config.setNestedValue("abyss.companionMind.familiarity", value)
                        }
                    }

                    SettingsDivider {}

                    ToggleGrid {

                        CompactToggle {
                            objectName: "companionWindowContext"
                            buttonIcon: "web_asset"
                            text: "Active window awareness"
                            tooltipText: "Allow Companion to observe the focused application title when permitted."
                            checked: root.preferences.contextEnabled
                            onToggledByUser: checked => root.setPreference("contextEnabled", checked)
                        }

                        CompactToggle {
                            objectName: "companionFocusContext"
                            buttonIcon: "self_improvement"
                            text: "Share active window app"
                            tooltipText: "Share the focused application category (editor, terminal, browser) with Companion."
                            checked: root.preferences.contextFocusEnabled
                            onToggledByUser: checked => root.setPreference("contextFocusEnabled", checked)
                        }

                        CompactToggle {
                            objectName: "companionOverviewContextAi"
                            buttonIcon: "psychology"
                            text: Translation.tr("Share Alis AI activity")
                            tooltipText: Translation.tr("Only working, waiting for approval and finished. No prompts, replies, tools or permission grants.")
                            enabled: root.preferences.contextEnabled
                            checked: root.preferences.contextAiEnabled
                            onToggledByUser: checked => root.setPreference("contextAiEnabled", checked)
                        }

                        CompactToggle {
                            objectName: "companionOverviewAutoRouting"
                            buttonIcon: "alt_route"
                            text: "Auto model routing"
                            tooltipText: "Automatically route quick actions and deep reasoning across configured models."
                            checked: Config.options?.abyss?.companionMind?.autoModelRoutingEnabled !== false
                            onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.autoModelRoutingEnabled", checked)
                        }
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        columns: dialoguePrivacyCard.width >= 440 ? 2 : 1
                        uniformCellWidths: columns > 1
                        columnSpacing: 12
                        rowSpacing: 8

                        InlineChoice {
                            objectName: "companionOverviewIdleUnload"
                            Layout.fillWidth: true
                            label: "Idle unload"
                            comboMinWidth: 96
                            options: AquaMind.llmIdleUnloadOptions
                            currentValue: AquaMind.llmIdleUnloadMinutes
                            onSelected: value => AquaMind.setLlmIdleUnloadMinutes(Number(value))
                        }

                        InlineChoice {
                            objectName: "companionOverviewScreenshotRetention"
                            Layout.fillWidth: true
                            label: "Screenshots"
                            comboMinWidth: 96
                            options: AquaMind.screenshotRetentionOptions
                            currentValue: AquaMind.screenshotRetentionDays
                            onSelected: value => AquaMind.setScreenshotRetentionDays(Number(value))
                        }
                    }
                }
            }
        }

        SettingsCardSection {
            id: aiCard
            property bool _preventBentoReparent: true
            Layout.columnSpan: unifiedOverviewGrid.columns
            Layout.preferredWidth: 1
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            settingsTaskSection: "ai"
            visible: !root.isOverviewTab
            expanded: true
            showHeader: !root.embedded
            flatEmbedded: root.embedded
            title: Translation.tr("AI")
            icon: "chat"
            SettingsGroup {
                objectName: "aquaAiSettingsGroup"
                spacing: 0

                Flickable {
                    id: embeddedAiFlickable
                    objectName: "aquaEmbeddedAiFlickable"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    readonly property bool _boundedEmbedded: root.embedded && root.targetEmbeddedHeight > 0
                    readonly property real _availEmbeddedHeight: Math.max(180, root.targetEmbeddedHeight - aiCard.chromeImplicitHeight - SettingsMaterialPreset.groupPadding * 2)
                    readonly property real _nonStorageOverhead: {
                        const sp = embeddedAiInnerCol.spacing;
                        let total = 0;
                        let visCount = 0;
                        const parts = [
                            aiModelGrid,
                            dualModelRoutingGrid,
                            aiSlidersGrid,
                            aiDesktopAccessGrid,
                            capabilityReadinessStrip,
                            storageFoldersRow
                        ];
                        for (let i = 0; i < parts.length; ++i) {
                            const it = parts[i];
                            if (it && it.visible) {
                                total += it.implicitHeight;
                                visCount += 1;
                            }
                        }
                        return total + visCount * sp + 56;
                    }
                    readonly property real _storageListBudget: Math.max(168, _availEmbeddedHeight - _nonStorageOverhead)
                    implicitHeight: _boundedEmbedded
                        ? _availEmbeddedHeight
                        : embeddedAiInnerCol.implicitHeight
                    Layout.preferredHeight: implicitHeight
                    contentWidth: width
                    contentHeight: embeddedAiInnerCol.implicitHeight
                    clip: _boundedEmbedded
                    boundsBehavior: Flickable.StopAtBounds
                    interactive: _boundedEmbedded && contentHeight > height + 1
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AlwaysOff; visible: false; width: 0 }
                    ScrollBar.horizontal: ScrollBar { policy: ScrollBar.AlwaysOff; visible: false; height: 0 }

                    WheelHandler {
                        enabled: embeddedAiFlickable._boundedEmbedded && embeddedAiFlickable.contentHeight > embeddedAiFlickable.height + 1
                        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                        onWheel: event => {
                            const maxY = Math.max(0, embeddedAiFlickable.contentHeight - embeddedAiFlickable.height);
                            embeddedAiFlickable.contentY = Math.max(0, Math.min(maxY, embeddedAiFlickable.contentY - event.angleDelta.y * 0.5));
                            event.accepted = true;
                        }
                    }

                    ColumnLayout {
                        id: embeddedAiInnerCol
                        width: embeddedAiFlickable.width
                        spacing: root.embedded ? 4 : SettingsMaterialPreset.groupSpacing

                // ROW 1: Talk Clouds + Allow Cloud Models (Left) | Primary Model Selector + Alias Button (Right)
                GridLayout {
                    id: aiModelGrid
                    objectName: "aquaAiModelGrid"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    columns: (!root.embedded && root.availableRowWidth > 520) || (root.embedded && root.availableRowWidth > 640) ? 2 : 1
                    uniformCellWidths: false
                    columnSpacing: root.embedded ? 10 : 14
                    rowSpacing: root.embedded ? 4 : 6

                    RowLayout {
                        id: primaryModelPolicyRow
                        Layout.fillWidth: aiModelGrid.columns === 1
                        Layout.preferredWidth: aiModelGrid.columns === 1 ? -1 : implicitWidth
                        Layout.minimumWidth: 0
                        Layout.alignment: Qt.AlignVCenter
                        spacing: 8
                        CompactToggle {
                            objectName: "aquaTalkClouds"
                            Layout.fillWidth: true
                            Layout.preferredWidth: naturalWidth
                            Layout.minimumWidth: 0
                            buttonIcon: "chat_bubble"
                            text: Translation.tr("Talk clouds")
                            tooltipText: "Show speech bubbles and quick chat above your companion."
                            checked: AquaMind.talkEnabled
                            onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.talkEnabled", checked)
                        }
                        CompactToggle {
                            objectName: "aquaAllowCloudModels"
                            Layout.fillWidth: true
                            Layout.preferredWidth: naturalWidth
                            Layout.minimumWidth: 0
                            buttonIcon: "cloud"
                            text: Translation.tr("Allow cloud models")
                            tooltipText: "Keep off to restrict Companion strictly to verified local models."
                            checked: !AquaMind.localOnly
                            onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.localOnly", !checked)
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        Layout.alignment: Qt.AlignVCenter
                        spacing: 8
                        StyledComboBox {
                            objectName: "aquaCompanionModelSelector"
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 80
                            popupMinimumWidth: 320
                            model: AquaMind.selectableModels
                            textRole: "label"
                            currentIndex: Math.max(0, AquaMind.selectableModels.findIndex(item => item.name === String(Config.options?.abyss?.companionMind?.model ?? "")))
                            displayText: {
                                if (currentIndex >= 0 && currentIndex < AquaMind.selectableModels.length) {
                                    const item = AquaMind.selectableModels[currentIndex];
                                    const s = String(item?.label || item?.rawLabel || item?.name || "").trim();
                                    if (s.length > 0 && !s.startsWith("[object ") && !s.startsWith("QObject("))
                                        return s;
                                }
                                return "Use the AI tab model";
                            }
                            onActivated: index => {
                                const item = AquaMind.selectableModels[index];
                                if (item)
                                    AquaMind.selectModel(item);
                            }
                        }
                        CompactIconButton {
                            objectName: "aquaRefreshModelsButton"
                            visible: false
                            width: 0
                            height: 0
                            implicitWidth: 0
                            implicitHeight: 0
                            Layout.preferredWidth: 0
                            Layout.minimumWidth: 0
                            Layout.maximumWidth: 0
                            iconName: "sync"
                            enabled: !AquaMind.refreshingModels
                            tooltipText: "Auto-detect & refresh available models"
                            onClicked: AquaMind.refreshAvailableModels(true)
                        }
                        CompactIconButton {
                            objectName: "aquaClearConversation"
                            visible: false
                            width: 0
                            height: 0
                            implicitWidth: 0
                            implicitHeight: 0
                            Layout.preferredWidth: 0
                            Layout.minimumWidth: 0
                            Layout.maximumWidth: 0
                            iconName: "delete_sweep"
                            tooltipText: Translation.tr("Clear conversation")
                            onClicked: AquaMind.clearConversation()
                        }
                    }
                }

                // ROW 1B: Dual-Model Auto-Routing (UI Action vs Deep Thinking), MTP Auto-Optimization, Unload & Screenshot Retention
                GridLayout {
                    id: dualModelRoutingGrid
                    objectName: "aquaDualModelRoutingGrid"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    columns: (!root.embedded && root.availableRowWidth >= 2 * Math.max(routingPolicyRow.implicitWidth, 320) + columnSpacing) ? 2 : 1
                    uniformCellWidths: columns > 1
                    columnSpacing: root.embedded ? 10 : 14
                    rowSpacing: root.embedded ? 4 : 6

                    RowLayout {
                        id: routingPolicyRow
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        Layout.alignment: Qt.AlignVCenter
                        spacing: 8
                        CompactToggle {
                            objectName: "aquaAutoModelRoutingToggle"
                            Layout.fillWidth: true
                            Layout.preferredWidth: naturalWidth
                            Layout.minimumWidth: 0
                            buttonIcon: "alt_route"
                            text: "Auto-route"
                            tooltipText: "Automatically route desktop/UI commands to your fast Action model (or {REASON:imedium}) and deep reasoning prompts to your Deep Thinking model (or {REASON:xhigh} / {REASON:einstein})."
                            checked: AquaMind.autoModelRoutingEnabled
                            onToggledByUser: checked => AquaMind.setAutoModelRoutingEnabled(checked)
                        }
                        CompactToggle {
                            objectName: "aquaMtpOptimizeToggle"
                            Layout.fillWidth: true
                            Layout.preferredWidth: naturalWidth
                            Layout.minimumWidth: 0
                            buttonIcon: "speed"
                            text: "MTP Auto-Optimize"
                            tooltipText: "Automatically set repetition_penalty = 1.0 and temperature <= 0.8 when running Multi-Token Prediction (MTP) GGUF models."
                            checked: AquaMind.mtpOptimizeEnabled
                            onToggledByUser: checked => AquaMind.setMtpOptimizeEnabled(checked)
                        }
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        columns: root.availableRowWidth >= 420 ? 2 : 1
                        uniformCellWidths: columns > 1
                        columnSpacing: 8
                        rowSpacing: 6
                        StyledComboBox {
                            objectName: "aquaActionModelSelector"
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 80
                            popupMinimumWidth: 300
                            enabled: AquaMind.autoModelRoutingEnabled && !AquaMind.busy
                            model: AquaMind.actionSelectableModels
                            textRole: "label"
                            currentIndex: Math.max(0, AquaMind.actionSelectableModels.findIndex(item => item.name === AquaMind.configuredActionModel))
                            displayText: "UI Action: " + (AquaMind.configuredActionModel.length > 0 ? AquaMind.actionModelLabel : "Auto")
                            onActivated: index => {
                                const item = AquaMind.actionSelectableModels[index];
                                if (item)
                                    AquaMind.selectActionModel(item);
                            }
                        }
                        StyledComboBox {
                            objectName: "aquaThinkingModelSelector"
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 80
                            popupMinimumWidth: 300
                            enabled: AquaMind.autoModelRoutingEnabled && !AquaMind.busy
                            model: AquaMind.thinkingSelectableModels
                            textRole: "label"
                            currentIndex: Math.max(0, AquaMind.thinkingSelectableModels.findIndex(item => item.name === AquaMind.configuredThinkingModel))
                            displayText: "Deep Thinking: " + (AquaMind.configuredThinkingModel.length > 0 ? AquaMind.thinkingModelLabel : "Auto")
                            onActivated: index => {
                                const item = AquaMind.thinkingSelectableModels[index];
                                if (item)
                                    AquaMind.selectThinkingModel(item);
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        Layout.alignment: Qt.AlignVCenter
                        spacing: 8
                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 60
                            implicitWidth: 100
                            implicitHeight: 34
                            radius: 10
                            color: Appearance.colors.colLayer2
                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                spacing: 6
                                MaterialSymbol {
                                    text: AquaMind.dualModelActive ? "hub" : (AquaMind.currentModelIsPlusIq ? "psychology" : "smart_toy")
                                    iconSize: 16
                                    color: Appearance.colors.colPrimary
                                }
                                StyledText {
                                    objectName: "aquaDualModelRouteStatus"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    elide: Text.ElideRight
                                    text: AquaMind.compactRoutingSummaryLabel
                                    font.pixelSize: Appearance.font.pixelSize.smaller
                                    color: Appearance.colors.colSubtext
                                }
                            }
                            MouseArea {
                                id: routeStatusHover
                                anchors.fill: parent
                                hoverEnabled: true
                                acceptedButtons: Qt.NoButton
                            }
                            StyledToolTip {
                                text: AquaMind.routingSummaryLabel + " · " + AquaMind.mtpStatusLabel
                                extraVisibleCondition: routeStatusHover.containsMouse
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        Layout.alignment: Qt.AlignVCenter
                        spacing: 8
                        StyledComboBox {
                            objectName: "aquaLlmIdleUnloadSelector"
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 80
                            popupMinimumWidth: 160
                            model: AquaMind.llmIdleUnloadOptions
                            textRole: "displayName"
                            settingsSearchLabel: "Auto-unload idle LLM"
                            settingsSearchDescription: "Automatically unload local LLM models from memory after idle timeout"
                            currentIndex: Math.max(0, AquaMind.llmIdleUnloadOptions.findIndex(item => Number(item.value) === AquaMind.llmIdleUnloadMinutes))
                            displayText: "Unload: " + (AquaMind.llmIdleUnloadMinutes > 0 ? (AquaMind.llmIdleUnloadMinutes + "m") : "Never")
                            onActivated: index => {
                                const item = AquaMind.llmIdleUnloadOptions[index];
                                if (item)
                                    AquaMind.setLlmIdleUnloadMinutes(item.value);
                            }
                        }
                        StyledComboBox {
                            objectName: "aquaScreenshotRetentionSelector"
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 80
                            popupMinimumWidth: 160
                            model: AquaMind.screenshotRetentionOptions
                            textRole: "displayName"
                            settingsSearchLabel: "Screenshot auto-delete retention"
                            settingsSearchDescription: "Automatically delete saved companion screenshots older than 7, 14, 30, or 90 days"
                            currentIndex: Math.max(0, AquaMind.screenshotRetentionOptions.findIndex(item => Number(item.value) === AquaMind.screenshotRetentionDays))
                            displayText: "Screenshots: " + AquaMind.screenshotRetentionDays + "d"
                            onActivated: index => {
                                const item = AquaMind.screenshotRetentionOptions[index];
                                if (item)
                                    AquaMind.setScreenshotRetentionDays(item.value);
                            }
                        }
                    }
                }

                // ROW 1C: Combined 1-Row 2-Sliders (Thinking Effort Slider + Temperature Slider)
                GridLayout {
                    id: aiSlidersGrid
                    objectName: "aquaSlidersGrid"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    columns: root.availableRowWidth > (root.embedded ? 460 : 540) ? 2 : 1
                    uniformCellWidths: columns > 1
                    columnSpacing: root.embedded ? 10 : 14
                    rowSpacing: root.embedded ? 4 : 6

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        Layout.alignment: Qt.AlignVCenter
                        spacing: 8
                        StyledText {
                            visible: AquaMind.thinkingSupported
                            Layout.fillWidth: false
                            Layout.minimumWidth: 0
                            text: "Thinking effort"
                            color: Appearance.colors.colSubtext
                            font.pixelSize: Appearance.font.pixelSize.smaller
                        }
                        RippleButton {
                            id: settingsEffortAutoBtn
                            objectName: "aquaSettingsEffortAuto"
                            visible: AquaMind.thinkingSupported
                            enabled: AquaMind.thinkingSupported && !AquaMind.busy
                            implicitWidth: 48
                            implicitHeight: 28
                            buttonRadius: 8
                            toggled: AquaMind.thinkingEffort === "auto"
                            colBackground: SettingsMaterialPreset.controlSurface
                            colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                            colBackgroundToggled: SettingsMaterialPreset.pillSelectedColor
                            colBackgroundToggledHover: SettingsMaterialPreset.pillSelectedHoverColor
                            onClicked: AquaMind.setThinkingEffort(AquaMind.thinkingEffort === "auto" ? "off" : "auto")
                            StyledToolTip {
                                extraVisibleCondition: settingsEffortAutoBtn.buttonHovered
                                text: AquaMind.thinkingRouterInstalled
                                    ? "Auto-adjust effort via local " + AquaMind.thinkingRouterModelLabel + " (ONNX CPU)"
                                    : "Auto-adjust effort via weighted prompt scoring (install mmBERT ONNX below)"
                            }
                            contentItem: Item {
                                anchors.fill: parent
                                StyledText {
                                    anchors.centerIn: parent
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: "Auto"
                                    font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                    font.weight: settingsEffortAutoBtn.toggled ? Font.DemiBold : Font.Normal
                                    color: settingsEffortAutoBtn.toggled
                                        ? SettingsMaterialPreset.pillSelectedTextColor
                                        : SettingsMaterialPreset.secondaryTextColor
                                }
                            }
                        }
                        Rectangle {
                            id: settingsEffortSlider
                            objectName: "aquaCompanionThinkingEffort"
                            visible: AquaMind.thinkingSupported
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 80
                            implicitWidth: 150
                            implicitHeight: 40
                            radius: 10
                            color: SettingsMaterialPreset.controlSurface
                            border.width: 1
                            border.color: SettingsMaterialPreset.controlBorderColor
                            opacity: AquaMind.thinkingEffort === "auto" ? 0.55 : 1.0
                            enabled: AquaMind.thinkingSupported && !AquaMind.busy
                            readonly property int stepCount: Math.max(1, settingsEffortRepeater.count)
                            readonly property real stepSlotWidth: Math.max(16, (width - 12) / stepCount)
                            readonly property int activeStepIndex: Math.max(0, AquaMind.thinkingLevels.findIndex(level => level.value === AquaMind.effectiveThinkingEffort || (level.value === "off" && AquaMind.effectiveThinkingEffort === "instant") || (level.value === "instant" && AquaMind.effectiveThinkingEffort === "off")))
                            property real animatedStepIndex: activeStepIndex
                            Behavior on animatedStepIndex {
                                enabled: root.visible && AquaMind.liveModelAutoDetectAllowed
                                NumberAnimation {
                                    duration: 140
                                    easing.type: Easing.OutCubic
                                }
                            }
                            function applyEffortAtX(localX): bool {
                                const levels = AquaMind.thinkingLevels ?? [];
                                if (levels.length <= 1 || !enabled)
                                    return false;
                                const pad = 6 + stepSlotWidth * 0.5;
                                const trackW = Math.max(1, width - 12 - stepSlotWidth);
                                const ratio = Math.max(0, Math.min(1, (localX - pad) / trackW));
                                const idx = Math.max(0, Math.min(levels.length - 1, Math.round(ratio * (levels.length - 1))));
                                const item = levels[idx];
                                if (item && item.value !== undefined) {
                                    AquaMind.setThinkingEffort(item.value);
                                    return true;
                                }
                                return false;
                            }
                            Rectangle {
                                id: settingsEffortTrackBg
                                x: 6 + Math.round(settingsEffortSlider.stepSlotWidth * 0.5)
                                y: 11
                                width: Math.max(0, settingsEffortSlider.width - 12 - settingsEffortSlider.stepSlotWidth)
                                height: 4
                                radius: 2
                                color: Qt.alpha(Appearance.colors.colOnLayer1, 0.14)
                            }
                            Rectangle {
                                x: settingsEffortTrackBg.x
                                y: settingsEffortTrackBg.y
                                width: AquaMind.thinkingEffort === "auto" ? 0 : (settingsEffortSlider.stepCount > 1 ? Math.round(settingsEffortTrackBg.width * (settingsEffortSlider.animatedStepIndex / (settingsEffortSlider.stepCount - 1))) : 0)
                                height: 4
                                radius: 2
                                color: Appearance.colors.colPrimary
                            }
                            Rectangle {
                                id: settingsEffortThumb
                                objectName: "aquaSettingsEffortThumb"
                                visible: AquaMind.thinkingEffort !== "auto"
                                z: 5
                                width: 12
                                height: 12
                                radius: 6
                                x: 6 + Math.round((settingsEffortSlider.animatedStepIndex + 0.5) * settingsEffortSlider.stepSlotWidth - width / 2)
                                y: 7
                                color: Appearance.colors.colPrimary
                                border.width: 2
                                border.color: Appearance.colors.colOnPrimary
                            }
                            Repeater {
                                id: settingsEffortRepeater
                                model: AquaMind.thinkingLevels
                                RippleButton {
                                    id: settingsEffortStep
                                    required property var modelData
                                    required property int index
                                    objectName: "aquaSettingsEffortOption-" + String(modelData.value)
                                    readonly property string shortLabel: modelData.value === "auto" ? "Auto" : (modelData.value === "instant" || modelData.value === "off") ? "Inst" : modelData.value === "low" ? "Low" : modelData.value === "medium" ? "Med" : modelData.value === "high" ? "High" : modelData.value === "xhigh" ? "XHigh" : "Max"
                                    readonly property bool isSelected: AquaMind.thinkingEffort !== "auto" && index === settingsEffortSlider.activeStepIndex
                                    x: 6 + Math.round(index * settingsEffortSlider.stepSlotWidth)
                                    y: 3
                                    width: Math.max(16, Math.round(settingsEffortSlider.stepSlotWidth))
                                    height: 32
                                    implicitWidth: 24
                                    implicitHeight: 32
                                    buttonRadius: 7
                                    colBackground: "transparent"
                                    colBackgroundHover: Qt.alpha(Appearance.colors.colPrimary, 0.10)
                                    moveAction: event => {
                                        if (settingsEffortStep.down) {
                                            settingsEffortStep.suppressClickOnRelease = true;
                                            settingsEffortSlider.applyEffortAtX(settingsEffortStep.x + event.x);
                                        }
                                    }
                                    onClicked: AquaMind.setThinkingEffort(modelData.value)
                                    StyledToolTip {
                                        extraVisibleCondition: settingsEffortStep.buttonHovered
                                        text: "Thinking effort: " + String(settingsEffortStep.modelData.label)
                                    }
                                    contentItem: Item {
                                        Rectangle {
                                            anchors.horizontalCenter: parent.horizontalCenter
                                            y: 6
                                            width: 8
                                            height: 8
                                            radius: 4
                                            visible: !settingsEffortStep.isSelected
                                            color: (AquaMind.thinkingEffort !== "auto" && settingsEffortStep.index <= settingsEffortSlider.activeStepIndex) ? Qt.alpha(Appearance.colors.colPrimary, 0.68) : Appearance.colors.colLayer3
                                            border.width: 1
                                            border.color: Qt.alpha(Appearance.colors.colOnLayer1, 0.28)
                                        }
                                        StyledText {
                                            anchors.horizontalCenter: parent.horizontalCenter
                                            y: 18
                                            height: 12
                                            text: settingsEffortStep.shortLabel
                                            horizontalAlignment: Text.AlignHCenter
                                            verticalAlignment: Text.AlignVCenter
                                            font.pixelSize: Appearance.font.pixelSize.smallest - 3
                                            font.weight: settingsEffortStep.isSelected ? Font.DemiBold : Font.Normal
                                            color: settingsEffortStep.isSelected ? Appearance.colors.colPrimary : Appearance.colors.colSubtext
                                        }
                                    }
                                }
                            }
                        }
                        Rectangle {
                            visible: !AquaMind.thinkingSupported
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 60
                            implicitWidth: 120
                            implicitHeight: 38
                            radius: 10
                            color: Appearance.colors.colLayer2
                            RowLayout {
                                id: privacyRow
                                anchors.fill: parent
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                spacing: 6
                                MaterialSymbol {
                                    text: AquaMind.localOnly ? "verified_user" : "cloud_done"
                                    iconSize: 17
                                    color: Appearance.colors.colPrimary
                                }
                                StyledText {
                                    objectName: "aquaAiPrivacyStatus"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    elide: Text.ElideRight
                                    text: AquaMind.localOnly ? "Local models only" : "Cloud & local models"
                                    font.pixelSize: Appearance.font.pixelSize.smaller
                                    color: Appearance.colors.colSubtext
                                }
                            }
                            MouseArea {
                                id: privacyHover
                                anchors.fill: parent
                                hoverEnabled: true
                                acceptedButtons: Qt.NoButton
                            }
                            StyledToolTip {
                                text: (AquaMind.localOnly ? "Local only" : "Cloud models allowed") + " · " + Translation.tr("Providers and connections are shared with AI settings.")
                                extraVisibleCondition: privacyHover.containsMouse
                            }
                        }
                    }

                    Rectangle {
                        id: aquaTemperatureRow
                        objectName: "aquaTemperatureRow"
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        implicitHeight: 40
                        radius: 10
                        color: SettingsMaterialPreset.controlSurface
                        border.width: 1
                        border.color: SettingsMaterialPreset.controlBorderColor
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 10
                            anchors.rightMargin: 10
                            spacing: 8
                            MaterialSymbol {
                                text: "device_thermostat"
                                iconSize: 17
                                color: Appearance.colors.colPrimary
                                Layout.alignment: Qt.AlignVCenter
                            }
                            StyledText {
                                text: Translation.tr("Temperature")
                                color: SettingsMaterialPreset.textColor
                                font.pixelSize: Appearance.font.pixelSize.smaller
                                font.weight: Font.DemiBold
                                Layout.alignment: Qt.AlignVCenter
                            }
                            StyledSlider {
                                id: aquaTemperatureSlider
                                objectName: "aquaTemperatureSlider"
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                Layout.minimumWidth: 64
                                Layout.alignment: Qt.AlignVCenter
                                configuration: StyledSlider.Configuration.S
                                from: 0.0
                                to: 2.0
                                stepSize: 0.05
                                value: Math.max(0.0, Math.min(2.0, AquaMind.temperature))
                                tooltipContent: Translation.tr("Temperature") + ": " + Number(value).toFixed(2) + " (sent in API request body)"
                                settingsSearchLabel: Translation.tr("Temperature")
                                settingsSearchDescription: "Controls randomness and creativity of Companion responses"
                                onMoved: AquaMind.setTemperature(value)
                            }
                            Rectangle {
                                Layout.preferredWidth: 44
                                Layout.preferredHeight: 24
                                radius: 7
                                color: SettingsMaterialPreset.pillSelectedColor
                                Layout.alignment: Qt.AlignVCenter
                                StyledText {
                                    anchors.centerIn: parent
                                    objectName: "aquaTemperatureValueText"
                                    text: Number(AquaMind.temperature).toFixed(2)
                                    color: SettingsMaterialPreset.pillSelectedTextColor
                                    font.pixelSize: Appearance.font.pixelSize.smaller
                                    font.weight: Font.DemiBold
                                }
                            }
                            RippleButton {
                                id: tempResetBtn
                                objectName: "aquaTemperatureResetButton"
                                visible: AquaMind.hasCustomTemperature
                                Layout.preferredWidth: 44
                                Layout.preferredHeight: 24
                                implicitWidth: 44
                                implicitHeight: 24
                                buttonRadius: 7
                                colBackground: SettingsMaterialPreset.cardColor
                                colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                                onClicked: AquaMind.resetTemperature()
                                StyledToolTip {
                                    extraVisibleCondition: tempResetBtn.hovered
                                    text: "Reset temperature to model default (Auto)"
                                }
                                contentItem: Item {
                                    anchors.fill: parent
                                    StyledText {
                                        anchors.centerIn: parent
                                        text: "Auto"
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                        color: SettingsMaterialPreset.secondaryTextColor
                                    }
                                }
                            }
                        }
                    }
                }

                Rectangle {
                    id: autoThinkingRouterRow
                    objectName: "aquaAutoThinkingRouterRow"
                    visible: AquaMind.thinkingSupported && AquaMind.thinkingEffort === "auto"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    implicitHeight: 38
                    radius: 10
                    color: SettingsMaterialPreset.controlSurface
                    border.width: 1
                    border.color: SettingsMaterialPreset.controlBorderColor
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 10
                        anchors.rightMargin: 10
                        spacing: 8
                        MaterialSymbol {
                            text: AquaMind.thinkingRouterInstalling ? "downloading" : (AquaMind.thinkingRouterInstalled ? "neurology" : "tune")
                            iconSize: 17
                            color: Appearance.colors.colPrimary
                            Layout.alignment: Qt.AlignVCenter
                        }
                        StyledText {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            elide: Text.ElideRight
                            font.pixelSize: Appearance.font.pixelSize.smaller
                            color: SettingsMaterialPreset.secondaryTextColor
                            text: AquaMind.thinkingRouterInstalling
                                ? "Installing mmBERT ONNX router…"
                                : AquaMind.thinkingRouterStatusError.length > 0
                                    ? AquaMind.thinkingRouterStatusError
                                    : AquaMind.thinkingRouterInstalled
                                        ? "Auto router · mmBERT ONNX ready (CPU)"
                                        : "Auto router · Weighted fallback (mmBERT optional)"
                        }
                        RippleButton {
                            id: thinkingRouterActionBtn
                            objectName: "aquaAutoThinkingRouterAction"
                            visible: !AquaMind.thinkingRouterInstalling
                            enabled: !AquaMind.thinkingRouterInstalling
                            implicitWidth: actionBtnContent.implicitWidth + 18
                            implicitHeight: 26
                            buttonRadius: 7
                            toggled: !AquaMind.thinkingRouterInstalled
                            colBackground: SettingsMaterialPreset.cardColor
                            colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                            colBackgroundToggled: SettingsMaterialPreset.pillSelectedColor
                            colBackgroundToggledHover: SettingsMaterialPreset.pillSelectedHoverColor
                            onClicked: {
                                if (AquaMind.thinkingRouterInstalled)
                                    AquaMind.uninstallThinkingRouter();
                                else
                                    AquaMind.installThinkingRouter();
                            }
                            contentItem: Item {
                                anchors.fill: parent
                                Row {
                                    id: actionBtnContent
                                    anchors.centerIn: parent
                                    spacing: 4
                                    MaterialSymbol {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: AquaMind.thinkingRouterInstalled ? "delete" : "download"
                                        iconSize: 14
                                        color: AquaMind.thinkingRouterInstalled ? SettingsMaterialPreset.secondaryTextColor : SettingsMaterialPreset.pillSelectedTextColor
                                    }
                                    StyledText {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: AquaMind.thinkingRouterInstalled ? "Remove" : "Install ML (~260 MB)"
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                        font.weight: Font.DemiBold
                                        color: AquaMind.thinkingRouterInstalled ? SettingsMaterialPreset.secondaryTextColor : SettingsMaterialPreset.pillSelectedTextColor
                                    }
                                }
                            }
                        }
                    }
                }

                // ROW 5: Unified Full Desktop & App Access (merged Desktop Agent) + Share Alis AI Activity
                GridLayout {
                    id: aiDesktopAccessGrid
                    objectName: "aquaDialogueGrid"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    columns: root.availableRowWidth > 560 ? 2 : 1
                    uniformCellWidths: columns > 1
                    columnSpacing: root.embedded ? 10 : 14
                    rowSpacing: root.embedded ? 4 : 6

                    CompactToggle {
                        objectName: "companionContext"
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        buttonIcon: "admin_panel_settings"
                        text: Translation.tr("Full Desktop & App Access")
                        tooltipText: Translation.tr("Allow Companion full access to Apps, Desktop & User data, on-screen info, desktop edits, and scripts.")
                        checked: root.preferences.contextEnabled && AquaMind.agentToolsEnabled
                        onToggledByUser: checked => {
                            root.setPreference("contextEnabled", checked);
                            root.setPreference("contextFocusEnabled", checked);
                            AquaMind.agentToolsEnabled = checked;
                            AquaMind.agentAppContextEnabled = checked;
                        }
                        Item {
                            objectName: "aquaAgentToolsToggle"
                            visible: false
                            property bool checked: root.preferences.contextEnabled && AquaMind.agentToolsEnabled
                        }
                    }
                    CompactToggle {
                        objectName: "companionContextAi"
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        buttonIcon: "psychology"
                        text: Translation.tr("Share Alis AI activity")
                        tooltipText: Translation.tr("Only working, waiting for approval and finished. No prompts, replies, tools or permission grants.")
                        enabled: root.preferences.contextEnabled
                        checked: root.preferences.contextAiEnabled
                        onToggledByUser: checked => root.setPreference("contextAiEnabled", checked)
                    }
                }

                // ROW 5A: Rich Interactive A2UI v1.0 Cards (Tier 1 default ON, Tier 2 Generative opt-in OFF)
                GridLayout {
                    id: aiA2uiGrid
                    objectName: "aquaA2uiGrid"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    columns: root.availableRowWidth > 560 ? 2 : 1
                    uniformCellWidths: columns > 1
                    columnSpacing: root.embedded ? 10 : 14
                    rowSpacing: root.embedded ? 4 : 6

                    CompactToggle {
                        objectName: "aquaA2uiEnabled"
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        buttonIcon: "view_agenda"
                        text: "Rich A2UI cards"
                        tooltipText: "Render structured A2UI v1.0 cards (confirmations, live snapshots, citations, receipts, checklists) inside assistant bubbles."
                        checked: AquaMind.a2uiEnabled
                        onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.a2uiEnabled", checked)
                    }
                    CompactToggle {
                        objectName: "aquaA2uiGenerativeEnabled"
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        buttonIcon: "auto_awesome_mosaic"
                        text: "Generative A2UI (beta)"
                        tooltipText: "Optional (off by default): allow the AI model to emit custom validated A2UI v1.0 interactive cards during chat and ReAct turns."
                        enabled: AquaMind.a2uiEnabled
                        checked: AquaMind.a2uiGenerativeEnabled
                        onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.a2uiGenerativeEnabled", checked)
                    }
                    CompactToggle {
                        objectName: "aquaLiveGuiControlEnabled"
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        buttonIcon: "mouse"
                        text: "Live GUI control"
                        tooltipText: "Off by default. Allow Companion to send real Wayland virtual pointer/keyboard and AT-SPI actions to desktop apps."
                        checked: AquaMind.liveGuiControlEnabled
                        onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.liveGuiControlEnabled", checked)
                    }
                }

                // Capability readiness strip
                RowLayout {
                    id: capabilityReadinessStrip
                    objectName: "aquaCapabilityReadinessStrip"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    spacing: 6
                    readonly property var capabilityBadges: [
                        { id: "input", label: "Input", ready: Boolean(AquaMind.capabilityStatus?.vpointerReady) },
                        { id: "atspi", label: "AT-SPI", ready: Boolean(AquaMind.capabilityStatus?.atspiReady) },
                        { id: "cdp", label: "CDP", ready: Boolean(AquaMind.capabilityStatus?.cdpReady) },
                        { id: "embed", label: "Embed", ready: Boolean(AquaMind.capabilityStatus?.embedReady) },
                        { id: "stt", label: "STT", ready: AquaMind.offlineSttReady },
                        { id: "tts", label: "TTS", ready: AquaMind.ttsReady }
                    ]
                    StyledText {
                        text: "Capabilities"
                        font.pixelSize: Appearance.font.pixelSize.smallest
                        color: Appearance.colors.colSubtext
                    }
                    Flow {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: 6
                        Repeater {
                            model: capabilityReadinessStrip.capabilityBadges
                            delegate: Rectangle {
                                required property var modelData
                                objectName: "aquaCapabilityBadge-" + modelData.id
                                implicitWidth: capBadgeRow.implicitWidth + 12
                                implicitHeight: 22
                                radius: 7
                                color: Appearance.colors.colLayer2
                                Row {
                                    id: capBadgeRow
                                    anchors.centerIn: parent
                                    spacing: 4
                                    Rectangle {
                                        width: 6
                                        height: 6
                                        radius: 3
                                        anchors.verticalCenter: parent.verticalCenter
                                        color: modelData.ready ? Appearance.colors.colPrimary : Appearance.colors.colSubtext
                                    }
                                    StyledText {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: String(modelData.label ?? "")
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                        color: modelData.ready ? Appearance.colors.colOnLayer2 : Appearance.colors.colSubtext
                                    }
                                }
                            }
                        }
                    }
                }

                // ROW 5B: Storage & Capabilities Sub-Tabs (Skills [Built-in + Learned merged], MCP, RAG / State, Schedules)
                Flow {
                    id: storageFoldersRow
                    objectName: "aquaStorageFoldersRow"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    spacing: 8

                    RippleButton {
                        id: storageTabSkillsBtn
                        objectName: "aquaStorageTabSkills"
                        height: 32
                        width: storageTabSkillsRow.implicitWidth + 24
                        implicitHeight: 32
                        implicitWidth: width
                        buttonRadius: 10
                        toggled: root.activeStorageTab === "skills"
                        colBackground: SettingsMaterialPreset.controlSurface
                        colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                        colBackgroundToggled: SettingsMaterialPreset.pillSelectedColor
                        colBackgroundToggledHover: SettingsMaterialPreset.pillSelectedHoverColor
                        onClicked: {
                            root.activeStorageTab = "skills";
                            if (AquaMind.liveModelAutoDetectAllowed)
                                AquaMind.refreshAgentStatus();
                        }
                        StyledToolTip {
                            extraVisibleCondition: storageTabSkillsBtn.hovered
                            text: "View merged Built-in & Learned Skills (" + String(Array.isArray(AquaMind.availableSkills) ? AquaMind.availableSkills.length : 0) + ")"
                        }
                        contentItem: Item {
                            implicitWidth: storageTabSkillsRow.implicitWidth
                            implicitHeight: storageTabSkillsRow.implicitHeight
                            Row {
                                id: storageTabSkillsRow
                                anchors.centerIn: parent
                                spacing: 6
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "extension"
                                    iconSize: 16
                                    color: root.activeStorageTab === "skills" ? SettingsMaterialPreset.pillSelectedTextColor : Appearance.colors.colPrimary
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: "Skills (" + String(Array.isArray(AquaMind.availableSkills) ? AquaMind.availableSkills.length : 0) + ")"
                                    font.pixelSize: Appearance.font.pixelSize.smaller
                                    font.weight: root.activeStorageTab === "skills" ? Font.DemiBold : Font.Normal
                                    color: root.activeStorageTab === "skills" ? SettingsMaterialPreset.pillSelectedTextColor : SettingsMaterialPreset.textColor
                                }
                            }
                        }
                    }

                    RippleButton {
                        id: storageTabMcpBtn
                        objectName: "aquaStorageTabMcp"
                        readonly property int mcpUpdateCount: Array.isArray(AquaMind.mcpServers) ? AquaMind.mcpServers.filter(s => s && s.hasUpdate === true).length : 0
                        height: 32
                        width: storageTabMcpRow.implicitWidth + 24
                        implicitHeight: 32
                        implicitWidth: width
                        buttonRadius: 10
                        toggled: root.activeStorageTab === "mcp"
                        colBackground: SettingsMaterialPreset.controlSurface
                        colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                        colBackgroundToggled: SettingsMaterialPreset.pillSelectedColor
                        colBackgroundToggledHover: SettingsMaterialPreset.pillSelectedHoverColor
                        onClicked: {
                            root.activeStorageTab = "mcp";
                            if (AquaMind.liveModelAutoDetectAllowed)
                                AquaMind.refreshAgentStatus();
                        }
                        StyledToolTip {
                            extraVisibleCondition: storageTabMcpBtn.hovered
                            text: "View Eyes & Hands MCP Servers (" + String(Array.isArray(AquaMind.mcpServers) ? AquaMind.mcpServers.length : 0) + ")"
                        }
                        contentItem: Item {
                            implicitWidth: storageTabMcpRow.implicitWidth
                            implicitHeight: storageTabMcpRow.implicitHeight
                            Row {
                                id: storageTabMcpRow
                                anchors.centerIn: parent
                                spacing: 6
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "hub"
                                    iconSize: 16
                                    color: root.activeStorageTab === "mcp" ? SettingsMaterialPreset.pillSelectedTextColor : Appearance.colors.colPrimary
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: "MCP (" + String(Array.isArray(AquaMind.mcpServers) ? AquaMind.mcpServers.length : 0) + ")"
                                    font.pixelSize: Appearance.font.pixelSize.smaller
                                    font.weight: root.activeStorageTab === "mcp" ? Font.DemiBold : Font.Normal
                                    color: root.activeStorageTab === "mcp" ? SettingsMaterialPreset.pillSelectedTextColor : SettingsMaterialPreset.textColor
                                }
                                Rectangle {
                                    visible: storageTabMcpBtn.mcpUpdateCount > 0
                                    anchors.verticalCenter: parent.verticalCenter
                                    implicitHeight: 16
                                    implicitWidth: mcpTabBadgeText.implicitWidth + 8
                                    radius: 8
                                    color: root.activeStorageTab === "mcp" ? Qt.alpha(SettingsMaterialPreset.pillSelectedTextColor, 0.18) : SettingsMaterialPreset.accentTint
                                    StyledText {
                                        id: mcpTabBadgeText
                                        anchors.centerIn: parent
                                        text: String(storageTabMcpBtn.mcpUpdateCount) + " new"
                                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                        font.weight: Font.DemiBold
                                        color: root.activeStorageTab === "mcp" ? SettingsMaterialPreset.pillSelectedTextColor : Appearance.colors.colPrimary
                                    }
                                }
                            }
                        }
                    }

                    RippleButton {
                        id: storageTabRagBtn
                        objectName: "aquaStorageTabRag"
                        height: 32
                        width: storageTabRagRow.implicitWidth + 24
                        implicitHeight: 32
                        implicitWidth: width
                        buttonRadius: 10
                        toggled: root.activeStorageTab === "rag"
                        colBackground: SettingsMaterialPreset.controlSurface
                        colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                        colBackgroundToggled: SettingsMaterialPreset.pillSelectedColor
                        colBackgroundToggledHover: SettingsMaterialPreset.pillSelectedHoverColor
                        onClicked: root.activeStorageTab = "rag"
                        StyledToolTip {
                            extraVisibleCondition: storageTabRagBtn.hovered
                            text: "View RAG & State storage paths"
                        }
                        contentItem: Item {
                            implicitWidth: storageTabRagRow.implicitWidth
                            implicitHeight: storageTabRagRow.implicitHeight
                            Row {
                                id: storageTabRagRow
                                anchors.centerIn: parent
                                spacing: 6
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "library_books"
                                    iconSize: 16
                                    color: root.activeStorageTab === "rag" ? SettingsMaterialPreset.pillSelectedTextColor : Appearance.colors.colPrimary
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: "RAG / State"
                                    font.pixelSize: Appearance.font.pixelSize.smaller
                                    font.weight: root.activeStorageTab === "rag" ? Font.DemiBold : Font.Normal
                                    color: root.activeStorageTab === "rag" ? SettingsMaterialPreset.pillSelectedTextColor : SettingsMaterialPreset.textColor
                                }
                            }
                        }
                    }

                    RippleButton {
                        id: storageTabSchedulesBtn
                        objectName: "aquaStorageTabSchedules"
                        height: 32
                        width: storageTabSchedulesRow.implicitWidth + 24
                        implicitHeight: 32
                        implicitWidth: width
                        buttonRadius: 10
                        toggled: root.activeStorageTab === "schedules"
                        colBackground: SettingsMaterialPreset.controlSurface
                        colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                        colBackgroundToggled: SettingsMaterialPreset.pillSelectedColor
                        colBackgroundToggledHover: SettingsMaterialPreset.pillSelectedHoverColor
                        onClicked: {
                            root.activeStorageTab = "schedules";
                            if (AquaMind.liveModelAutoDetectAllowed)
                                AquaMind.refreshScheduledJobs();
                        }
                        StyledToolTip {
                            extraVisibleCondition: storageTabSchedulesBtn.hovered
                            text: "View active scheduled jobs and process watches (" + String(AquaMind.activeScheduleCount) + ")"
                        }
                        contentItem: Item {
                            implicitWidth: storageTabSchedulesRow.implicitWidth
                            implicitHeight: storageTabSchedulesRow.implicitHeight
                            Row {
                                id: storageTabSchedulesRow
                                anchors.centerIn: parent
                                spacing: 6
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "schedule"
                                    iconSize: 16
                                    color: root.activeStorageTab === "schedules" ? SettingsMaterialPreset.pillSelectedTextColor : Appearance.colors.colPrimary
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: "Schedules (" + String(AquaMind.activeScheduleCount) + ")"
                                    font.pixelSize: Appearance.font.pixelSize.smaller
                                    font.weight: root.activeStorageTab === "schedules" ? Font.DemiBold : Font.Normal
                                    color: root.activeStorageTab === "schedules" ? SettingsMaterialPreset.pillSelectedTextColor : SettingsMaterialPreset.textColor
                                }
                            }
                        }
                    }

                    RippleButton {
                        id: openSkillsDirBtn
                        objectName: "aquaOpenSkillsDirButton"
                        visible: root.activeStorageTab === "skills"
                        height: 32
                        width: openSkillsDirRow.implicitWidth + 16
                        implicitHeight: 32
                        implicitWidth: width
                        buttonRadius: 10
                        colBackground: SettingsMaterialPreset.controlSurface
                        colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                        onClicked: AquaMind.openStorageFolder("skills")
                        StyledToolTip {
                            extraVisibleCondition: openSkillsDirBtn.hovered
                            text: "Open Skills folder (" + String(AquaMind.storagePaths?.skillsDir ?? "~/.local/state/alis-companion/skills") + ")"
                        }
                        contentItem: Item {
                            implicitWidth: openSkillsDirRow.implicitWidth
                            implicitHeight: openSkillsDirRow.implicitHeight
                            Row {
                                id: openSkillsDirRow
                                anchors.centerIn: parent
                                spacing: 4
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "folder_open"
                                    iconSize: 14
                                    color: Appearance.colors.colPrimary
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: root.embedded ? "Folder" : "Open Skills Folder"
                                    color: SettingsMaterialPreset.textColor
                                    font.pixelSize: Appearance.font.pixelSize.smallest
                                }
                            }
                        }
                    }

                    RippleButton {
                        id: checkMcpUpdatesBtn
                        objectName: "aquaCheckMcpUpdatesButton"
                        visible: root.activeStorageTab === "mcp"
                        height: 32
                        width: checkMcpUpdatesRow.implicitWidth + 16
                        implicitHeight: 32
                        implicitWidth: width
                        buttonRadius: 10
                        enabled: !AquaMind.mcpCheckingUpdates
                        colBackground: SettingsMaterialPreset.controlSurface
                        colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                        onClicked: AquaMind.checkMcpUpdates()
                        StyledToolTip {
                            extraVisibleCondition: checkMcpUpdatesBtn.hovered
                            text: "Check for new MCP server versions"
                        }
                        contentItem: Item {
                            implicitWidth: checkMcpUpdatesRow.implicitWidth
                            implicitHeight: checkMcpUpdatesRow.implicitHeight
                            Row {
                                id: checkMcpUpdatesRow
                                anchors.centerIn: parent
                                spacing: 4
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "system_update_alt"
                                    iconSize: 14
                                    color: Appearance.colors.colPrimary
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: AquaMind.mcpCheckingUpdates ? "Checking..." : (root.embedded ? "Updates" : "Check Updates")
                                    color: SettingsMaterialPreset.textColor
                                    font.pixelSize: Appearance.font.pixelSize.smallest
                                }
                            }
                        }
                    }

                    RippleButton {
                        id: openMcpDirBtn
                        objectName: "aquaOpenMcpDirButton"
                        visible: root.activeStorageTab === "mcp"
                        height: 32
                        width: openMcpRow.implicitWidth + 16
                        implicitHeight: 32
                        implicitWidth: width
                        buttonRadius: 10
                        colBackground: SettingsMaterialPreset.controlSurface
                        colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                        onClicked: AquaMind.openStorageFolder("mcp")
                        StyledToolTip {
                            extraVisibleCondition: openMcpDirBtn.hovered
                            text: "Open MCP config folder (" + String(AquaMind.storagePaths?.mcpConfigDir ?? "~/.config/alis-companion") + ")"
                        }
                        contentItem: Item {
                            implicitWidth: openMcpRow.implicitWidth
                            implicitHeight: openMcpRow.implicitHeight
                            Row {
                                id: openMcpRow
                                anchors.centerIn: parent
                                spacing: 4
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "folder_open"
                                    iconSize: 14
                                    color: Appearance.colors.colPrimary
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: root.embedded ? "Folder" : "Open MCP Folder"
                                    color: SettingsMaterialPreset.textColor
                                    font.pixelSize: Appearance.font.pixelSize.smallest
                                }
                            }
                        }
                    }

                    RippleButton {
                        id: openRagDirBtn
                        objectName: "aquaOpenRagDirButton"
                        visible: root.activeStorageTab === "rag"
                        height: 32
                        width: openRagRow.implicitWidth + 16
                        implicitHeight: 32
                        implicitWidth: width
                        buttonRadius: 10
                        colBackground: SettingsMaterialPreset.controlSurface
                        colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                        onClicked: AquaMind.openStorageFolder("rag")
                        StyledToolTip {
                            extraVisibleCondition: openRagDirBtn.hovered
                            text: "Open RAG & State storage folder (" + String(AquaMind.storagePaths?.ragStateDir ?? "~/.local/state/alis-companion") + ")"
                        }
                        contentItem: Item {
                            implicitWidth: openRagRow.implicitWidth
                            implicitHeight: openRagRow.implicitHeight
                            Row {
                                id: openRagRow
                                anchors.centerIn: parent
                                spacing: 4
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "folder_open"
                                    iconSize: 14
                                    color: Appearance.colors.colPrimary
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: root.embedded ? "Folder" : "Open RAG / State Folder"
                                    color: SettingsMaterialPreset.textColor
                                    font.pixelSize: Appearance.font.pixelSize.smallest
                                }
                            }
                        }
                    }

                    CompactIconButton {
                        objectName: "aquaRefreshSkillsButton"
                        width: 32
                        height: 32
                        implicitWidth: 32
                        implicitHeight: 32
                        iconName: "refresh"
                        tooltipText: "Refresh Skills, MCP servers, and storage directories"
                        onClicked: AquaMind.refreshAgentStatus()
                    }
                }

                // ROW 5C-1: Companion Skills Catalog (Built-in + Learned merged)
                Rectangle {
                    id: skillsListSection
                    objectName: "aquaSkillsListSection"
                    visible: root.activeStorageTab === "skills"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    implicitHeight: skillsListColumn.implicitHeight + 20
                    radius: 12
                    color: SettingsMaterialPreset.controlSurface
                    border.width: 1
                    border.color: SettingsMaterialPreset.controlBorderColor

                    ColumnLayout {
                        id: skillsListColumn
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 10
                        spacing: 8

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            spacing: 8
                            MaterialSymbol {
                                text: "extension"
                                iconSize: 18
                                color: Appearance.colors.colPrimary
                            }
                            StyledText {
                                objectName: "aquaSkillsSectionHeader"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                elide: Text.ElideRight
                                text: "Companion Skills (" + String(Array.isArray(AquaMind.availableSkills) ? AquaMind.availableSkills.length : 0) + ")"
                                font.weight: Font.DemiBold
                            }
                            Item {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                            }
                            CompactIconButton {
                                objectName: "aquaScanSkillProposalsButton"
                                iconName: "auto_fix_high"
                                tooltipText: "Scan recent workflow reflections for new or refined skill proposals"
                                enabled: AquaMind.agentToolsEnabled && !AquaMind.busy
                                onClicked: AquaMind.scanSkillProposals()
                            }
                            CompactToggle {
                                objectName: "aquaAgentSkillsToggle"
                                Layout.fillWidth: false
                                Layout.minimumWidth: 80
                                buttonIcon: "extension"
                                text: "Agent Skills"
                                tooltipText: "Discover and execute modular SKILL.md workflows and scripts."
                                enabled: AquaMind.agentToolsEnabled
                                checked: AquaMind.agentSkillsEnabled
                                onToggledByUser: checked => AquaMind.agentSkillsEnabled = checked
                            }
                        }

                        StyledText {
                            visible: AquaMind.skillProposalNotice.length > 0
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            wrapMode: Text.WordWrap
                            textFormat: Text.PlainText
                            text: AquaMind.skillProposalNotice
                            font.pixelSize: Appearance.font.pixelSize.smaller
                            color: Appearance.colors.colSubtext
                        }

                        Rectangle {
                            id: skillProposalsSection
                            objectName: "aquaSkillProposalsSection"
                            visible: Array.isArray(AquaMind.skillProposals) && AquaMind.skillProposals.length > 0
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            implicitHeight: skillProposalsCol.implicitHeight + 16
                            radius: 10
                            color: Appearance.colors.colLayer2
                            border.width: 1
                            border.color: Qt.alpha(Appearance.colors.colPrimary, 0.35)

                            ColumnLayout {
                                id: skillProposalsCol
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 8
                                spacing: 6

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 6
                                    MaterialSymbol {
                                        text: "auto_fix_high"
                                        iconSize: 16
                                        color: Appearance.colors.colPrimary
                                    }
                                    StyledText {
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        elide: Text.ElideRight
                                        text: "Pending Skill Proposals (" + String(Array.isArray(AquaMind.skillProposals) ? AquaMind.skillProposals.length : 0) + ")"
                                        font.weight: Font.DemiBold
                                        font.pixelSize: Appearance.font.pixelSize.smaller
                                    }
                                }

                                Repeater {
                                    model: Array.isArray(AquaMind.skillProposals) ? AquaMind.skillProposals.slice(0, 6) : []
                                    RowLayout {
                                        required property var modelData
                                        required property int index
                                        objectName: "aquaSkillProposalRow-" + String(modelData?.id ?? index)
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        spacing: 6

                                        Rectangle {
                                            Layout.preferredHeight: 20
                                            Layout.preferredWidth: propModeTxt.implicitWidth + 10
                                            radius: 6
                                            color: Qt.alpha(Appearance.colors.colPrimary, 0.16)
                                            StyledText {
                                                id: propModeTxt
                                                anchors.centerIn: parent
                                                text: String(modelData?.mode ?? "create") === "patch" ? "Refine" : "New"
                                                font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                                font.weight: Font.DemiBold
                                                color: Appearance.colors.colPrimary
                                            }
                                        }

                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            spacing: 1
                                            StyledText {
                                                Layout.fillWidth: true
                                                Layout.minimumWidth: 0
                                                elide: Text.ElideRight
                                                textFormat: Text.PlainText
                                                text: String(modelData?.skillName ?? "") + " (" + String(modelData?.occurrences ?? 1) + "x)"
                                                font.weight: Font.DemiBold
                                                font.pixelSize: Appearance.font.pixelSize.smaller
                                            }
                                            StyledText {
                                                Layout.fillWidth: true
                                                Layout.minimumWidth: 0
                                                elide: Text.ElideRight
                                                textFormat: Text.PlainText
                                                text: String(modelData?.workflowSignature || modelData?.description || "")
                                                font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                                color: Appearance.colors.colSubtext
                                            }
                                        }

                                        CompactIconButton {
                                            objectName: "aquaApproveSkillProposal-" + String(modelData?.id ?? index)
                                            iconName: "check"
                                            tooltipText: "Approve & install verified skill"
                                            enabled: !AquaMind.busy
                                            onClicked: AquaMind.approveSkillProposal(String(modelData?.id ?? ""))
                                        }
                                        CompactIconButton {
                                            objectName: "aquaDismissSkillProposal-" + String(modelData?.id ?? index)
                                            iconName: "close"
                                            tooltipText: "Dismiss skill proposal"
                                            enabled: !AquaMind.busy
                                            onClicked: AquaMind.dismissSkillProposal(String(modelData?.id ?? ""))
                                        }
                                    }
                                }
                            }
                        }

                        Flickable {
                            id: skillsListFlickable
                            objectName: "aquaSkillsListFlickable"
                            readonly property real rowUnitHeight: skillsCardsRepeater.count > 0 && skillsCardsRepeater.itemAt(0) ? skillsCardsRepeater.itemAt(0).implicitHeight : 76
                            readonly property real maxRowsHeight: {
                                if (!root.embedded)
                                    return rowUnitHeight * 3 + skillsCardsGrid.rowSpacing * 2;
                                const budget = root.targetEmbeddedHeight > 0 ? embeddedAiFlickable._storageListBudget : (rowUnitHeight * 2 + skillsCardsGrid.rowSpacing);
                                const unit = rowUnitHeight + skillsCardsGrid.rowSpacing;
                                const fullRows = Math.max(2, Math.floor((budget + skillsCardsGrid.rowSpacing) / Math.max(1, unit)));
                                return fullRows * rowUnitHeight + (fullRows - 1) * skillsCardsGrid.rowSpacing;
                            }
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            implicitHeight: Math.min(skillsCardsGrid.implicitHeight, maxRowsHeight)
                            Layout.preferredHeight: implicitHeight
                            Layout.maximumHeight: maxRowsHeight
                            contentWidth: width
                            contentHeight: skillsCardsGrid.implicitHeight
                            clip: true
                            boundsBehavior: Flickable.StopAtBounds
                            interactive: contentHeight > height + 1
                            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AlwaysOff; visible: false; width: 0 }
                            ScrollBar.horizontal: ScrollBar { policy: ScrollBar.AlwaysOff; visible: false; height: 0 }

                            WheelHandler {
                                enabled: skillsListFlickable.contentHeight > skillsListFlickable.height + 1
                                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                                onWheel: event => {
                                    const maxY = Math.max(0, skillsListFlickable.contentHeight - skillsListFlickable.height);
                                    skillsListFlickable.contentY = Math.max(0, Math.min(maxY, skillsListFlickable.contentY - event.angleDelta.y * 0.5));
                                    event.accepted = true;
                                }
                            }

                            GridLayout {
                                id: skillsCardsGrid
                                objectName: "aquaSkillsCardsGrid"
                                width: skillsListFlickable.width
                                columns: (!root.embedded && root.availableRowWidth >= 760) ? 2 : 1
                                uniformCellWidths: columns > 1
                                columnSpacing: 10
                                rowSpacing: 8

                                Repeater {
                                    id: skillsCardsRepeater
                                    model: Array.isArray(AquaMind.availableSkills) ? AquaMind.availableSkills : []
                                    Rectangle {
                                        id: skillCard
                                        required property var modelData
                                        required property int index
                                        readonly property string skillName: String(modelData?.name ?? "")
                                        readonly property bool skillEnabled: modelData?.enabled !== false
                                        readonly property bool isBuiltIn: modelData?.builtIn === true || modelData?.source === "builtin"
                                        objectName: "aquaSkillCard-" + skillName
                                        Layout.fillWidth: true
                                        Layout.preferredWidth: 1
                                        Layout.minimumWidth: 0
                                        implicitHeight: Math.max(76, skillCardCol.implicitHeight + 16)
                                        clip: true
                                        radius: 10
                                        color: Appearance.colors.colLayer2
                                        border.width: 1
                                        border.color: skillEnabled ? Qt.alpha(Appearance.colors.colPrimary, 0.24) : Qt.alpha(Appearance.colors.colSubtext, 0.15)
                                        opacity: skillEnabled ? 1.0 : 0.68

                                        ColumnLayout {
                                            id: skillCardCol
                                            anchors.left: parent.left
                                            anchors.right: parent.right
                                            anchors.top: parent.top
                                            anchors.margins: 8
                                            spacing: 4

                                            RowLayout {
                                                Layout.fillWidth: true
                                                Layout.preferredWidth: 1
                                                Layout.minimumWidth: 0
                                                spacing: 6
                                                MaterialSymbol {
                                                    text: skillCard.isBuiltIn ? "auto_awesome" : "psychology_alt"
                                                    iconSize: 16
                                                    color: skillCard.skillEnabled ? Appearance.colors.colPrimary : Appearance.colors.colSubtext
                                                }
                                                StyledText {
                                                    objectName: "aquaSkillTitle-" + skillCard.skillName
                                                    Layout.fillWidth: true
                                                    Layout.preferredWidth: 1
                                                    Layout.minimumWidth: 0
                                                    maximumLineCount: 1
                                                    elide: Text.ElideRight
                                                    text: skillCard.skillName
                                                    font.weight: Font.DemiBold
                                                }
                                                Rectangle {
                                                    readonly property real maxBadgeW: Math.max(60, Math.min(132, Math.floor((skillCard.width > 0 ? skillCard.width : 340) * 0.30)))
                                                    implicitHeight: 18
                                                    implicitWidth: Math.min(maxBadgeW, badgeText.implicitWidth + 10)
                                                    Layout.maximumWidth: maxBadgeW
                                                    radius: 9
                                                    color: Qt.alpha(Appearance.colors.colPrimary, skillCard.isBuiltIn ? 0.14 : 0.22)
                                                    StyledText {
                                                        id: badgeText
                                                        anchors.left: parent.left
                                                        anchors.right: parent.right
                                                        anchors.leftMargin: 5
                                                        anchors.rightMargin: 5
                                                        anchors.verticalCenter: parent.verticalCenter
                                                        horizontalAlignment: Text.AlignHCenter
                                                        maximumLineCount: 1
                                                        elide: Text.ElideRight
                                                        text: (skillCard.isBuiltIn ? "Built-in" : "Learned") + " · " + String(skillCard.modelData?.category ?? "general")
                                                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                                        color: Appearance.colors.colPrimary
                                                    }
                                                }
                                                CompactIconButton {
                                                    objectName: "aquaSkillOpen-" + skillCard.skillName
                                                    implicitWidth: 28
                                                    implicitHeight: 28
                                                    buttonRadius: 14
                                                    iconName: "folder_open"
                                                    tooltipText: "Open folder for " + skillCard.skillName
                                                    onClicked: AquaMind.openStorageFolder(skillCard.isBuiltIn ? "builtin_skills" : "skills", String(skillCard.modelData?.folder ?? ""))
                                                }
                                                CompactIconToggle {
                                                    objectName: "aquaSkillToggle-" + skillCard.skillName
                                                    implicitWidth: 28
                                                    implicitHeight: 28
                                                    buttonRadius: 14
                                                    text: skillCard.skillName
                                                    buttonIcon: skillCard.skillEnabled ? "check_circle" : "radio_button_unchecked"
                                                    checked: skillCard.skillEnabled
                                                    tooltipText: skillCard.skillEnabled ? ("Disable " + skillCard.skillName) : ("Enable " + skillCard.skillName)
                                                    onToggledByUser: nextChecked => AquaMind.setSkillEnabled(skillCard.skillName, nextChecked)
                                                }
                                            }

                                            StyledText {
                                                objectName: "aquaSkillDesc-" + skillCard.skillName
                                                Layout.fillWidth: true
                                                Layout.preferredWidth: 1
                                                Layout.minimumWidth: 0
                                                text: String(skillCard.modelData?.description ?? "")
                                                wrapMode: Text.WordWrap
                                                font.pixelSize: Appearance.font.pixelSize.smaller
                                                color: Appearance.colors.colSubtext
                                            }

                                            StyledText {
                                                Layout.fillWidth: true
                                                Layout.preferredWidth: 1
                                                Layout.minimumWidth: 0
                                                elide: Text.ElideRight
                                                text: "/" + skillCard.skillName + " · v" + String(skillCard.modelData?.version ?? "1.0.0") + (Number(skillCard.modelData?.usageCount ?? 0) > 0 ? (" · " + String(skillCard.modelData.usageCount) + "x") : "")
                                                font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                                color: Appearance.colors.colSubtext
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                // ROW 5C-2: MCP Servers Catalog & Update Management (Eyes & Hands)
                Rectangle {
                    id: mcpListSection
                    objectName: "aquaMcpListSection"
                    visible: root.activeStorageTab === "mcp"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    implicitHeight: mcpListColumn.implicitHeight + 20
                    radius: 12
                    color: SettingsMaterialPreset.controlSurface
                    border.width: 1
                    border.color: SettingsMaterialPreset.controlBorderColor

                    ColumnLayout {
                        id: mcpListColumn
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 10
                        spacing: 8

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            spacing: 8
                            MaterialSymbol {
                                text: "hub"
                                iconSize: 18
                                color: Appearance.colors.colPrimary
                            }
                            StyledText {
                                objectName: "aquaMcpSectionHeader"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                elide: Text.ElideRight
                                text: "MCP Servers (" + String(Array.isArray(AquaMind.mcpServers) ? AquaMind.mcpServers.length : 0) + ")"
                                font.weight: Font.DemiBold
                            }
                            Item {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                            }
                            CompactToggle {
                                objectName: "aquaAgentMcpToggle"
                                Layout.fillWidth: false
                                Layout.minimumWidth: 68
                                buttonIcon: "hub"
                                text: "MCP"
                                tooltipText: "Connect to Eyes & Hands MCP servers (computer-use-linux, playwright-mcp, chrome-devtools-mcp, desktop-commander, companion-system)."
                                enabled: AquaMind.agentToolsEnabled
                                checked: AquaMind.agentMcpEnabled
                                onToggledByUser: checked => AquaMind.agentMcpEnabled = checked
                            }
                        }

                        Flickable {
                            id: mcpListFlickable
                            objectName: "aquaMcpListFlickable"
                            readonly property real rowUnitHeight: mcpCardsRepeater.count > 0 && mcpCardsRepeater.itemAt(0) ? mcpCardsRepeater.itemAt(0).implicitHeight : 76
                            readonly property real maxRowsHeight: {
                                if (!root.embedded)
                                    return rowUnitHeight * 3 + mcpCardsGrid.rowSpacing * 2;
                                const budget = root.targetEmbeddedHeight > 0 ? embeddedAiFlickable._storageListBudget : (rowUnitHeight * 2 + mcpCardsGrid.rowSpacing);
                                const unit = rowUnitHeight + mcpCardsGrid.rowSpacing;
                                const fullRows = Math.max(2, Math.floor((budget + mcpCardsGrid.rowSpacing) / Math.max(1, unit)));
                                return fullRows * rowUnitHeight + (fullRows - 1) * mcpCardsGrid.rowSpacing;
                            }
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            implicitHeight: Math.min(mcpCardsGrid.implicitHeight, maxRowsHeight)
                            Layout.preferredHeight: implicitHeight
                            Layout.maximumHeight: maxRowsHeight
                            contentWidth: width
                            contentHeight: mcpCardsGrid.implicitHeight
                            clip: true
                            boundsBehavior: Flickable.StopAtBounds
                            interactive: contentHeight > height + 1
                            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AlwaysOff; visible: false; width: 0 }
                            ScrollBar.horizontal: ScrollBar { policy: ScrollBar.AlwaysOff; visible: false; height: 0 }

                            WheelHandler {
                                enabled: mcpListFlickable.contentHeight > mcpListFlickable.height + 1
                                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                                onWheel: event => {
                                    const maxY = Math.max(0, mcpListFlickable.contentHeight - mcpListFlickable.height);
                                    mcpListFlickable.contentY = Math.max(0, Math.min(maxY, mcpListFlickable.contentY - event.angleDelta.y * 0.5));
                                    event.accepted = true;
                                }
                            }

                            GridLayout {
                                id: mcpCardsGrid
                                objectName: "aquaMcpCardsGrid"
                                width: mcpListFlickable.width
                                columns: (!root.embedded && root.availableRowWidth >= 760) ? 2 : 1
                                uniformCellWidths: columns > 1
                                columnSpacing: 10
                                rowSpacing: 8

                                Repeater {
                                    id: mcpCardsRepeater
                                    model: Array.isArray(AquaMind.mcpServers) ? AquaMind.mcpServers : []
                                    Rectangle {
                                        id: mcpCard
                                        required property var modelData
                                        required property int index
                                        readonly property string serverName: String(modelData?.name ?? "")
                                        readonly property bool serverEnabled: modelData?.enabled !== false
                                        readonly property bool hasUpdate: modelData?.hasUpdate === true
                                        readonly property string currentVer: String(modelData?.version ?? "1.0.0")
                                        readonly property string latestVer: String(modelData?.latestVersion ?? currentVer)
                                        readonly property string roleLabel: String(modelData?.role ?? "MCP")
                                        readonly property string catName: String(modelData?.category ?? "custom")
                                        objectName: "aquaMcpCard-" + serverName
                                        Layout.fillWidth: true
                                        Layout.preferredWidth: 1
                                        Layout.minimumWidth: 0
                                        implicitHeight: Math.max(76, mcpCardCol.implicitHeight + 16)
                                        clip: true
                                        radius: 10
                                        color: Appearance.colors.colLayer2
                                        border.width: 1
                                        border.color: hasUpdate ? Qt.alpha(Appearance.colors.colPrimary, 0.45) : (serverEnabled ? Qt.alpha(Appearance.colors.colPrimary, 0.24) : Qt.alpha(Appearance.colors.colSubtext, 0.15))
                                        opacity: serverEnabled ? 1.0 : 0.68

                                        ColumnLayout {
                                            id: mcpCardCol
                                            anchors.left: parent.left
                                            anchors.right: parent.right
                                            anchors.top: parent.top
                                            anchors.margins: 8
                                            spacing: 4

                                            RowLayout {
                                                Layout.fillWidth: true
                                                Layout.preferredWidth: 1
                                                Layout.minimumWidth: 0
                                                spacing: 5
                                                MaterialSymbol {
                                                    text: mcpCard.catName === "eyes" ? "travel_explore" : (mcpCard.catName === "eyes-hands" ? "visibility" : (mcpCard.catName === "hands" ? "terminal" : "hub"))
                                                    iconSize: 16
                                                    color: mcpCard.serverEnabled ? Appearance.colors.colPrimary : Appearance.colors.colSubtext
                                                }
                                                StyledText {
                                                    objectName: "aquaMcpTitle-" + mcpCard.serverName
                                                    Layout.fillWidth: true
                                                    Layout.preferredWidth: 1
                                                    Layout.minimumWidth: 0
                                                    maximumLineCount: 1
                                                    elide: Text.ElideRight
                                                    text: mcpCard.serverName
                                                    font.weight: Font.DemiBold
                                                }
                                                Rectangle {
                                                    readonly property real maxRoleW: Math.max(54, Math.min(126, Math.floor((mcpCard.width > 0 ? mcpCard.width : 340) * 0.25)))
                                                    implicitHeight: 18
                                                    implicitWidth: Math.min(maxRoleW, mcpRoleBadgeText.implicitWidth + 10)
                                                    Layout.maximumWidth: maxRoleW
                                                    radius: 9
                                                    color: Qt.alpha(Appearance.colors.colPrimary, 0.14)
                                                    StyledText {
                                                        id: mcpRoleBadgeText
                                                        anchors.left: parent.left
                                                        anchors.right: parent.right
                                                        anchors.leftMargin: 5
                                                        anchors.rightMargin: 5
                                                        anchors.verticalCenter: parent.verticalCenter
                                                        horizontalAlignment: Text.AlignHCenter
                                                        maximumLineCount: 1
                                                        elide: Text.ElideRight
                                                        text: mcpCard.roleLabel
                                                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                                        color: Appearance.colors.colPrimary
                                                    }
                                                }
                                                Rectangle {
                                                    objectName: "aquaMcpVersionBadge-" + mcpCard.serverName
                                                    readonly property real maxVerW: Math.max(46, Math.min(108, Math.floor((mcpCard.width > 0 ? mcpCard.width : 340) * 0.24)))
                                                    implicitHeight: 18
                                                    implicitWidth: Math.min(maxVerW, mcpVerBadgeText.implicitWidth + 10)
                                                    Layout.maximumWidth: maxVerW
                                                    radius: 9
                                                    color: mcpCard.hasUpdate ? Qt.alpha(Appearance.colors.colPrimary, 0.26) : Qt.alpha(Appearance.colors.colSubtext, 0.14)
                                                    StyledText {
                                                        id: mcpVerBadgeText
                                                        objectName: "aquaMcpVersionText-" + mcpCard.serverName
                                                        anchors.left: parent.left
                                                        anchors.right: parent.right
                                                        anchors.leftMargin: 5
                                                        anchors.rightMargin: 5
                                                        anchors.verticalCenter: parent.verticalCenter
                                                        horizontalAlignment: Text.AlignHCenter
                                                        maximumLineCount: 1
                                                        elide: Text.ElideRight
                                                        text: mcpCard.hasUpdate ? ("v" + mcpCard.currentVer + " → v" + mcpCard.latestVer) : ("v" + mcpCard.currentVer)
                                                        font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                                        font.weight: mcpCard.hasUpdate ? Font.DemiBold : Font.Normal
                                                        color: mcpCard.hasUpdate ? Appearance.colors.colPrimary : Appearance.colors.colSubtext
                                                    }
                                                }
                                                RippleButton {
                                                    id: mcpUpdateBtn
                                                    objectName: "aquaMcpUpdate-" + mcpCard.serverName
                                                    readonly property bool isUpdating: AquaMind.isMcpServerUpdating(mcpCard.serverName)
                                                    visible: mcpCard.hasUpdate
                                                    enabled: !isUpdating
                                                    Layout.preferredHeight: 24
                                                    Layout.preferredWidth: mcpUpdateBtnRow.implicitWidth + 12
                                                    implicitHeight: 24
                                                    implicitWidth: Layout.preferredWidth
                                                    buttonRadius: 12
                                                    colBackground: Appearance.colors.colPrimary
                                                    colBackgroundHover: Appearance.colors.colPrimaryHover
                                                    onClicked: AquaMind.updateMcpServer(mcpCard.serverName)
                                                    StyledToolTip {
                                                        extraVisibleCondition: mcpUpdateBtn.hovered
                                                        text: "Update " + mcpCard.serverName + " to v" + mcpCard.latestVer
                                                    }
                                                    contentItem: Item {
                                                        implicitWidth: mcpUpdateBtnRow.implicitWidth
                                                        implicitHeight: mcpUpdateBtnRow.implicitHeight
                                                        Row {
                                                            id: mcpUpdateBtnRow
                                                            anchors.centerIn: parent
                                                            spacing: 3
                                                            MaterialSymbol {
                                                                anchors.verticalCenter: parent.verticalCenter
                                                                text: "upgrade"
                                                                iconSize: 13
                                                                color: Appearance.colors.colOnPrimary
                                                            }
                                                            StyledText {
                                                                anchors.verticalCenter: parent.verticalCenter
                                                                verticalAlignment: Text.AlignVCenter
                                                                text: mcpUpdateBtn.isUpdating ? "Updating..." : "Update"
                                                                font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                                                font.weight: Font.DemiBold
                                                                color: Appearance.colors.colOnPrimary
                                                            }
                                                        }
                                                    }
                                                }
                                                CompactIconButton {
                                                    objectName: "aquaMcpOpen-" + mcpCard.serverName
                                                    implicitWidth: 28
                                                    implicitHeight: 28
                                                    buttonRadius: 14
                                                    iconName: "folder_open"
                                                    tooltipText: "Open folder for " + mcpCard.serverName
                                                    onClicked: AquaMind.openStorageFolder("mcp", String(mcpCard.modelData?.folder ?? ""))
                                                }
                                                CompactIconToggle {
                                                    objectName: "aquaMcpToggle-" + mcpCard.serverName
                                                    implicitWidth: 28
                                                    implicitHeight: 28
                                                    buttonRadius: 14
                                                    text: mcpCard.serverName
                                                    buttonIcon: mcpCard.serverEnabled ? "check_circle" : "radio_button_unchecked"
                                                    checked: mcpCard.serverEnabled
                                                    tooltipText: mcpCard.serverEnabled ? ("Disable " + mcpCard.serverName) : ("Enable " + mcpCard.serverName)
                                                    onToggledByUser: nextChecked => AquaMind.setMcpServerEnabled(mcpCard.serverName, nextChecked)
                                                }
                                            }

                                            StyledText {
                                                objectName: "aquaMcpDesc-" + mcpCard.serverName
                                                Layout.fillWidth: true
                                                Layout.preferredWidth: 1
                                                Layout.minimumWidth: 0
                                                text: String(mcpCard.modelData?.description ?? "")
                                                wrapMode: Text.WordWrap
                                                font.pixelSize: Appearance.font.pixelSize.smaller
                                                color: Appearance.colors.colSubtext
                                            }

                                            StyledText {
                                                Layout.fillWidth: true
                                                Layout.preferredWidth: 1
                                                Layout.minimumWidth: 0
                                                elide: Text.ElideRight
                                                text: String(mcpCard.modelData?.package ?? mcpCard.serverName) + " · " + String(mcpCard.modelData?.transport ?? "stdio") + (mcpCard.hasUpdate ? (" · v" + mcpCard.latestVer + " available") : "")
                                                font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                                color: mcpCard.hasUpdate ? Appearance.colors.colPrimary : Appearance.colors.colSubtext
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                // ROW 5C-3: RAG & State Storage Section
                Rectangle {
                    id: ragListSection
                    objectName: "aquaRagListSection"
                    visible: root.activeStorageTab === "rag"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    implicitHeight: ragListColumn.implicitHeight + 20
                    radius: 12
                    color: SettingsMaterialPreset.controlSurface
                    border.width: 1
                    border.color: SettingsMaterialPreset.controlBorderColor

                    readonly property var ragRowsData: {
                        const rows = [
                            {
                                icon: "folder",
                                label: "State Directory",
                                value: String(AquaMind.storagePaths?.stateDir ?? "~/.local/state/alis-companion")
                            },
                            {
                                icon: "extension",
                                label: "Skills Directory",
                                value: String(AquaMind.storagePaths?.skillsDir ?? "~/.local/state/alis-companion/skills")
                            },
                            {
                                icon: "hub",
                                label: "MCP Config",
                                value: String(AquaMind.storagePaths?.mcpConfigDir ?? "~/.config/alis-companion")
                            }
                        ];
                        if (AquaMind.storagePaths?.ragStorageMode === "nexus" && AquaMind.storagePaths?.ragVaultDir) {
                            rows.push({
                                icon: "auto_stories",
                                label: "Nexus RAG",
                                value: String(AquaMind.storagePaths.ragVaultDir)
                            });
                            if (AquaMind.storagePaths?.ragIndexDbPath) {
                                rows.push({
                                    icon: "database",
                                    label: "FTS5 Index",
                                    value: String(AquaMind.storagePaths.ragIndexDbPath)
                                });
                            }
                            if (Number(AquaMind.storagePaths?.nexusNoteCount ?? 0) > 0) {
                                rows.push({
                                    icon: "description",
                                    label: "Vault Notes",
                                    value: String(AquaMind.storagePaths.nexusNoteCount) + " notes indexed"
                                });
                            }
                        }
                        const sources = Array.isArray(AquaMind.ragSources) ? AquaMind.ragSources : [];
                        for (let i = 0; i < sources.length; ++i) {
                            const s = sources[i];
                            rows.push({
                                icon: "library_books",
                                label: String(s?.name ?? ("RAG Source #" + (i + 1))),
                                value: String(s?.path ?? s ?? "")
                            });
                        }
                        return rows;
                    }

                    ColumnLayout {
                        id: ragListColumn
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 10
                        spacing: 8

                        GridLayout {
                            id: ragHeaderGrid
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            columns: width >= 620 * Appearance.fontSizeScale ? 2 : 1
                            columnSpacing: 10
                            rowSpacing: 8

                            RowLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                spacing: 8
                                MaterialSymbol {
                                    text: "library_books"
                                    iconSize: 18
                                    color: Appearance.colors.colPrimary
                                }
                                StyledText {
                                    objectName: "aquaRagSectionHeader"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    elide: Text.ElideRight
                                    text: "RAG & State Storage"
                                    font.weight: Font.DemiBold
                                }
                            }

                            Flow {
                                id: ragHeaderControlsFlow
                                Layout.fillWidth: ragHeaderGrid.columns === 1
                                Layout.minimumWidth: 0
                                Layout.alignment: ragHeaderGrid.columns > 1 ? (Qt.AlignRight | Qt.AlignVCenter) : Qt.AlignLeft
                                spacing: 8

                                RippleButton {
                                    id: refreshRagBtn
                                    objectName: "aquaRefreshRagButton"
                                    height: 28
                                    implicitHeight: 28
                                    implicitWidth: refreshRagRow.implicitWidth + 16
                                    width: ragHeaderControlsFlow.width > 0 ? Math.min(ragHeaderControlsFlow.width, implicitWidth) : implicitWidth
                                    buttonRadius: 9
                                    enabled: !AquaMind.ragRefreshBusy && AquaMind.agentToolsEnabled
                                    colBackground: SettingsMaterialPreset.cardColor
                                    colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                                    onClicked: AquaMind.refreshRagKnowledge()
                                    StyledToolTip {
                                        extraVisibleCondition: refreshRagBtn.hovered
                                        text: "Sync canonical docs, personal machine context, and Nexus vault index"
                                    }
                                    contentItem: Item {
                                        implicitWidth: refreshRagRow.implicitWidth
                                        implicitHeight: refreshRagRow.implicitHeight
                                        Row {
                                            id: refreshRagRow
                                            anchors.centerIn: parent
                                            spacing: 4
                                            MaterialSymbol {
                                                anchors.verticalCenter: parent.verticalCenter
                                                text: "sync"
                                                iconSize: 14
                                                color: Appearance.colors.colPrimary
                                            }
                                            StyledText {
                                                anchors.verticalCenter: parent.verticalCenter
                                                verticalAlignment: Text.AlignVCenter
                                                text: AquaMind.ragRefreshBusy ? "Refreshing..." : "Refresh RAG"
                                                font.pixelSize: Appearance.font.pixelSize.smallest
                                                color: Appearance.colors.colOnLayer2
                                            }
                                        }
                                    }
                                }
                                RippleButton {
                                    id: buildSemanticIdxBtn
                                    objectName: "aquaBuildSemanticIndexButton"
                                    height: 28
                                    implicitHeight: 28
                                    implicitWidth: semanticIdxRow.implicitWidth + 16
                                    width: ragHeaderControlsFlow.width > 0 ? Math.min(ragHeaderControlsFlow.width, implicitWidth) : implicitWidth
                                    buttonRadius: 9
                                    enabled: !AquaMind.semanticBackfillBusy && AquaMind.agentToolsEnabled
                                    colBackground: SettingsMaterialPreset.cardColor
                                    colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                                    onClicked: AquaMind.triggerSemanticBackfill()
                                    StyledToolTip {
                                        extraVisibleCondition: buildSemanticIdxBtn.hovered
                                        text: "Generate local vector embeddings for vault notes"
                                    }
                                    contentItem: Item {
                                        implicitWidth: semanticIdxRow.implicitWidth
                                        implicitHeight: semanticIdxRow.implicitHeight
                                        Row {
                                            id: semanticIdxRow
                                            anchors.centerIn: parent
                                            spacing: 4
                                            MaterialSymbol {
                                                anchors.verticalCenter: parent.verticalCenter
                                                text: "auto_awesome"
                                                iconSize: 14
                                                color: Appearance.colors.colPrimary
                                            }
                                            StyledText {
                                                anchors.verticalCenter: parent.verticalCenter
                                                verticalAlignment: Text.AlignVCenter
                                                text: AquaMind.semanticBackfillBusy ? "Indexing..." : "Build semantic index"
                                                font.pixelSize: Appearance.font.pixelSize.smallest
                                                color: Appearance.colors.colOnLayer2
                                            }
                                        }
                                    }
                                }
                                CompactToggle {
                                    objectName: "aquaAgentDocRagToggle"
                                    width: ragHeaderControlsFlow.width > 0 ? Math.min(ragHeaderControlsFlow.width, Math.max(108, naturalWidth)) : Math.max(108, naturalWidth)
                                    buttonIcon: "library_books"
                                    text: "Docs RAG"
                                    tooltipText: "Retrieve grounded snippets with citations across Companion docs, AquaPocket files, and user RAG folders."
                                    enabled: AquaMind.agentToolsEnabled
                                    checked: AquaMind.agentDocRagEnabled
                                    onToggledByUser: checked => {
                                        AquaMind.agentDocRagEnabled = checked;
                                        if (checked)
                                            AquaMind.evaluateToolRouting("How does Companion architecture work?", true);
                                    }
                                }
                            }
                        }

                        Flickable {
                            id: ragListFlickable
                            objectName: "aquaRagListFlickable"
                            readonly property real rowUnitHeight: 30
                            readonly property real maxRowsHeight: {
                                if (!root.embedded)
                                    return rowUnitHeight * 3 + ragRowsColumn.spacing * 2;
                                const budget = root.targetEmbeddedHeight > 0 ? embeddedAiFlickable._storageListBudget : (rowUnitHeight * 3 + ragRowsColumn.spacing * 2);
                                const unit = rowUnitHeight + ragRowsColumn.spacing;
                                const fullRows = Math.max(3, Math.floor((budget + ragRowsColumn.spacing) / Math.max(1, unit)));
                                return fullRows * rowUnitHeight + (fullRows - 1) * ragRowsColumn.spacing;
                            }
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            implicitHeight: Math.min(ragRowsColumn.implicitHeight, maxRowsHeight)
                            Layout.preferredHeight: implicitHeight
                            Layout.maximumHeight: maxRowsHeight
                            contentWidth: width
                            contentHeight: ragRowsColumn.implicitHeight
                            clip: true
                            boundsBehavior: Flickable.StopAtBounds
                            interactive: contentHeight > height + 1
                            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AlwaysOff; visible: false; width: 0 }
                            ScrollBar.horizontal: ScrollBar { policy: ScrollBar.AlwaysOff; visible: false; height: 0 }

                            WheelHandler {
                                enabled: ragListFlickable.contentHeight > ragListFlickable.height + 1
                                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                                onWheel: event => {
                                    const maxY = Math.max(0, ragListFlickable.contentHeight - ragListFlickable.height);
                                    ragListFlickable.contentY = Math.max(0, Math.min(maxY, ragListFlickable.contentY - event.angleDelta.y * 0.5));
                                    event.accepted = true;
                                }
                            }

                            ColumnLayout {
                                id: ragRowsColumn
                                width: ragListFlickable.width
                                spacing: 6

                                Repeater {
                                    model: ragListSection.ragRowsData
                                    Rectangle {
                                        required property var modelData
                                        required property int index
                                        objectName: "aquaRagRow-" + index
                                        Layout.fillWidth: true
                                        Layout.preferredWidth: 1
                                        Layout.minimumWidth: 0
                                        implicitHeight: 30
                                        radius: 8
                                        color: Appearance.colors.colLayer2
                                        RowLayout {
                                            anchors.fill: parent
                                            anchors.leftMargin: 10
                                            anchors.rightMargin: 10
                                            spacing: 8
                                            MaterialSymbol {
                                                text: String(modelData.icon ?? "folder")
                                                iconSize: 15
                                                color: Appearance.colors.colPrimary
                                            }
                                            StyledText {
                                                text: String(modelData.label ?? "") + ":"
                                                font.pixelSize: Appearance.font.pixelSize.smaller
                                                font.weight: Font.DemiBold
                                            }
                                            StyledText {
                                                Layout.fillWidth: true
                                                Layout.minimumWidth: 0
                                                elide: Text.ElideRight
                                                text: String(modelData.value ?? "")
                                                font.pixelSize: Appearance.font.pixelSize.smaller
                                                color: Appearance.colors.colSubtext
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                // ROW 5C-4: Scheduled Jobs & Process Watches Section
                Rectangle {
                    id: schedulesListSection
                    objectName: "aquaSchedulesListSection"
                    visible: root.activeStorageTab === "schedules"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    implicitHeight: schedulesListColumn.implicitHeight + 20
                    radius: 12
                    color: SettingsMaterialPreset.controlSurface
                    border.width: 1
                    border.color: SettingsMaterialPreset.controlBorderColor

                    ColumnLayout {
                        id: schedulesListColumn
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 10
                        spacing: 8

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            spacing: 8
                            MaterialSymbol {
                                text: "schedule"
                                iconSize: 18
                                color: Appearance.colors.colPrimary
                            }
                            StyledText {
                                objectName: "aquaSchedulesSectionHeader"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                elide: Text.ElideRight
                                text: "Scheduled Jobs & Process Watches"
                                font.weight: Font.DemiBold
                            }
                            RippleButton {
                                id: refreshSchedulesBtn
                                objectName: "aquaRefreshSchedulesButton"
                                Layout.preferredHeight: 26
                                Layout.preferredWidth: refreshSchedRow.implicitWidth + 14
                                implicitHeight: 26
                                implicitWidth: Layout.preferredWidth
                                buttonRadius: 8
                                colBackground: SettingsMaterialPreset.cardColor
                                colBackgroundHover: SettingsMaterialPreset.controlSurfaceHover
                                onClicked: AquaMind.refreshScheduledJobs()
                                contentItem: Item {
                                    implicitWidth: refreshSchedRow.implicitWidth
                                    implicitHeight: refreshSchedRow.implicitHeight
                                    Row {
                                        id: refreshSchedRow
                                        anchors.centerIn: parent
                                        spacing: 4
                                        MaterialSymbol {
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: "refresh"
                                            iconSize: 14
                                            color: Appearance.colors.colPrimary
                                        }
                                        StyledText {
                                            anchors.verticalCenter: parent.verticalCenter
                                            verticalAlignment: Text.AlignVCenter
                                            text: "Refresh"
                                            font.pixelSize: Appearance.font.pixelSize.smallest
                                            color: Appearance.colors.colOnLayer2
                                        }
                                    }
                                }
                            }
                        }

                        StyledText {
                            visible: !Array.isArray(AquaMind.scheduledJobs) || AquaMind.scheduledJobs.length === 0
                            Layout.fillWidth: true
                            text: "No active scheduled jobs or process watches."
                            font.pixelSize: Appearance.font.pixelSize.smaller
                            color: Appearance.colors.colSubtext
                        }

                        ColumnLayout {
                            visible: Array.isArray(AquaMind.scheduledJobs) && AquaMind.scheduledJobs.length > 0
                            Layout.fillWidth: true
                            spacing: 6
                            Repeater {
                                model: Array.isArray(AquaMind.scheduledJobs) ? AquaMind.scheduledJobs : []
                                delegate: Rectangle {
                                    required property var modelData
                                    required property int index
                                    objectName: "aquaScheduleRow-" + index
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 1
                                    Layout.minimumWidth: 0
                                    implicitHeight: 38
                                    radius: 8
                                    color: Appearance.colors.colLayer2
                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.leftMargin: 10
                                        anchors.rightMargin: 8
                                        spacing: 8
                                        MaterialSymbol {
                                            text: modelData?.kind === "process_watch" ? "visibility" : (modelData?.recurrence ? "event_repeat" : "alarm")
                                            iconSize: 16
                                            color: Appearance.colors.colPrimary
                                        }
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            spacing: 1
                                            StyledText {
                                                Layout.fillWidth: true
                                                Layout.minimumWidth: 0
                                                elide: Text.ElideRight
                                                text: String(modelData?.title || modelData?.prompt || modelData?.id || "Scheduled job")
                                                font.pixelSize: Appearance.font.pixelSize.smaller
                                                font.weight: Font.DemiBold
                                                color: Appearance.colors.colOnLayer2
                                            }
                                            StyledText {
                                                Layout.fillWidth: true
                                                Layout.minimumWidth: 0
                                                elide: Text.ElideRight
                                                text: {
                                                    if (modelData?.kind === "process_watch")
                                                        return "Process: " + String(modelData?.watchName || (modelData?.watchPid ? ("PID " + modelData.watchPid) : ""));
                                                    const rec = String(modelData?.recurrence ?? "");
                                                    if (rec.length > 0)
                                                        return rec;
                                                    if (modelData?.dueMs)
                                                        return new Date(Number(modelData.dueMs)).toLocaleString();
                                                    return String(modelData?.kind ?? "once");
                                                }
                                                font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                                color: Appearance.colors.colSubtext
                                            }
                                        }
                                        RippleButton {
                                            id: cancelJobBtn
                                            objectName: "aquaScheduleCancel-" + String(modelData?.id ?? index)
                                            Layout.preferredHeight: 24
                                            Layout.preferredWidth: cancelJobTxt.implicitWidth + 14
                                            implicitHeight: 24
                                            implicitWidth: Layout.preferredWidth
                                            buttonRadius: 7
                                            colBackground: Appearance.colors.colLayer1
                                            colBackgroundHover: Qt.alpha(Appearance.colors.colError, 0.18)
                                            onClicked: AquaMind.cancelScheduledJob(String(modelData?.id ?? ""))
                                            contentItem: Item {
                                                implicitWidth: cancelJobTxt.implicitWidth
                                                implicitHeight: cancelJobTxt.implicitHeight
                                                StyledText {
                                                    id: cancelJobTxt
                                                    anchors.centerIn: parent
                                                    horizontalAlignment: Text.AlignHCenter
                                                    text: "Cancel"
                                                    font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                                    font.weight: Font.DemiBold
                                                    color: Appearance.colors.colError
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                // ROW 6: Explicit Local Memories (2 Columns)
                GridLayout {
                    id: aiPermissionsGrid
                    objectName: "aquaAiPermissionsGrid"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    columns: (!root.embedded && root.availableRowWidth > 520) ? 2 : 1
                    uniformCellWidths: columns > 1
                    columnSpacing: root.embedded ? 10 : 14
                    rowSpacing: root.embedded ? 4 : 6

                    GridLayout {
                        id: memoryPolicyWrapGrid
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        columns: 1
                        columnSpacing: 8
                        rowSpacing: 6
                        CompactToggle {
                            objectName: "aquaEnableMemory"
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            buttonIcon: "bookmark"
                            text: Translation.tr("Use saved memories with local models")
                            tooltipText: Translation.tr("Only entries you save here are remembered. No automatic extraction from chat. Turning this off stops use and keeps your records available for review or deletion.")
                            checked: AquaMind.memoryEnabled
                            enabled: AquaMind.options.memoryEnabled !== undefined && !AquaMind.busy
                            onToggledByUser: checked => Config.setNestedValue("abyss.companionMind.memoryEnabled", checked)
                        }
                        Flow {
                            Layout.fillWidth: true
                            spacing: 8
                            InlineChoice {
                                objectName: "aquaMemoryScope"
                                label: ""
                                description: Translation.tr("Remember for")
                                comboMinWidth: 102
                                options: Cast.ORDER.map(id => ({
                                    displayName: Cast.displayName(id),
                                    value: id
                                })).concat([
                                    {
                                        displayName: Translation.tr("Both"),
                                        value: "shared"
                                    }
                                ])
                                currentValue: root.memoryScope
                                onSelected: value => root.memoryScope = value
                            }
                            InlineChoice {
                                objectName: "aquaMemoryTtl"
                                label: ""
                                description: Translation.tr("Keep memory")
                                comboMinWidth: 164
                                options: [
                                    {
                                        displayName: Translation.tr("7 days"),
                                        value: 7
                                    },
                                    {
                                        displayName: Translation.tr("30 days"),
                                        value: 30
                                    },
                                    {
                                        displayName: Translation.tr("Until I forget it"),
                                        value: 0
                                    }
                                ]
                                currentValue: root.memoryTtlDays
                                onSelected: value => root.memoryTtlDays = value
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        Layout.alignment: Qt.AlignVCenter
                        spacing: 8
                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 80
                            implicitHeight: 34
                            radius: 10
                            color: Appearance.colors.colLayer1
                            border.width: 1
                            border.color: Qt.alpha(Appearance.colors.colPrimary, memoryInput.activeFocus ? .8 : .3)
                            StyledTextInput {
                                id: memoryInput
                                objectName: "aquaMemoryDraft"
                                anchors.fill: parent
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                verticalAlignment: Text.AlignVCenter
                                enabled: AquaMind.memoryEnabled && !AquaMind.busy
                                clip: true
                                selectByMouse: true
                                activeFocusOnTab: true
                                Accessible.name: Translation.tr("An explicit preference to remember")
                                maximumLength: 320
                                text: root.memoryDraft
                                onTextEdited: root.memoryDraft = text
                            }
                            StyledText {
                                anchors.fill: memoryInput
                                verticalAlignment: Text.AlignVCenter
                                visible: !memoryInput.text
                                elide: Text.ElideRight
                                text: Translation.tr("An explicit preference to remember")
                                color: Appearance.colors.colSubtext
                                font.pixelSize: Appearance.font.pixelSize.smaller
                            }
                        }
                        CompactIconButton {
                            objectName: "aquaSaveMemory"
                            iconName: root.memoryEditingId ? "save" : "add"
                            tooltipText: root.memoryEditingId ? Translation.tr("Save memory changes") : Translation.tr("Save memory")
                            enabled: AquaMind.memoryEnabled && !AquaMind.busy && root.memoryDraft.trim().length > 0
                            onClicked: if (AquaMind.saveMemory(root.memoryDraft, root.memoryScope, root.memoryTtlDays, root.memoryEditingId)) {
                                root.memoryDraft = "";
                                root.memoryEditingId = 0;
                            }
                        }
                        CompactIconButton {
                            objectName: "aquaReviewMemory"
                            iconName: "refresh"
                            tooltipText: Translation.tr("Review saved memories")
                            enabled: !AquaMind.busy
                            onClicked: AquaMind.refreshMemory()
                        }
                        CompactIconButton {
                            objectName: "aquaForgetAllMemory"
                            iconName: root.confirmForgetMemories ? "warning" : "delete_sweep"
                            tooltipText: root.confirmForgetMemories ? Translation.tr("Confirm forgetting all saved memories") : Translation.tr("Forget all saved memories")
                            enabled: !AquaMind.busy && AquaMind.memories.length > 0
                            onClicked: {
                                if (root.confirmForgetMemories) {
                                    AquaMind.forgetAllMemories();
                                    root.confirmForgetMemories = false;
                                } else
                                    root.confirmForgetMemories = true;
                            }
                        }
                    }
                }

                Flickable {
                    id: memoryReceiptsFlickable
                    visible: AquaMind.toolReceipts.length > 0 || AquaMind.memoryNotice.length > 0 || AquaMind.memories.length > 0
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    implicitHeight: Math.min(memoryReceiptsCol.implicitHeight, root.embedded ? 58 : memoryReceiptsCol.implicitHeight)
                    Layout.preferredHeight: implicitHeight
                    contentWidth: width
                    contentHeight: memoryReceiptsCol.implicitHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    interactive: contentHeight > height + 1
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AlwaysOff; visible: false; width: 0 }
                    ScrollBar.horizontal: ScrollBar { policy: ScrollBar.AlwaysOff; visible: false; height: 0 }
                    ColumnLayout {
                        id: memoryReceiptsCol
                        width: parent.width
                        spacing: 4
                Repeater {
                    model: AquaMind.toolReceipts
                    RowLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        spacing: 8
                        StyledText {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            elide: Text.ElideRight
                            textFormat: Text.PlainText
                            font.pixelSize: Appearance.font.pixelSize.smaller
                            color: Appearance.colors.colSubtext
                            text: modelData.field + ": " + modelData.beforeValue + " → " + modelData.afterValue + (modelData.rolledBack ? " (rolled back)" : "")
                        }
                        CompactIconButton {
                            iconName: "undo"
                            tooltipText: "Rollback preference update"
                            enabled: !AquaMind.busy && !modelData.rolledBack
                            onClicked: AquaMind.rollbackToolReceipt(String(modelData.receiptId))
                        }
                    }
                }
                StyledText {
                    visible: AquaMind.memoryNotice.length > 0
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    wrapMode: Text.WordWrap
                    textFormat: Text.PlainText
                    text: AquaMind.memoryNotice
                    font.pixelSize: Appearance.font.pixelSize.smaller
                    color: Appearance.colors.colSubtext
                }
                Repeater {
                    model: AquaMind.memories
                    RowLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 0
                        spacing: 8
                        StyledText {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            elide: Text.ElideRight
                            textFormat: Text.PlainText
                            text: modelData.scope + " · " + modelData.text
                        }
                        StyledText {
                            Layout.minimumWidth: 0
                            textFormat: Text.PlainText
                            color: Appearance.colors.colSubtext
                            font.pixelSize: Appearance.font.pixelSize.smaller
                            text: modelData.expires_ms === 0 ? Translation.tr("Until forgotten") : (modelData.expires_ms <= Date.now() ? Translation.tr("Expired") : Translation.tr("Expires")) + " · " + Qt.formatDateTime(new Date(modelData.expires_ms), "yyyy-MM-dd")
                        }
                        CompactIconButton {
                            iconName: "edit"
                            tooltipText: Translation.tr("Edit")
                            enabled: AquaMind.memoryEnabled && !AquaMind.busy
                            onClicked: {
                                root.memoryDraft = modelData.text;
                                root.memoryScope = modelData.scope;
                                root.memoryEditingId = modelData.id;
                            }
                        }
                        CompactIconButton {
                            iconName: "delete"
                            tooltipText: Translation.tr("Forget")
                            enabled: !AquaMind.busy
                            onClicked: AquaMind.forgetMemory(modelData.id)
                        }
                    }
                }
                    }
                }

                Rectangle {
                    id: userProfileSection
                    objectName: "aquaUserProfileSection"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    implicitHeight: userProfileCol.implicitHeight + 16
                    radius: 12
                    color: SettingsMaterialPreset.controlSurface
                    border.width: 1
                    border.color: SettingsMaterialPreset.controlBorderColor

                    ColumnLayout {
                        id: userProfileCol
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 8
                        spacing: 6

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 8
                            MaterialSymbol {
                                text: "person_search"
                                iconSize: 18
                                color: Appearance.colors.colPrimary
                            }
                            StyledText {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                elide: Text.ElideRight
                                textFormat: Text.PlainText
                                text: {
                                    const confLen = Array.isArray(AquaMind.userProfileConfirmed) ? AquaMind.userProfileConfirmed.length : 0;
                                    const pendLen = Array.isArray(AquaMind.userProfilePending) ? AquaMind.userProfilePending.length : 0;
                                    return "User Profile (" + confLen + " confirmed" + (pendLen > 0 ? " · " + pendLen + " pending" : "") + ")";
                                }
                                font.weight: Font.DemiBold
                            }
                            CompactIconButton {
                                objectName: "aquaRefreshUserProfileButton"
                                iconName: "auto_awesome"
                                tooltipText: "Scan memories & Nexus topics for user profile suggestions"
                                enabled: AquaMind.memoryEnabled && !AquaMind.busy
                                onClicked: AquaMind.refreshUserProfile(true)
                            }
                        }

                        StyledText {
                            visible: AquaMind.userProfileNotice.length > 0
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            wrapMode: Text.WordWrap
                            textFormat: Text.PlainText
                            text: AquaMind.userProfileNotice
                            font.pixelSize: Appearance.font.pixelSize.smaller
                            color: Appearance.colors.colSubtext
                        }

                        Flickable {
                            id: userProfileFlickable
                            visible: (Array.isArray(AquaMind.userProfilePending) && AquaMind.userProfilePending.length > 0) || (Array.isArray(AquaMind.userProfileConfirmed) && AquaMind.userProfileConfirmed.length > 0)
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                            readonly property real maxH: root.embedded ? 84 : 180
                            implicitHeight: Math.min(userProfileListCol.implicitHeight, maxH)
                            Layout.preferredHeight: implicitHeight
                            Layout.maximumHeight: maxH
                            contentWidth: width
                            contentHeight: userProfileListCol.implicitHeight
                            clip: true
                            boundsBehavior: Flickable.StopAtBounds
                            interactive: contentHeight > height + 1
                            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AlwaysOff; visible: false; width: 0 }
                            ScrollBar.horizontal: ScrollBar { policy: ScrollBar.AlwaysOff; visible: false; height: 0 }

                            ColumnLayout {
                                id: userProfileListCol
                                width: userProfileFlickable.width
                                spacing: 4

                                Repeater {
                                    model: Array.isArray(AquaMind.userProfilePending) ? AquaMind.userProfilePending : []
                                    RowLayout {
                                        required property var modelData
                                        required property int index
                                        objectName: "aquaPendingTrait-" + String(modelData?.id ?? index)
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        spacing: 6
                                        Rectangle {
                                            Layout.preferredHeight: 18
                                            Layout.preferredWidth: pendCatTxt.implicitWidth + 8
                                            radius: 5
                                            color: Qt.alpha(Appearance.colors.colPrimary, 0.16)
                                            StyledText {
                                                id: pendCatTxt
                                                anchors.centerIn: parent
                                                text: "Pending · " + String(modelData?.category ?? "")
                                                font.pixelSize: Appearance.font.pixelSize.smallest - 1
                                                color: Appearance.colors.colPrimary
                                            }
                                        }
                                        StyledText {
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            elide: Text.ElideRight
                                            textFormat: Text.PlainText
                                            text: String(modelData?.value ?? "") + (modelData?.conflictsWith ? " (updates existing)" : "")
                                            font.pixelSize: Appearance.font.pixelSize.smaller
                                        }
                                        CompactIconButton {
                                            objectName: "aquaConfirmTrait-" + String(modelData?.id ?? index)
                                            iconName: "check"
                                            tooltipText: "Confirm trait into local prompt profile"
                                            enabled: !AquaMind.busy
                                            onClicked: AquaMind.confirmProfileTrait(String(modelData?.id ?? ""))
                                        }
                                        CompactIconButton {
                                            objectName: "aquaRejectTrait-" + String(modelData?.id ?? index)
                                            iconName: "close"
                                            tooltipText: "Dismiss suggestion"
                                            enabled: !AquaMind.busy
                                            onClicked: AquaMind.rejectProfileTrait(String(modelData?.id ?? ""))
                                        }
                                    }
                                }

                                Repeater {
                                    model: Array.isArray(AquaMind.userProfileConfirmed) ? AquaMind.userProfileConfirmed : []
                                    RowLayout {
                                        required property var modelData
                                        required property int index
                                        objectName: "aquaConfirmedTrait-" + String(modelData?.id ?? index)
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        spacing: 6
                                        StyledText {
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            elide: Text.ElideRight
                                            textFormat: Text.PlainText
                                            text: String(modelData?.category ?? "general") + " · " + String(modelData?.value ?? "")
                                            font.pixelSize: Appearance.font.pixelSize.smaller
                                        }
                                        CompactIconButton {
                                            objectName: "aquaDeleteTrait-" + String(modelData?.id ?? index)
                                            iconName: "delete"
                                            tooltipText: "Remove trait from profile"
                                            enabled: !AquaMind.busy
                                            onClicked: AquaMind.deleteProfileTrait(String(modelData?.id ?? ""))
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
        }
    }
}
