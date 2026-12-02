import QtQuick
import Quickshell
import Quickshell.Wayland
import qs
import qs.services
import qs.services.deferred
import qs.modules.common
import qs.modules.abyss.looks
import "services"
import "modules/abyss/companion"
import "modules/abyss/companion/AquaPreferences.js" as AquaPreferences
import "modules/abyss/companion/AquaContextProtocol.js" as ContextProtocol
import "modules/abyss/companion/AquaBehaviorDirector.js" as Director

Item {
    id: root
    required property var host
    readonly property var outputHosts: host.outputs
    readonly property var mind: AquaMind
    readonly property var bridge: companionBridge
    property var contextState:ContextProtocol.newState()
    property var contextConnection:null
    property bool contextConnected:false
    property var contextIntent:({mode:"idle",reason:"disabled",expression:"idle",epoch:0})
    readonly property var contextFeed:host?.contextApiVersion===1 ? host.contextSource : null
    function disconnectContext(): void {
        contextSettle.stop()
        ContextProtocol.configure(contextState,false,"",Date.now())
        contextConnection=null;contextConnected=false;evaluateContext()
    }
    function connectContext(): void {
        if(host.session!==root){disconnectContext();return}
        if(!contextFeed) {
            if(host?.contextApiVersion===1 && root.companionEnabled && root.companionSessionVisible
                    && root.companionPreferences.contextEnabled
                    && (root.companionPreferences.contextFocusEnabled || root.companionPreferences.contextAiEnabled)
                    && !GlobalStates.screenLocked && !Appearance.gameModeMinimal
                    && !GameMode.hasFullscreenOnOutput(root.companionTargetOutput)
                    && !Notifications.gameModeSuppressionActive) {
                if(!contextConnected || !contextState.enabled) {
                    if(!ContextProtocol.configure(contextState,true,"0123456789abcdef",Date.now()).accepted){disconnectContext();return}
                    contextConnection=null;contextConnected=true
                }
                root.syncActiveDesktopFocus(ToplevelManager.activeToplevel?.appId || (CompositorService.isNiri ? NiriService.activeWindow?.app_id : "") || "")
                root.evaluateContext()
                return
            }
            disconnectContext();return
        }
        if(contextConnected && contextConnection===contextFeed && contextState.enabled)return
        const source=contextFeed,binding=source.bind(root)
        if(!binding || binding.version!==1
                || !ContextProtocol.configure(contextState,true,binding.generation,Date.now()).accepted){disconnectContext();return}
        contextConnection=source;contextConnected=true
        if(!source.activate(root,binding.generation))disconnectContext()
        else root.syncActiveDesktopFocus(ToplevelManager.activeToplevel?.appId || (CompositorService.isNiri ? NiriService.activeWindow?.app_id : "") || "")
    }
    property bool readingFocusActive:false
    onReadingFocusActiveChanged:root.syncQuietIdle()
    property bool quietIdle:false
    property bool companionMotionSettled:false
    property string previewAmbientProp:""
    property bool previewLaptopActive:false
    property int _contextRevision:0
    property bool _ambientEligible:false
    property bool _destroying:false
    function _syncAmbientEligible(): void {
        if (root._destroying || typeof root.visualContext !== "function")
            return
        const nextEligible = Director.proposeAmbientExpression(
            root.contextState.director,
            root.visualContext(false),
            {expression: "idle"},
            Date.now()
        ).accepted && !coworkController.active
        if (root._ambientEligible !== nextEligible)
            root._ambientEligible = nextEligible
    }
    Timer {
        id: coworkPolicySyncTimer
        interval: 0
        repeat: false
        onTriggered: if (!root._destroying) root.evaluateContext()
    }
    Timer {
        id: ambientEligibleSyncTimer
        interval: 0
        repeat: false
        onTriggered: if (!root._destroying) root._syncAmbientEligible()
    }
    readonly property string _coworkPolicyKey: [
        root.companionEnabled, root.companionSessionVisible,
        root.companionTargetOutput,
        root.contextConnected, root.previewLaptopActive, root.previewAmbientProp,
        GlobalStates.screenLocked, Appearance.gameModeMinimal,
        GameMode.hasFullscreenOnOutput(root.companionTargetOutput),
        Notifications.gameModeSuppressionActive,
        root.companionPreferences.animationsEnabled, AbyssStyle.motionEnabled,
        root.companionPreferences.contextEnabled, root.companionPreferences.contextFocusEnabled,
        root.companionPreferences.contextAiEnabled,
        root.companionCharacter
    ].join("|")
    on_CoworkPolicyKeyChanged: coworkPolicySyncTimer.restart()
    readonly property string _ambientEligibilityKey: [
        coworkController.active, AquaMind.hostIdle, root.readingFocusActive,
        TimerService.pomodoroRunning, root.companionPreferences.ambientEnabled,
        root.companionPreferences.ambientFocusEnabled,
        root.companionPreferences.ambientBatteryEnabled,
        root.companionPreferences.ambientMediaEnabled
    ].join("|")
    on_AmbientEligibilityKeyChanged: ambientEligibleSyncTimer.restart()
    function evaluateContext(): void {
        if (root._destroying)
            return
        if(contextConnected && !contextConnection) {
            if(!root.companionEnabled || !root.companionSessionVisible || !root.companionPreferences.contextEnabled
                    || (!root.companionPreferences.contextFocusEnabled && !root.companionPreferences.contextAiEnabled)
                    || GlobalStates.screenLocked || Appearance.gameModeMinimal
                    || GameMode.hasFullscreenOnOutput(root.companionTargetOutput)
                    || Notifications.gameModeSuppressionActive) {
                disconnectContext();return
            }
            contextState.lastReceivedMs=Date.now()
        } else if(!contextConnected && !contextFeed && root.companionEnabled && root.companionSessionVisible
                && root.companionPreferences.contextEnabled
                && (root.companionPreferences.contextFocusEnabled || root.companionPreferences.contextAiEnabled)
                && !Notifications.gameModeSuppressionActive && !contextConnect.running) {
            contextConnect.restart()
        }
        const local=root.outputHosts.find(window=>window.outputName===root.companionTargetOutput)?.extension?.directorContext
        contextIntent=ContextProtocol.observe(contextState,{
            enabled:companionEnabled && (local ? local.enabled===true : true),
            visible:companionSessionVisible,
            optedIn:(contextConnected && contextState.enabled) || root.previewLaptopActive,
            locked:GlobalStates.screenLocked,
            fullscreen:GameMode.hasFullscreenOnOutput(companionTargetOutput),
            gameMode:Appearance.gameModeMinimal,chatOpen:AquaMind.conversationOpen,
            modalOpen:Boolean(local?.modalOpen),
            dragging:Boolean(local?.dragging),
            manualTravel:Boolean(local?.manualTravel),
            portalTravel:Boolean(local?.portalTravel),
            dnd:Notifications.gameModeSuppressionActive,
            quiet:!AbyssStyle.motionEnabled || companionPreferences?.animationsEnabled!==true,
            idle:false},Date.now())
        if(!contextState.enabled)contextConnected=false
        const focusCategory=contextState.director?.focus ?? "none"
        const hasAgent=Object.keys(contextState.director?.sessions ?? ({})).length>0
        if(companionSessionVisible && !local?.modalOpen && companionBridge.visibility!=="present"
                && (focusCategory==="editor" || focusCategory==="terminal" || hasAgent || previewLaptopActive))
            companionBridge.show()
        if(contextConnected && contextState.enabled && !local?.modalOpen && focusCategory==="other" && !hasAgent && !previewLaptopActive) {
            if(!readingFocusActive && !readingFocusSettle.running)readingFocusSettle.restart()
        } else {
            readingFocusSettle.stop()
            readingFocusActive=false
        }
        if(coworkController) {
            root._contextRevision += 1
            coworkController.syncContext(root.contextState.director, root.coworkHostContext())
            if(coworkController.phase==="loop" && coworkController.hostContext
                    && Director.pollNeedsInput(contextState.director,coworkController.hostContext,Date.now()).eligible)
                coworkController.triggerCue("alert")
        }
        root._syncAmbientEligible()
        if(companionSessionVisible && root.previewAmbientProp.length===0
                && (focusCategory==="editor" || focusCategory==="terminal" || hasAgent || previewLaptopActive)
                && !coworkController.active && !contextSettle.running)
            contextSettle.restart()
        root.syncQuietIdle()
    }
    onContextFeedChanged: {disconnectContext();contextConnect.restart()}
    Connections {
        target:root.contextFeed
        ignoreUnknownSignals:true
        function onFrame(packet): void {
            const trusted=root.contextConnected && root.contextConnection===root.contextFeed
                && root.host.session===root
            let normalizedPacket=packet
            if(trusted && typeof packet==="string" && packet.includes('"kind":"focus"')) {
                const rawAppId=String(ToplevelManager.activeToplevel?.appId || (CompositorService.isNiri ? NiriService.activeWindow?.app_id : "") || (GlobalStates.settingsOverlayOpen ? root.lastActiveAppId : "") || "").trim().toLowerCase()
                const resolvedCat=root.categoryForAppId(rawAppId)
                if(resolvedCat!=="none") {
                    try {
                        const parsed=JSON.parse(packet)
                        if(parsed?.kind==="focus" && (parsed?.payload?.category==="none" || parsed?.payload?.category==="other")) {
                            parsed.payload.category=resolvedCat
                            normalizedPacket=JSON.stringify(parsed)
                        }
                    } catch(_err) {}
                }
            }
            const prevDir = root.contextState.director
            const prevEpoch = prevDir?.epoch ?? -1
            const prevFocus = prevDir?.focus ?? "none"
            const prevSessions = Object.keys(prevDir?.sessions ?? ({})).length
            const isHeartbeat = typeof normalizedPacket === "string"
                && /"kind"\s*:\s*"heartbeat"/.test(normalizedPacket)
            const accepted=ContextProtocol.accept(root.contextState,normalizedPacket,trusted,Date.now())
            if(accepted.accepted){
                const curDir = root.contextState.director
                const curEpoch = curDir?.epoch ?? -1
                const curFocus = curDir?.focus ?? "none"
                const curSessions = Object.keys(curDir?.sessions ?? ({})).length
                const stateChanged = curEpoch !== prevEpoch || curFocus !== prevFocus || curSessions !== prevSessions
                if (!isHeartbeat || stateChanged || curSessions > 0) {
                    root.evaluateContext()
                    if(accepted.finishedLong)coworkController.triggerCue("success")
                    if (!isHeartbeat || stateChanged)
                        contextSettle.restart()
                }
            }
            else if(!root.contextState.enabled){
                root.disconnectContext()
                if(root.contextFeed && root.host.session===root)contextReconnect.restart()
            }
        }
        function onRevoked(): void {root.disconnectContext()}
    }
    // Re-evaluate the Director's existing focus-settle deadline; this is not a
    // Focus session clock and never loads a model or starts a second actor.
    Timer {id:contextSettle;interval:750;onTriggered:root.evaluateContext()}
    Timer {id:readingFocusSettle;interval:450;onTriggered:{root.readingFocusActive=true;if(root.companionSessionVisible && companionBridge.visibility!=="present")companionBridge.show()}}
    Timer {
        id:quietIdleSettle
        interval:3000
        onTriggered:{
            root.companionMotionSettled=true
            root.quietIdle=!coworkController.active && !root.readingFocusActive
        }
    }
    Timer {id:contextConnect;interval:1;onTriggered:root.connectContext()}
    Timer {id:contextReconnect;interval:1000;onTriggered:root.connectContext()}
    function syncQuietIdle(): void {
        const steadyIdle = companionBridge.activity==="idle"
            && (!coworkController.active || coworkController.phase==="loop")
        if (steadyIdle) {
            if (root.companionMotionSettled)
                root.quietIdle=!coworkController.active && !root.readingFocusActive
            else if (!quietIdleSettle.running)
                quietIdleSettle.restart()
        } else {
            quietIdleSettle.stop()
            root.companionMotionSettled=false
            root.quietIdle=false
            coworkController.markActivity()
        }
    }
    Connections {
        target:companionBridge
        function onReadyChanged(): void {root.evaluateContext()}
        function onVisibilityChanged(): void {root.evaluateContext()}
        function onActivityChanged(): void {root.syncQuietIdle()}
    }
    property string lastActiveAppId:""
    function categoryForAppId(rawAppId): string {
        const id=String(rawAppId ?? "").trim().toLowerCase()
        return !id ? "none"
            : ["foot","footclient","kitty","alacritty","wezterm","org.wezfurlong.wezterm",
               "org.kde.konsole","org.gnome.terminal","com.mitchellh.ghostty"].includes(id) ? "terminal"
            : ["code","code-oss","vscodium","codium","dev.zed.zed","org.gnome.builder",
               "org.kde.kate","emacs","neovide","antigravity","google-antigravity",
               "cursor","windsurf","zed","obsidian"].includes(id) ? "editor" : "other"
    }
    function syncActiveDesktopFocus(rawAppId): void {
        const id=String(rawAppId ?? "").trim().toLowerCase()
        if(!id && GlobalStates.settingsOverlayOpen) return
        if(id.length>0 && id!==root.lastActiveAppId) {
            root.lastActiveAppId=id
            if(root.previewAmbientProp.length>0 || root.previewLaptopActive) {
                root.previewAmbientProp=""
                root.previewLaptopActive=false
                Director.acceptAgent(root.contextState.director,{word:"ended",token:"fedcba9876543210"},Date.now())
            }
        }
        if(!root.contextConnected || !root.contextState.enabled
                || !root.companionPreferences.contextFocusEnabled) return
        const cat=root.categoryForAppId(id || (GlobalStates.settingsOverlayOpen ? root.lastActiveAppId : ""))
        if(Director.setFocus(root.contextState.director,cat,Date.now()).accepted) {
            root.evaluateContext()
            contextSettle.restart()
        }
    }
    Connections {
        target:ToplevelManager
        function onActiveToplevelChanged(): void {
            root.syncActiveDesktopFocus(ToplevelManager.activeToplevel?.appId || (CompositorService.isNiri ? NiriService.activeWindow?.app_id : "") || "")
        }
    }
    Connections {
        target:CompositorService.isNiri ? NiriService : null
        ignoreUnknownSignals:true
        function onActiveWindowChanged(): void {
            root.syncActiveDesktopFocus(NiriService.activeWindow?.app_id || ToplevelManager.activeToplevel?.appId || "")
        }
    }
    Connections {
        target:AquaMind
        function onConversationOpenChanged(): void {root.evaluateContext()}
        function onHostBlockedChanged(): void {root.evaluateContext()}
    }
    Connections {
        target:root.host
        ignoreUnknownSignals:true
        function onSessionChanged(): void {contextConnect.restart()}
    }
    readonly property var companionOptions: Config.options?.abyss?.companion
    readonly property var companionPreferences: AquaPreferences.normalize(companionOptions)
    readonly property string selectedCompanion: companionPreferences.character
    readonly property bool alternatingCompanions: companionPreferences.alternateCompanions
    property string companionCharacter: selectedCompanion
    Binding {target:AquaMind;property:"character";value:root.companionCharacter}
    function resetCompanionCast(): void {
        companionCharacter=selectedCompanion
        for (const window of root.outputHosts) window.resetCompanionCast()
    }
    onSelectedCompanionChanged: Qt.callLater(root.resetCompanionCast)
    onAlternatingCompanionsChanged: if (!alternatingCompanions) Qt.callLater(root.resetCompanionCast)
    readonly property bool companionEnabled: Config.ready && companionPreferences.enabled
    Binding {target:AquaPocket;property:"hostAvailable";value:root.companionSessionVisible && root.companionInteractive}
    Binding {target:AquaMind;property:"hostVisible";value:root.companionSessionVisible && companionBridge.ready && companionBridge.visibility==="present"}
    Binding {target:AquaMind;property:"hostIdle";value:companionBridge.activity==="idle"}
    Binding {
        target:AquaMind;property:"hostBlocked"
        value:!root.companionSessionVisible || !root.companionPreferences.animationsEnabled
            || !AbyssStyle.motionEnabled || Notifications.notificationPolicyActive
            || GameMode.hasFullscreenOnOutput(root.companionTargetOutput)
            || root.outputHosts.find(window=>window.outputName===root.companionTargetOutput)?.extension?.ambientBlocked !== false
    }
    Connections {
        target:AquaMind
        function onReactionRequested(expression): void {
            root.presentAiExpression(expression)
        }
    }
    function visualContext(includeActiveProp = true): var {
        const local=root.outputHosts.find(window=>window.outputName===root.companionTargetOutput)?.extension?.directorContext
        if(!local)return null
        return Object.assign({},local,{
            enabled:root.companionEnabled && local.enabled===true,
            visible:root.companionSessionVisible && companionBridge.visibility==="present",
            locked:GlobalStates.screenLocked,gameMode:Appearance.gameModeMinimal,
            fullscreen:GameMode.hasFullscreenOnOutput(root.companionTargetOutput),
            dnd:Notifications.gameModeSuppressionActive,chatOpen:AquaMind.conversationOpen,
            ambientOptIn:root.companionPreferences.ambientEnabled
                && (root.companionPreferences.ambientFocusEnabled || root.companionPreferences.ambientBatteryEnabled
                    || root.companionPreferences.ambientMediaEnabled),idle:AquaMind.hostIdle || root.readingFocusActive || TimerService.pomodoroRunning || (includeActiveProp && ambientController.activeProp.length>0),
            motionEnabled:root.companionPreferences.animationsEnabled && AbyssStyle.motionEnabled})
    }
    function coworkHostContext(): var {
        const base=visualContext()
        if(!base)return null
        const targetExt=root.outputHosts.find(window=>window.outputName===root.companionTargetOutput)?.extension
        return Object.assign({},base,{
            idle:false,
            optedIn:(root.contextConnected && root.contextState.enabled) || root.previewLaptopActive,
            coworkEnabled:Boolean(targetExt?.actor) && root.companionEnabled && root.previewAmbientProp.length===0
                && ((root.contextConnected && (root.companionPreferences.contextEnabled || root.companionPreferences.contextAiEnabled))
                    || root.previewLaptopActive),
            grounded:targetExt?.actor ? targetExt.actor.surfaceSupported!==false && !targetExt.actor.flying : false,
            character:root.companionCharacter,
            quiet:!base.motionEnabled
        })
    }
    readonly property var cowork: coworkController
    readonly property var companionCoworkPose: coworkController.pose
    readonly property bool companionCoworkPropVisible: coworkController.renderProp
    readonly property string companionCoworkClip: coworkController.clip
    readonly property string companionCoworkPhase: coworkController.phase
    readonly property bool _waylandIdleSupported: Quickshell.env("QT_QPA_PLATFORM") !== "offscreen"
        && String(Quickshell.env("WAYLAND_DISPLAY") ?? "").length > 0
    Loader {
        id: deepAfkIdleMonitorLoader
        active: root.companionEnabled && root.companionSessionVisible && root._waylandIdleSupported
        sourceComponent: Component {
            IdleMonitor {
                enabled: true
                timeout: 180
                respectInhibitors: true
            }
        }
    }
    readonly property bool deepAfkIdle: Boolean(deepAfkIdleMonitorLoader.item?.enabled && deepAfkIdleMonitorLoader.item?.isIdle)
        && !AquaMind.conversationOpen && !AquaMind.isWorking && !AquaPocket.opened
    IdleMonitor {
        id: coworkIdleMonitor
        enabled: root.companionEnabled && root.companionSessionVisible && coworkController.active
        timeout: 60
        respectInhibitors: false
        onIsIdleChanged: {
            if (!isIdle)
                coworkController.markActivity()
        }
    }
    readonly property bool coworkUserIdle: coworkIdleMonitor.enabled && coworkIdleMonitor.isIdle
    AquaCoworkController {
        id:coworkController
        objectName:"companionCoworkController"
        character:root.companionCharacter
        quietSettled:root.companionMotionSettled
        userIdle:root.coworkUserIdle
        powerProfile: AbyssRenderPolicy.powerProfile
        powerSaver: AbyssRenderPolicy.powerSaver
        onActiveChanged:root.syncQuietIdle()
        onPhaseChanged:root.syncQuietIdle()
    }
    function presentAiExpression(expression): bool {
        const proposal=Director.proposeAiExpression(contextState.director,visualContext(),{expression:expression},Date.now())
        return proposal.accepted && proposal.epoch===contextState.director.epoch
            && companionBridge.sendIntent(proposal.expression,proposal.intensity,proposal.ttlMs)
    }
    function presentAmbientExpression(expression): bool {
        const proposal=Director.proposeAmbientExpression(contextState.director,visualContext(),{expression:expression},Date.now())
        return proposal.accepted && proposal.epoch===contextState.director.epoch
            && companionBridge.sendIntent(proposal.expression,proposal.intensity,proposal.ttlMs)
    }
    function presentAmbientPerformance(expression,gesture): void {
        if(!presentAmbientExpression(expression)) {
            ambientController.clearPerformance()
            return
        }
        if(root.companionPreferences.soundEnabled && root.companionSessionVisible && !Notifications.gameModeSuppressionActive) {
            try { Audio.playEvent(expression === "alert" ? "batteryLow" : "notification") } catch(_e) {}
        }
        if(!gesture)return
        const target=root.outputHosts.find(window=>window.outputName===root.companionTargetOutput)?.extension
        if(target && !target.ambientBlocked)target.actor?.perform(gesture)
    }
    readonly property string companionAmbientProp: root.previewAmbientProp.length>0 ? root.previewAmbientProp : ambientController.activeProp
    readonly property string companionAmbientActivity: root.previewAmbientProp.length>0 ? root.previewAmbientProp : ambientController.activeActivity
    property int _cavaSubId: 0
    readonly property bool _targetOutputAmbientBlocked:
        root.outputHosts.find(window => window.outputName === root.companionTargetOutput)?.extension?.ambientBlocked !== false
    readonly property bool _musicBeatActive: root.companionEnabled && root.companionSessionVisible
        && root.companionPreferences.ambientMediaEnabled && root.companionPreferences.animationsEnabled
        && AbyssStyle.motionEnabled && !coworkController.active && !root._targetOutputAmbientBlocked
        && Boolean(MprisController?.activePlayer?.isPlaying)
    property real companionMusicBeatLevel: 0.0
    function _refreshCompanionMusicBeat(): void {
        let next = 0.0
        if (root._musicBeatActive && typeof CavaService !== "undefined" && CavaService && CavaService.audioSignalActive) {
            const pts = CavaService.points
            if (Array.isArray(pts) && pts.length > 0) {
                const take = Math.min(8, pts.length)
                let sum = 0.0
                for (let i = 0; i < take; ++i) sum += Number(pts[i] ?? 0)
                next = Math.max(0.0, Math.min(1.0, (sum / take) / Math.max(20.0, Number(CavaService.normalizationCeiling ?? 100))))
            }
        }
        const prev = root.companionMusicBeatLevel
        if ((next === 0.0) !== (prev === 0.0) || Math.abs(next - prev) >= 0.015)
            root.companionMusicBeatLevel = next
    }
    Connections {
        target: typeof CavaService !== "undefined" ? CavaService : null
        enabled: root._musicBeatActive
        function onFramePublished(): void { root._refreshCompanionMusicBeat() }
        function onAudioSignalActiveChanged(): void { root._refreshCompanionMusicBeat() }
    }
    on_MusicBeatActiveChanged: {
        if (typeof CavaService !== "undefined" && CavaService) {
            if (_musicBeatActive && _cavaSubId <= 0 && typeof CavaService.subscribe === "function")
                _cavaSubId = CavaService.subscribe(12)
            else if (!_musicBeatActive && _cavaSubId > 0 && typeof CavaService.unsubscribe === "function") {
                CavaService.unsubscribe(_cavaSubId)
                _cavaSubId = 0
            }
        }
        root._refreshCompanionMusicBeat()
    }
    AquaAmbientController {
        id:ambientController
        objectName:"companionAmbientController"
        liveliness:root.companionPreferences.ambientLiveliness
        permitted:root.companionEnabled && root.companionPreferences.ambientEnabled
            && (root.companionPreferences.ambientFocusEnabled || root.companionPreferences.ambientBatteryEnabled
                || root.companionPreferences.ambientMediaEnabled)
            && root.companionSessionVisible && !Notifications.gameModeSuppressionActive
            && !GameMode.hasFullscreenOnOutput(root.companionTargetOutput)
            && root.companionPreferences.animationsEnabled && AbyssStyle.motionEnabled
        consentKey:[root.companionPreferences.ambientFocusEnabled,
            root.companionPreferences.ambientBatteryEnabled,root.companionPreferences.ambientMediaEnabled].join(":")
        eligible:root._ambientEligible
        focusPhase:permitted && root.companionPreferences.ambientFocusEnabled
            ? TimerService.pomodoroRunning
                ? (TimerService.pomodoroPaused ? "paused" : TimerService.pomodoroBreak ? "break" : "focus")
                : (root.readingFocusActive ? "focus" : "off")
            : "unavailable"
        powerBand:permitted && root.companionPreferences.ambientBatteryEnabled
            ? !Battery.available ? "unavailable" : !Battery.onBattery ? "charging"
                : Battery.isLow ? "low" : "normal" : "unavailable"
        playback:permitted && root.companionPreferences.ambientMediaEnabled
            ? !MprisController.activePlayer ? "unavailable"
                : MprisController.activePlayer.isPlaying ? "playing" : "paused" : "unavailable"
        idleState:permitted && root.companionPreferences.ambientFocusEnabled
            ? (AquaMind.hostIdle && (root.quietIdle || (root.contextState.frame?.idle ?? false)) ? "idle" : "active") : "unavailable"
        resultCategory:permitted && root.companionPreferences.ambientFocusEnabled
            ? (["none","success","failure"].includes(root.contextState.frame?.result ?? "")
                ? root.contextState.frame.result : "none") : "unavailable"
        onPerformanceRequested:(expression,gesture)=>root.presentAmbientPerformance(expression,gesture)
    }
    readonly property string companionTargetOutput: GlobalStates.resolveOutputName(
        companionPreferences.output ?? "", Config.options?.bar?.screenList ?? [])
    readonly property string companionEdge: (Config.options?.bar?.vertical ? (Config.options?.bar?.bottom ? "right" : "left") : (Config.options?.bar?.bottom ? "bottom" : "top"))
    readonly property string companionHomeEdge: ["top","right","bottom","left"].includes(companionPreferences.edge)
        ? companionPreferences.edge : companionEdge
    readonly property real companionHomeAlong: companionPreferences.along
    readonly property real companionScale: companionPreferences.size
    readonly property bool companionInteractive: companionPreferences.interactive
    readonly property bool companionSessionVisible: companionEnabled
        && companionTargetOutput.length > 0
        && !GlobalStates.screenLocked
        && !Appearance.gameModeMinimal
        && (!GameMode.hasFullscreenOnOutput(companionTargetOutput)
            || (!companionPreferences.hideInFullscreen
                && (Config.options?.abyss?.perimeter?.visibleInFullscreen ?? false)))

    function syncCompanionVisibility(): void {
        if (root.companionSessionVisible)
            companionBridge.show()
        else
            companionBridge.hide()
    }

    onCompanionSessionVisibleChanged: root.syncCompanionVisibility()

    CompanionBridge {
        id: companionBridge
        // Guard the development binary override as well as the dispatcher.
        // An inherited ALIS_COMPANIOND must not bypass default-off.
        binaryPath: root.companionEnabled ? (Quickshell.env("ALIS_COMPANIOND") ?? "") : ""
        useNativeDispatcher: root.companionEnabled
        personality: root.companionPreferences.personality
        appearanceFrequency: root.companionPreferences.appearanceFrequency
        idlePaused: root.deepAfkIdle
    }
function chat(): void {
    if (!root.companionSessionVisible || !root.companionInteractive || !AquaMind.talkEnabled) return
    if (AquaMind.conversationOpen) {AquaMind.dismiss();return}
    companionBridge.show()
    companionBridge.sendEvent("hover",true)
    for (const window of root.outputHosts)
        if(window.outputName===root.companionTargetOutput)window.requestCompanionChat()
}
function voice(): void {
    if (!root.companionSessionVisible || !root.companionInteractive || !AquaMind.talkEnabled) return
    companionBridge.show()
    companionBridge.sendEvent("hover",true)
    if (!AquaMind.conversationOpen) {
        for (const window of root.outputHosts)
            if(window.outputName===root.companionTargetOutput)window.requestCompanionChat()
    }
    if (typeof AquaMind.openVoiceMode === "function") AquaMind.openVoiceMode(null, true)
    else if (typeof AquaMind.toggleVoiceInput === "function") AquaMind.toggleVoiceInput(true)
}
function toggleVoice(): void {
    if (AquaMind.ttsSpeaking || AquaMind.voiceReplySpeaking) {
        AquaMind.stopVoiceTts()
        return
    }
    if (AquaMind.voiceModeOpen || AquaMind.voiceRecording) {
        AquaMind.cancelVoiceMode()
        return
    }
    root.voice()
}
function stopSpeaking(): void {
    if (typeof AquaMind.stopVoiceTts === "function") AquaMind.stopVoiceTts()
}
function panicStop(): void {
    if (typeof AquaMind.panicStop === "function") AquaMind.panicStop()
    companionBridge.sendEvent("hover", false)
}
function pocket(): void {
    if (!root.companionSessionVisible || !root.companionInteractive || !AquaPocket.permitted) return
    if (AquaPocket.opened) {AquaPocket.close();return}
    companionBridge.show()
    companionBridge.sendEvent("hover",true)
    for (const window of root.outputHosts)
        if(window.outputName===root.companionTargetOutput && window.extension?.requestCompanionPocket)
            window.extension.requestCompanionPocket()
}
function sendFiles(pathsJson, openFloating = true): void {
    const raw = String(pathsJson ?? "").trim()
    if (!raw) return
    let list = []
    try {
        const parsed = JSON.parse(raw)
        if (Array.isArray(parsed)) list = parsed
        else if (typeof parsed === "string" && parsed.trim().length > 0) list = [parsed]
    } catch (_e) {
        list = [raw]
    }
    const urls = list
        .map(p => String(p ?? "").trim())
        .filter(p => p.length > 0)
        .map(p => p.startsWith("file://") ? p : ("file://" + p.split("/").map(seg => encodeURIComponent(seg)).join("/")))
    if (urls.length === 0) return
    const revealFloating = openFloating !== false
    if (revealFloating) {
        companionBridge.show()
        companionBridge.sendEvent("hover", true)
    }
    if (AquaPocket.permitted) {
        AquaPocket.addFilesBatched(urls, revealFloating ? "picker" : "drop", revealFloating)
        if (revealFloating) {
            for (const window of root.outputHosts)
                if (window.outputName === root.companionTargetOutput && window.extension?.requestCompanionPocket)
                    window.extension.requestCompanionPocket()
        }
    }
}
function attachFiles(pathsJson, openFloating = true): void {
    const revealFloating = openFloating !== false
    if (revealFloating ? !root.companionSessionVisible : !root.companionEnabled) return
    const raw = String(pathsJson ?? "").trim()
    if (!raw) return
    let list = []
    try {
        const parsed = JSON.parse(raw)
        if (Array.isArray(parsed)) list = parsed
        else if (typeof parsed === "string" && parsed.trim().length > 0) list = [parsed]
    } catch (_e) {
        list = [raw]
    }
    let added = 0
    for (const p of list) {
        const clean = String(p ?? "").trim()
        if (clean && typeof AquaMind.attachFile === "function" && AquaMind.attachFile(clean))
            added++
    }
    if (added > 0 && revealFloating) {
        companionBridge.show()
        companionBridge.sendEvent("hover", true)
        for (const window of root.outputHosts)
            if (window.outputName === root.companionTargetOutput)
                window.requestCompanionChat()
    }
}
function askWithFiles(pathsJson, promptText): void {
    if (!root.companionSessionVisible) return
    const raw = String(pathsJson ?? "").trim()
    let list = []
    try {
        const parsed = JSON.parse(raw)
        if (Array.isArray(parsed)) list = parsed
        else if (typeof parsed === "string" && parsed.trim().length > 0) list = [parsed]
    } catch (_e) {
        if (raw.length > 0) list = [raw]
    }
    if (typeof AquaMind.askWithFiles === "function") {
        AquaMind.askWithFiles(list, String(promptText ?? ""))
    } else {
        root.attachFiles(pathsJson)
        if (String(promptText ?? "").trim().length > 0 && typeof AquaMind.sendMessage === "function")
            AquaMind.sendMessage(String(promptText ?? "").trim())
    }
    companionBridge.show()
    companionBridge.sendEvent("hover", true)
    for (const window of root.outputHosts)
        if (window.outputName === root.companionTargetOutput)
            window.requestCompanionChat()
}
function previewTurn(): bool {
    if (!root.companionSessionVisible) return false
    companionBridge.show()
    companionBridge.sendEvent("hover", true)
    for (const window of root.outputHosts) {
        if (window.outputName === root.companionTargetOutput && window.extension?.previewCompanionTurn)
            return window.extension.previewCompanionTurn()
    }
    return false
}
function trick(kind = ""): bool {
    if (!root.companionSessionVisible) return false
    companionBridge.show()
    companionBridge.sendEvent("hover", true)
    for (const window of root.outputHosts) {
        if (window.outputName === root.companionTargetOutput && window.extension?.triggerCompanionTrick)
            return window.extension.triggerCompanionTrick(kind)
    }
    AquaGamification.triggerTrick(kind || root.companionCharacter)
    return true
}
function celebrate(kind = "confetti"): void {
    if (!root.companionSessionVisible) return
    for (const window of root.outputHosts) {
        if (window.outputName === root.companionTargetOutput && window.extension?.triggerCompanionCelebrate)
            window.extension.triggerCompanionCelebrate(kind)
    }
}
function previewProp(kind): void {
    if (!root.companionSessionVisible) return
    const mode=String(kind ?? "").trim().toLowerCase()
    companionBridge.show()
    companionBridge.sendEvent("hover",true)
    for (const window of root.outputHosts)
        if(window.outputName===root.companionTargetOutput && window.extension?.ensureCompanionPresent)
            window.extension.ensureCompanionPresent(true)
    if (["book","coffee","thought","headphones","folder","terminal","magnifying_glass","sparkle","umbrella","moon","palette"].includes(mode)) {
        root.previewLaptopActive=false
        Director.acceptAgent(root.contextState.director,{word:"ended",token:"fedcba9876543210"},Date.now())
        root.previewAmbientProp=mode
        if (coworkController.active) coworkController.revoke()
        root.evaluateContext()
    } else if (mode==="none" || mode==="clear") {
        root.previewAmbientProp=""
        root.previewLaptopActive=false
        Director.acceptAgent(root.contextState.director,{word:"ended",token:"fedcba9876543210"},Date.now())
        root.evaluateContext()
    } else if (mode==="laptop") {
        root.previewAmbientProp=""
        root.previewLaptopActive=true
        Director.acceptAgent(root.contextState.director,{word:"working",token:"fedcba9876543210"},Date.now())
        root.evaluateContext()
        contextSettle.restart()
    } else {
        root.previewAmbientProp=""
        root.previewLaptopActive=false
        Director.acceptAgent(root.contextState.director,{word:"ended",token:"fedcba9876543210"},Date.now())
        root.evaluateContext()
    }
}
function status(): string {
    const outputs=[]
    for (let i=0;i<root.outputHosts.length;i++)
        outputs.push(root.outputHosts[i].companionStatus())
    return JSON.stringify({enabled:root.companionEnabled,
        context:{connected:root.contextConnected,mode:root.contextIntent.mode,
            reason:root.contextIntent.reason,epoch:root.contextIntent.epoch,
            focus:root.contextState.director?.focus ?? "none"},
        pocket:{permitted:AquaPocket.permitted,opened:AquaPocket.opened,
            busy:AquaPocket.busy,count:AquaPocket.items.length},
        cowork:{active:coworkController.active,phase:coworkController.phase,
            clip:coworkController.clip,renderProp:coworkController.renderProp},
        ambient:{prop:root.companionAmbientProp,activity:root.companionAmbientActivity,
            focusPhase:ambientController.focusPhase},
        sessionVisible:root.companionSessionVisible,
        targetOutput:root.companionTargetOutput,
        backend:{ready:companionBridge.ready,
            requestedVisible:companionBridge.requestedVisible,
            visibility:companionBridge.visibility,
            sequence:companionBridge.inboundSeq,
            restartAttempts:companionBridge.restartAttempts},outputs:outputs})
}

    Component.onCompleted: {root.syncCompanionVisibility();root.syncQuietIdle();contextConnect.start()}
    Component.onDestruction: {
        if (_cavaSubId > 0 && typeof CavaService !== "undefined" && CavaService && typeof CavaService.unsubscribe === "function")
            CavaService.unsubscribe(_cavaSubId)
        _cavaSubId = 0
        AquaPocket.hostAvailable=false
        AquaPocket.revoke()
        root.disconnectContext()
        root._destroying = true
        AquaMind.hostVisible=false
        AquaMind.hostIdle=false
        AquaMind.hostBlocked=true
        AquaMind.cancel()
        AquaMind.dismiss()
        companionBridge.hide()
    }
}
