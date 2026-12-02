import QtQuick
import QtQuick.Shapes
import qs.modules.abyss.looks
import qs.modules.common
import "AquaExpressions.js" as Expressions
import "CompanionMotion.js" as Motion
import "CompanionCast.js" as Cast
import "AquaAttention.js" as Attention

Item {
    id: root
    property string character: "aqua"
    property bool tentacleGrip: false
    property real gripProgress: 0
    property string turnEffect: ""
    property real turnProgress: 0
    property string equippedAccessory: "none"
    property string equippedClothes: "none"
    property string equippedAura: "none"
    property string equippedEffect: "none"
    property string equippedBehavior: "none"
    property int celebrationSeq: 0
    property string celebrationKind: ""
    property int trickSeq: 0
    property string trickKind: ""
    property int actionSeq: 0
    property string actionId: ""
    property bool behaviorBlocked: false
    readonly property var curves: Motion.forCharacter(character)
    property bool presentationManaged: false
    property real portalReveal: 1
    property string pairedAction: ""
    property real pairedProgress: -1
    property string edge: "top"
    property real edgeOffset: 120
    property real reveal: 1
    property real gazeX: 0
    property real gazeY: 0
    property real energy: 0.45
    property real bodySquash: 0
    property real bodyStretch: 0
    property real bodyLean: 0
    property real bodyTip: 0
    property real ripple: 0
    property real eyeOpen: 1
    property real mouthCurve: 0.12
    property real pulse: 0
    property string expression: ""
    property string mood: "calm"
    property string activity: "idle"
    property bool interactive: true
    property bool motionEnabled: AbyssStyle.motionEnabled
    property bool effectsEnabled: Appearance.effectsEnabled && renderQuality !== "performance"
    property string powerProfile: AbyssRenderPolicy.powerProfile
    property bool bubblesEnabled: root.effectsEnabled
    property bool nearbyInteraction: false
    property bool quietSettled: false
    property real motionScale: 1
    property string renderQuality: "quality"
    property real translucency: 0.16
    property bool travelEnabled: false
    property string travelMode: "walk"
    readonly property string effectiveTravelMode: Motion.travelMode(travelMode)
    property bool surfaceSupported: true
    property int travelDuration: 1000
    property real travelArc: 0
    property real travelNormalX: 0
    property real travelNormalY: -1
    property real standingAngle: 0
    property string appearClip: "emerge"
    readonly property string activeAppearClip: curves.clips[appearClip] ? appearClip : "emerge"
    property real appearanceOffsetX: 0
    property real appearanceOffsetY: 0
    readonly property bool appearanceArcActive:
        !leaving && !peeking && activeAppearClip!=="emerge"
        && presentation<.999
        && Math.hypot(appearanceOffsetX,appearanceOffsetY)>.1
    readonly property real appearanceJourney: appearanceArcActive ? presentation : 1
    property string hideClip: "dive"
    readonly property string activeHideClip: curves.clips[hideClip] ? hideClip : "dive"
    property string reactionExpression: ""
    property string ambientProp: ""
    property real musicBeatLevel: 0.0
    property var coworkPose: null
    property bool coworkPropVisible: false
    property bool thinking: false
    property string thinkingPhase: ""
    readonly property bool thinkingActive: thinking || activity === "thinking"
    property bool pocketDragActive: false
    property real pocketDragX: 0
    property real pocketDragY: 0
    readonly property real orientRad: (upright ? standingAngle : edge === "left" ? 90 : edge === "right" ? -90 : edge === "bottom" ? 180 : 0) * Math.PI / 180
    readonly property real orientCos: Math.cos(orientRad)
    readonly property real orientSin: Math.sin(orientRad)
    readonly property real dragFaceX: Math.max(-1, Math.min(1, pocketDragX * orientCos + pocketDragY * orientSin))
    readonly property real dragFaceY: Math.max(-1, Math.min(1, -pocketDragX * orientSin + pocketDragY * orientCos))
    readonly property real swallowPhase: droplet.swallowPhase
    readonly property real tangentDirection: travelDirection*Math.cos(standingAngle*Math.PI/180)+travelDirectionY*Math.sin(standingAngle*Math.PI/180)
    property real travelPhase: 0
    property real travelFromX: 0
    property real travelFromY: 0
    property real travelToX: 0
    property real travelToY: 0
    property string gesture: ""
    property real gesturePhase: 1
    readonly property string presentationAction: presentation<.999 && !peeking ? (leaving ? activeHideClip : activeAppearClip) : ""
    readonly property bool portalWalking: effectiveTravelMode==="portal" && surfaceSupported && portalReveal>.01 && presentation>.99 && !dragging && !leaving
    readonly property string motionAction: {
        const thinkingClip = (!moving && !dragging && !portalWalking && !leaving && thinkingActive && !coworkPropVisible) ? "inspect" : ""
        const action=pairedAction || (dragging ? "drag" : moving ? effectiveTravelMode : portalWalking ? "run" : gesture || presentationAction || thinkingClip)
        return Motion.retired(action) ? "" : action
    }
    readonly property string faceExpression: Expressions.resolve(reactionExpression || expression,mood,activity)
    property real travelDirection: 1
    property real travelDirectionY: 0
    property bool pointerFresh: false
    property real pointerX: 0
    property real pointerY: 0
    property bool dragEnabled: false
    property bool hardResetting: false
    property real dragStartX: 0
    property real dragStartY: 0
    readonly property bool dragging: dragHandler.active
    property string emergenceEdge: edge
    property bool upright: false
    property bool connectedWater: false
    property bool curvedImmersion: false
    property real presentation: 0
    readonly property bool peeking: reveal>0 && reveal<.99
    readonly property real footContactOffset: Cast.footContactOffset(character)
    property real floorAlignment: upright && surfaceSupported ? (height/2-footContactOffset)*Math.cos(standingAngle*Math.PI/180) : 0
    property real sideAlignment: upright && surfaceSupported ? -(width/2-footContactOffset)*Math.sin(standingAngle*Math.PI/180) : 0
    Behavior on sideAlignment { enabled: root.motionEnabled && !root.hardResetting; NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
    Behavior on floorAlignment { enabled: root.motionEnabled && !root.hardResetting; NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
    property bool initialized: false
    property bool managedPlacement: false
    property real targetX: 0
    property real targetY: 0
    property string activeEmergenceEdge: emergenceEdge
    property bool leaving: false
    readonly property bool relocating: relocation.running
    readonly property bool inputReady: presentation > 0.99 && reveal > 0.99 && portalReveal>.99 && !relocating
        && !hardResetting && (dragging || !managedPlacement || travelEnabled || (Math.abs(x-targetX)<0.1 && Math.abs(y-targetY)<0.1))
    readonly property bool materialReady: droplet.materialReady
    readonly property bool softwareFallback: droplet.softwareFallback
    readonly property bool moving: travelTween.running
    readonly property bool walking: (moving && surfaceSupported && ["walk","run"].includes(effectiveTravelMode)) || portalWalking
    readonly property bool rolling: false // Retained diagnostic API; AC-R05 retires whole-body turns.
    readonly property bool flying: dragging || (moving && !walking)
    readonly property bool gesturing: gestureTween.running
    readonly property real viewCos: Math.cos(standingAngle*Math.PI/180)
    readonly property real viewSin: Math.sin(standingAngle*Math.PI/180)
    readonly property real baseViewYaw: (moving || portalWalking)
        ? (walking ? tangentDirection : travelDirection) * (walking ? 32 : 20)
        : peeking ? emergenceEdge==="left" ? 22 : emergenceEdge==="right" ? -22 : 0 : -15
    readonly property var attention: Attention.resolve(moving || portalWalking || dragging,
        travelDirection*viewCos+travelDirectionY*viewSin, -travelDirection*viewSin+travelDirectionY*viewCos,
        pointerFresh || hovered,
        hovered ? droplet.hoverGazeX : pointerX*viewCos+pointerY*viewSin,
        hovered ? droplet.hoverGazeY : -pointerX*viewSin+pointerY*viewCos,
        peeking && emergenceEdge==="left" ? .4 : peeking && emergenceEdge==="right" ? -.4 : gazeX,
        peeking && emergenceEdge==="top" ? .3 : peeking && emergenceEdge==="bottom" ? -.3 : gazeY,
        faceExpression,(moving || portalWalking) ? tangentDirection : Math.abs(baseViewYaw)>=25 ? baseViewYaw : 0)
    readonly property real emergenceNormal: leaving
        ? curves.sample(activeHideClip, "normal", 1-presentation)
        : curves.sample(peeking ? "emerge" : activeAppearClip, "normal", presentation)
    readonly property bool verticalEdge: !upright && (edge === "left" || edge === "right")
    readonly property bool hovered: droplet.hovered
    signal chatRequested()
    signal pocketRequested()
    signal activated()
    signal settingsRequested()
    signal travelCompleted()
    signal dragStarted()
    signal dragPositionRequested(real x, real y)
    signal dragEnded()
    signal gestureCompleted(string action)
    signal petted(string character)
    function triggerTrick(kind = ""): void {
        droplet.triggerTrick(kind)
    }
    function containsScenePoint(scenePt): bool {
        if (!root.visible || !scenePt)
            return false
        const dropPt = droplet.mapFromItem(null, scenePt.x, scenePt.y)
        if (dropPt.x >= 0 && dropPt.y >= 0
                && dropPt.x <= droplet.width && dropPt.y <= droplet.height)
            return true
        const localPt = root.mapFromItem(null, scenePt.x, scenePt.y)
        return localPt.x >= 0 && localPt.y >= 0
            && localPt.x <= root.width && localPt.y <= root.height
    }
    function stopTravel(): void { travelTween.stop() }
    function stopGesture(): void { gestureTween.stop(); gesture="";gesturePhase=1 }
    function swallowPocketFiles(count = 1, px = 38, py = 8): void {
        droplet.triggerPocketSwallow(count, px, py)
    }
    function swallowPocketFilesFromItem(sourceItem, count = 1, px = 38, py = 8): void {
        const pt = sourceItem ? droplet.mapFromItem(sourceItem, px, py) : Qt.point(px, py)
        droplet.triggerPocketSwallow(count, pt.x, pt.y)
    }
    function perform(action): bool {
        if (!visible || !motionEnabled || !curves.clips[action] || dragging || moving) return false
        stopGesture();gesture=action;gesturePhase=0
        gestureTween.duration=curves.clips[action].duration;gestureTween.start()
        return true
    }
    function updateTravel(): void {
        const t=effectiveTravelMode==="jump" ? curves.sample("jump","journey",travelPhase) : travelPhase
        const height=travelArc>0 ? curves.sample(effectiveTravelMode==="jump" ? "jump" : "fly","height",travelPhase)*travelArc : 0
        x=travelFromX+(travelToX-travelFromX)*t
        y=travelFromY+(travelToY-travelFromY)*t+height*travelNormalY
        x+=height*travelNormalX
    }
    onTravelPhaseChanged: if (moving) updateTravel()
    function present(value): void {
        presentationTween.stop()
        leaving=value<presentation
        if (!motionEnabled || hardResetting) {presentation=value;return}
        presentationTween.from=value>.99 && presentation<.99 && !leaving && activeAppearClip!=="emerge" ? 0 : presentation
        presentationTween.to=value
        presentationTween.duration=leaving ? curves.clips[activeHideClip].duration : peeking ? 480 : curves.clips[activeAppearClip].duration
        presentationTween.start()
    }
    function carryTo(px,py): void {
        stopTravel();relocation.stop()
        x=px;y=py
    }
    function resetTo(px, py, sourceEdge): void {
        hardResetting=true
        stopTravel(); stopGesture(); relocation.stop(); presentationTween.stop()
        presentation=0; leaving=false; activeEmergenceEdge=sourceEdge
        x=px; y=py
        hardResetting=false
        // Geometry can relocate an already revealed actor without changing
        // reveal's value. Re-arm emergence even when that binding is unchanged.
        Qt.callLater(root.synchronizePresentation)
    }
    function adoptTo(px,py,sourceEdge,value): void {
        hardResetting=true
        stopTravel();stopGesture();relocation.stop();presentationTween.stop()
        x=px;y=py;activeEmergenceEdge=sourceEdge;leaving=false;presentation=value
        hardResetting=false
    }
    function synchronizePresentation(): void { if (!presentationManaged && typeof present === "function") present(reveal) }
    function checkArrival(): void {
        if (initialized && travelEnabled && !moving && !dragging && !relocating
                && presentation>.99 && Math.abs(x-targetX)<.1 && Math.abs(y-targetY)<.1)
            travelCompleted()
    }
    onMovingChanged: if (!moving) Qt.callLater(root.checkArrival)
    onPresentationChanged: if (presentation>.99) Qt.callLater(root.checkArrival)
    function place(): void {
        if (!initialized || !managedPlacement || hardResetting) return
        // Presence adopts the destination only while the portal body is hidden.
        // A caller retaining travelEnabled must not also start a flight tween.
        if (effectiveTravelMode==="portal") return
        if (Math.abs(x-targetX)<0.01 && Math.abs(y-targetY)<0.01) return
        if (dragging || !motionEnabled || reveal <= 0 || presentation < 0.01
                || (!travelEnabled && !relocating && presentation > 0.99 && activeEmergenceEdge === emergenceEdge
                    && Math.hypot(x - targetX, y - targetY) <= Math.max(width, height) * 0.85)) {
            stopTravel()
            relocation.stop()
            activeEmergenceEdge = emergenceEdge
            x = targetX; y = targetY
            Qt.callLater(root.checkArrival)
        } else if (travelEnabled) {
            relocation.stop()
            stopGesture()
            activeEmergenceEdge=emergenceEdge
            stopTravel()
            travelFromX=x;travelFromY=y;travelToX=targetX;travelToY=targetY
            travelPhase=0;travelTween.duration=travelDuration
            travelTween.easing.type=effectiveTravelMode==="fly" ? Easing.InOutSine : Easing.Linear
            travelTween.start()
        } else {
            stopTravel()
            relocation.restart()
        }
    }
    onTargetXChanged: Qt.callLater(root.place)
    onTargetYChanged: Qt.callLater(root.place)
    onScaleChanged: if (initialized && managedPlacement && !dragging && !moving && !relocating) {
        x = targetX; y = targetY
    }

    implicitWidth: verticalEdge ? 98 : 112
    implicitHeight: verticalEdge ? 112 : 98
    visible: presentation > 0.001
    // The actor itself must not crop jump/stumble entrances that travel
    // sideways beyond its resting footprint. Water-side masking is handled by
    // the directional emergence viewport below.
    clip: false

    onRevealChanged: if (initialized && !presentationManaged) {
        if (reveal <= 0) {
            stopTravel(); stopGesture(); relocation.stop()
            // Arrival changes the selected water edge after the last target
            // position. Dive through that edge, not the old drag/visit origin.
            activeEmergenceEdge=emergenceEdge
        }
        if (!presentationManaged) present(reveal)
    }
    onTravelEnabledChanged: if (!travelEnabled) stopTravel(); else Qt.callLater(root.place)
    Component.onCompleted: {
        initialized = true
        if (managedPlacement) { x=targetX; y=targetY }
        activeEmergenceEdge = emergenceEdge
        if (!presentationManaged) present(reveal)
    }
    onMotionEnabledChanged: if (!motionEnabled) { stopTravel(); stopGesture(); relocation.stop(); synchronizePresentation() }
    // Standalone animation nodes can really be stopped at their current value.
    // Behavior's nested nodes reject stop(), breaking hover/drag interruption.
    NumberAnimation { id: presentationTween; target: root; property: "presentation" }
    NumberAnimation {
        id: travelTween; target: root; property: "travelPhase"; from: 0; to: 1
        onFinished: {root.updateTravel();Qt.callLater(root.checkArrival)}
    }
    NumberAnimation {
        id: gestureTween; target: root; property: "gesturePhase"; from: 0; to: 1
        onFinished: {const action=root.gesture;root.gesture="";root.gestureCompleted(action)}
    }

    DragHandler {
        id: dragHandler
        objectName: "aquaDragHandler"
        target: null
        enabled: root.dragEnabled && root.interactive && root.inputReady
        acceptedButtons: Qt.LeftButton
        cursorShape: active ? Qt.ClosedHandCursor : Qt.OpenHandCursor
        onActiveChanged: {
            if (active) {
                root.dragStartX=root.x; root.dragStartY=root.y
                root.stopTravel(); root.stopGesture(); relocation.stop()
                root.dragStarted()
            } else root.dragEnded()
        }
        onCentroidChanged: if (active) {
            root.dragPositionRequested(root.dragStartX+centroid.scenePosition.x-centroid.scenePressPosition.x,
                root.dragStartY+centroid.scenePosition.y-centroid.scenePressPosition.y)
        }
    }

    // Water rings share the presentation clock and accent, with no new timer.
    Item {
        id: waterRings
        visible: !root.connectedWater && root.motionEnabled && root.effectsEnabled && root.presentation>.001 && root.presentation<.999
        width: 70; height: 13
        x: root.activeEmergenceEdge === "left" ? -width/2 : root.activeEmergenceEdge === "right" ? root.width-width/2 : (root.width-width)/2
        y: root.activeEmergenceEdge === "top" ? -height/2 : root.activeEmergenceEdge === "bottom" ? root.height-height/2 : (root.height-height)/2
        rotation: root.activeEmergenceEdge === "left" || root.activeEmergenceEdge === "right" ? 90 : 0
        opacity: Math.sin(Math.PI*root.presentation)
        scale: .6+root.presentation*.7
        Repeater {
            model: 2
            Shape {
                id: waterRing
                required property int index
                width: 70-index*16; height: 13-index*3
                anchors.centerIn: parent
                preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    fillColor: "transparent"; strokeColor: Qt.alpha(AbyssStyle.accent,.75)
                    strokeWidth: .8
                    startX: 0; startY: waterRing.height/2
                    PathArc { x: waterRing.width; y: waterRing.height/2; radiusX: waterRing.width/2; radiusY: waterRing.height/2 }
                    PathArc { x: 0; y: waterRing.height/2; radiusX: waterRing.width/2; radiusY: waterRing.height/2 }
                }
            }
        }
    }
    SequentialAnimation {
        id: relocation
        ScriptAction { script: root.leaving = true }
        NumberAnimation { target: root; property: "presentation"; to: 0; duration: curves.clips.dive.duration }
        ScriptAction {
            script: {
                root.activeEmergenceEdge = root.emergenceEdge
                root.x = root.targetX; root.y = root.targetY
                root.leaving = false
            }
        }
        NumberAnimation { target: root; property: "presentation"; to: root.reveal; duration: curves.clips.emerge.duration }
    }

    Item {
        id: emergenceViewport
        objectName: "aquaEmergenceViewport"
        readonly property real margin: Math.max(180,
            Math.abs(root.appearanceOffsetX)+root.width,
            Math.abs(root.appearanceOffsetY)+root.height)
        x: root.activeEmergenceEdge === "right" ? -margin
            : root.activeEmergenceEdge === "top" || root.activeEmergenceEdge === "bottom" ? -margin : 0
        y: root.activeEmergenceEdge === "bottom" ? -margin
            : root.activeEmergenceEdge === "left" || root.activeEmergenceEdge === "right" ? -margin : 0
        width: root.activeEmergenceEdge === "top" || root.activeEmergenceEdge === "bottom"
            ? root.width+margin*2 : root.width+margin
        height: root.activeEmergenceEdge === "left" || root.activeEmergenceEdge === "right"
            ? root.height+margin*2 : root.height+margin
        // Keep the underwater half hidden, but leave the visible half-plane
        // and tangent direction large enough for launch
        // poses and the full water-to-landing arc.
        clip: !root.curvedImmersion && root.presentation < .999 && root.emergenceNormal >= 0

        Item {
            id: emergenceLayer
            width: 76; height: 92
            x: -emergenceViewport.x + (root.width-width)/2 + root.sideAlignment
            y: -emergenceViewport.y + (root.height-height)/2 + root.floorAlignment
            transform: [
            Translate {
                // Jump-style presentation starts at the selected water opening
                // and travels tangentially while the authored normal track
                // supplies the rise/fall, producing a real arc to the landing
                // point instead of a vertical hop in place.
                x: root.emergenceNormal * root.width * (root.activeEmergenceEdge === "left" ? -1 : root.activeEmergenceEdge === "right" ? 1 : 0)
                    + root.appearanceOffsetX * (1-root.appearanceJourney)
                y: root.emergenceNormal * root.height * (root.activeEmergenceEdge === "top" ? -1 : root.activeEmergenceEdge === "bottom" ? 1 : 0)
                    + root.appearanceOffsetY * (1-root.appearanceJourney)
            },
            Scale {
                origin.x: emergenceLayer.width / 2; origin.y: emergenceLayer.height / 2
                xScale: root.presentationAction ? 1 : curves.sample("emerge", "scaleX", root.presentation)
                yScale: root.presentationAction ? 1 : curves.sample("emerge", "scaleY", root.presentation)
            }
        ]
        WaterDropletBody {
            id: droplet
            character: root.character
            tentacleGrip: root.tentacleGrip
            gripProgress: root.gripProgress
            turnEffect: root.turnEffect
            turnProgress: root.turnProgress
            equippedAccessory: root.equippedAccessory
            equippedClothes: root.equippedClothes
            equippedAura: root.equippedAura
            equippedEffect: root.equippedEffect
            equippedBehavior: root.equippedBehavior
            celebrationSeq: root.celebrationSeq
            celebrationKind: root.celebrationKind
            trickSeq: root.trickSeq
            trickKind: root.trickKind
            actionSeq: root.actionSeq
            actionId: root.actionId
            behaviorBlocked: root.behaviorBlocked || root.moving || root.walking || root.flying
                || root.dragging || root.leaving || root.peeking || root.gesturing
                || root.presentation < 0.99 || root.tentacleGrip || root.turnEffect !== ""
            onPetted: ch => root.petted(ch)
            width: 76; height: 92
            visible: root.visible
            gazeX: root.pocketDragActive ? root.dragFaceX : root.attention.x
            gazeY: root.pocketDragActive ? root.dragFaceY : root.attention.y
            energy: root.energy
            motionEnabled: root.motionEnabled && visible
            quietSettled: root.quietSettled
            motionScale: root.motionScale
            renderQuality: root.renderQuality
            translucency: root.translucency
            walking: root.walking
            flying: root.flying
            motionAction: root.motionAction
            motionProgress: root.pairedProgress>=0 ? root.pairedProgress : root.moving && root.effectiveTravelMode==="jump" ? root.travelPhase
                : root.gesture ? root.gesturePhase : root.presentationAction ? root.leaving ? 1-root.presentation : root.presentation : -1
            grounded: root.surfaceSupported && !root.flying
            dragging: root.dragging
            traveling: root.moving || root.portalWalking
            leaving: root.leaving
            ambientProp: root.presentation > 0.99 && !root.leaving && !root.peeking && !root.moving && !root.portalWalking && !root.dragging ? root.ambientProp : ""
            musicBeatLevel: root.musicBeatLevel
            coworkPose: root.presentation > 0.99 && !root.leaving && !root.peeking && !root.moving && !root.portalWalking && !root.dragging ? root.coworkPose : null
            coworkPropVisible: root.presentation > 0.99 && !root.leaving && !root.peeking && !root.moving && !root.portalWalking && !root.dragging && root.coworkPropVisible
            thinking: root.presentation > 0.99 && !root.leaving && !root.peeking && !root.moving && !root.portalWalking && !root.dragging && root.thinkingActive
            thinkingStage: root.thinkingPhase
            pocketDragActive: root.pocketDragActive
            walkingDirection: (root.upright ? root.tangentDirection : root.travelDirection) * (root.upright || root.edge === "top" || root.edge === "left" ? 1 : -1)
            viewYaw: root.pocketDragActive ? root.dragFaceX * 28
                : (root.moving || root.portalWalking || root.peeking) ? root.baseViewYaw
                : root.attention.source === "pointer" ? root.attention.x * 22 : root.baseViewYaw
            viewPitch: root.pocketDragActive ? root.dragFaceY * 16
                : root.attention.source === "pointer" ? root.attention.y * 12 : 0
            effectsEnabled: root.effectsEnabled
            powerProfile: root.powerProfile
            bubblesEnabled: root.bubblesEnabled
            nearbyInteraction: root.nearbyInteraction || root.pointerFresh || root.hovered || root.dragging || root.moving || root.portalWalking || root.gesturing || (root.presentation > 0.001 && root.presentation < 0.999)
            stateSquash: root.motionEnabled ? root.bodySquash : 0
            stateStretch: root.motionEnabled ? root.bodyStretch : 0
            stateLean: root.motionEnabled ? root.bodyLean : 0
            stateTip: root.motionEnabled ? root.bodyTip : 0
            ripple: root.ripple
            eyeOpen: root.motionEnabled ? (curves.clips[root.motionAction]?.tracks.eyeOpen
                ? curves.sample(root.motionAction,"eyeOpen",root.pairedProgress>=0 ? root.pairedProgress : root.gesture ? root.gesturePhase : root.leaving ? 1-root.presentation : root.presentation) : root.eyeOpen) : 1
            mouthCurve: root.mouthCurve
            pulse: root.pulse
            expression: root.faceExpression
            reveal: 1
            enabled: root.interactive && root.inputReady
            opacity: Math.min(1, root.presentation * 4)*root.portalReveal
            orientationAngle: root.upright ? root.standingAngle : root.edge === "left" ? 90 : root.edge === "right" ? -90 : root.edge === "bottom" ? 180 : 0
            // Centered bounds contain the rotated clickable body for all four
            // output edges. Verified in the offscreen four-edge prototype; keep
            // compositor input-mask changes as a separate qualification gate.
            transformOrigin: Item.Center
            anchors.centerIn: parent
            onChatRequested: root.chatRequested()
            onPocketRequested: root.pocketRequested()
            onPressed: root.activated()
            onSettingsRequested: root.settingsRequested()
        }
        }
    }
}
