import QtQuick
import QtQuick.Shapes
import QtQuick.Window
import qs.modules.abyss.looks
import qs.modules.common
import qs.modules.common.functions
import "AquaExpressions.js" as Expressions
import "AquaPreferences.js" as Preferences
import "CompanionMotion.js" as Motion
import "CompanionCast.js" as Cast
import "AquaPose.js" as Pose
import "OctoRig.js" as OctoRig
import "WardrobeAnchors.js" as WardrobeAnchors
import "WardrobeCatalog.js" as WardrobeCatalog

Item {
    id: root
    objectName: "aquaLiquidBody"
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
    property var accessoryVisualOverride: null
    property var clothesVisualOverride: null
    property var auraVisualOverride: null
    property var effectVisualOverride: null
    property int _lastActionSeq: 0
    property int _lastTrickSeq: 0
    readonly property var _accVisual: accessoryVisualOverride ? accessoryVisualOverride : WardrobeAnchors.resolveCatalogVisual(WardrobeCatalog, "accessory", equippedAccessory)
    readonly property bool crownHatCoversBlowhole: Boolean(_accVisual && WardrobeAnchors.coversBlowhole(_accVisual.template))
    readonly property bool actionActive: actionPlayer.active
    readonly property string effectiveExpression: actionPlayer.activeExpression !== "" ? actionPlayer.activeExpression : (behaviorDirector.activeExpression !== "" ? behaviorDirector.activeExpression : root.expression)
    readonly property string effectiveAmbientProp: root.ambientProp !== "" ? root.ambientProp : behaviorDirector.activeProp
    readonly property real effectiveEnergy: Math.max(0, Math.min(1, root.energy + behaviorDirector.energyOffset + actionPlayer.energyBoost))
    readonly property real effectiveGazeX: Math.max(-1, Math.min(1, root.gazeX + behaviorDirector.lookGazeX))
    readonly property real effectiveGazeY: Math.max(-1, Math.min(1, root.gazeY + behaviorDirector.lookGazeY))
    readonly property real humTilt: behaviorDirector.humming ? Math.sin(behaviorDirector.humSway * Math.PI * 2) * 3.8 : 0
    property real napSquash: behaviorDirector.napping ? 0.35 : 0
    Behavior on napSquash { enabled: root.motionEnabled; NumberAnimation { duration: 480; easing.type: Easing.InOutSine } }
    property real smoothedLookYaw: behaviorDirector.lookYaw
    property real smoothedLookPitch: behaviorDirector.lookPitch
    Behavior on smoothedLookYaw { enabled: root.motionEnabled; NumberAnimation { duration: 420; easing.type: Easing.InOutCubic } }
    Behavior on smoothedLookPitch { enabled: root.motionEnabled; NumberAnimation { duration: 420; easing.type: Easing.InOutCubic } }
    readonly property alias actionPlayerItem: actionPlayer
    readonly property alias behaviorDirectorItem: behaviorDirector
    readonly property alias effectPlayerItem: wardrobeEffect
    function triggerBehaviorHabit(index = -1): bool { return index >= 0 ? behaviorDirector.triggerHabit(index) : behaviorDirector.triggerNextHabit() }
    readonly property bool octopus: character==="octo"
    readonly property bool marineCustom: Cast.isMarineCustom(character)
    readonly property var curves: Motion.forCharacter(character)
    readonly property var headCenter: octopus ? project(0,OctoRig.geometry.headOffset,0) : ({x:0,y:0,z:0,scale:1})
    readonly property real headSize: OctoRig.geometry.headSize
    property bool _wardrobeReady: false
    readonly property var _wardrobeTierMeta: {
        const ids = [root.equippedAccessory, root.equippedClothes, root.equippedAura, root.equippedEffect, root.equippedBehavior]
        let bestRank = 0
        let bestItem = null
        let bestColorRank = 0
        let bestColors = null
        for (let i = 0; i < ids.length; ++i) {
            const raw = String(ids[i] ?? "")
            if (!raw || raw === "none") continue
            const it = WardrobeCatalog.byId(raw)
            if (!it) continue
            const r = WardrobeCatalog.tierRank(it.tier)
            if (r > bestRank) {
                bestRank = r
                bestItem = it
            }
            const cols = it.visual && Array.isArray(it.visual.colors) && it.visual.colors.length >= 2 ? it.visual.colors : null
            if (cols && r >= bestColorRank) {
                bestColorRank = r
                bestColors = cols
            }
        }
        let resolvedColors = bestColors
        if (!resolvedColors && bestItem && bestRank >= 2) {
            const tInfo = WardrobeCatalog.tierInfo(bestItem.tier)
            const tierHex = (tInfo && tInfo.color) ? String(tInfo.color) : "#a78bfa"
            resolvedColors = [tierHex, Qt.lighter(Qt.color(tierHex), 1.28).toString(), "#fef08a"]
        }
        return ({
            rank: bestRank,
            tier: bestItem ? String(bestItem.tier || "common") : "none",
            item: bestItem,
            colors: resolvedColors ? WardrobeAnchors.normalizeColors(resolvedColors, [root.accentColor, Qt.lighter(root.accentColor, 1.3), "#fef08a"]) : null
        })
    }
    readonly property int highestWardrobeTierRank: _wardrobeTierMeta.rank
    readonly property bool _auraAlreadyMythic: root.auraActive && WardrobeCatalog.itemTierRank(root.equippedAura) >= 6
    readonly property color _infusedAccentBase: {
        if (!root.effectsEnabled || root.highestWardrobeTierRank < 5 || !root._wardrobeTierMeta.colors)
            return accentColor
        const cols = root._wardrobeTierMeta.colors
        if (root.highestWardrobeTierRank >= 6) {
            const mythicTint = root.mixColor(Qt.color(cols[0]), Qt.color(cols[1]), 0.35)
            return root.mixColor(accentColor, mythicTint, 0.36)
        }
        return root.mixColor(accentColor, Qt.color(cols[0]), 0.24)
    }
    property string expression: "idle"
    property color accentColor: AbyssStyle.accent
    property real hoverAmount: hovered ? 1 : 0
    readonly property color liquidAccent: ColorUtils.colorWithLightness(_infusedAccentBase,
        Math.min(.82, _infusedAccentBase.hslLightness + hoverAmount * .035 + tapPulse * .018))
    readonly property color reflectionColor: ColorUtils.colorWithLightness(_infusedAccentBase, 0.85 + hoverAmount * .04)
    property real energy: 0.45
    property real gazeX: 0
    property real gazeY: 0
    property bool motionEnabled: AbyssStyle.motionEnabled && visible
    property bool quietSettled: false
    property real motionScale: 1
    property bool effectsEnabled: Appearance.effectsEnabled && renderQuality !== "performance"
    property string powerProfile: AbyssRenderPolicy.powerProfile
    property bool bubblesEnabled: root.effectsEnabled
    property bool nearbyInteraction: false
    property bool floorReflectionEnabled: false
    property string renderQuality: "quality"
    property real translucency: 0.16
    readonly property int qualityLevel: Preferences.renderTier(renderQuality)
    readonly property bool detailedEffects: effectsEnabled && qualityLevel > 0
    property real squash: 0
    property real bob: 0
    property real sway: 0
    property real shimmer: 0
    property real orbitPhase: 0
    // Continuous (never quantised) orbit angle: stepping it in 1-2 degree
    // increments made the bubbles visibly judder at 7-15 Hz.
    readonly property real orbitAngle: (((orbitPhase % 1) + 1) % 1) * Math.PI * 2
    property real thinkingDriftPhase: 0
    readonly property real thinkingOrbitAngle: thinkingDriftPhase * Math.PI * 2
    readonly property real effectiveOrbitAngle: orbitAngle + thinkingOrbitAngle
    readonly property real orbitSpeedFactor: root.thinking ? 1.25 : 1.0
    // Appearance follows the power profile automatically: Power Saver keeps
    // the same 3D bubbles, just fewer of them, and eases their orbit to rest
    // when nothing is happening.
    readonly property int bubbleCount: !root.bubblesEnabled ? 0 : root.powerSaverActive ? Math.min(4, root.qualityLevel > 0 ? 4 : 3) : root.qualityLevel > 1 ? 8 : root.qualityLevel > 0 ? 6 : 3
    readonly property color thinkingBubbleColor: thinkingStage === "tool" ? "#68f5ff" : (thinkingStage === "deep" ? "#b89cff" : (thinkingStage === "drafting" ? "#ffe394" : Qt.lighter(liquidAccent, 1.38)))
    readonly property color thinkingSparkColor: thinkingStage === "tool" ? "#e0ffff" : (thinkingStage === "deep" ? "#f4eeff" : (thinkingStage === "drafting" ? "#fff8d6" : "#f5fdff"))
    function mixColor(a: color, b: color, t: real): color {
        const w = Math.max(0, Math.min(1, t))
        return Qt.rgba(a.r + (b.r - a.r) * w, a.g + (b.g - a.g) * w, a.b + (b.b - a.b) * w, a.a + (b.a - a.a) * w)
    }
    readonly property var _bubblePhaseDeltas: {
        const count = Math.max(1, root.bubbleCount)
        const twoPi = Math.PI * 2
        const out = []
        for (let i = 0; i < count; ++i) {
            const idle = Expressions.bubblePhase[i] ?? 0
            const harm = (i / count) * twoPi
            out.push((((harm - idle + Math.PI) % twoPi + twoPi) % twoPi) - Math.PI)
        }
        return out
    }
    function bubbleOrbitPoint(index: int, lagRad: real): var {
        const count = Math.max(1, root.bubbleCount)
        const idlePhase = Expressions.bubblePhase[index] ?? 0
        const phaseDelta = root._bubblePhaseDeltas[index] ?? 0
        const blend = Math.max(0, Math.min(1, root.thinkingBlend))
        const blendedPhase = idlePhase + phaseDelta * blend
        const angle = root.effectiveOrbitAngle + blendedPhase - lagRad
        const oc = Math.cos(angle)
        const os = Math.sin(angle)
        const wavePulse = blend > 0.001
            ? (0.5 + 0.5 * Math.sin(root.thinkingPhase * Math.PI * 2 - index * (Math.PI * 2 / count)))
            : 0
        const rx = blend > 0.001 ? (47 - blend * 0.8 + (wavePulse - 0.5) * 2.2 * blend) : 47
        const idleY = 4.14 - 37 * os
        const thinkCy = root.octopus ? 13.0 : 8.5
        const thinkY = thinkCy + (wavePulse - 0.5) * 6.5 - 36.5 * os
        const localX = rx * oc
        const localY = blend > 0.001 ? (idleY + (thinkY - idleY) * blend) : idleY
        const localZ = (25 + blend * 2.5) * os
        const r = root.poseRotation
        const sx = localX * root.poseScaleX
        const sy = localY * root.poseScaleY
        const sz = localZ * root.poseDepthScale
        const depth = r[6] * sx + r[7] * sy + r[8] * sz
        return {
            x: 38 + (r[0] * sx + r[1] * sy + r[2] * sz),
            y: 46.14 - (r[3] * sx + r[4] * sy + r[5] * sz),
            depth: depth,
            wavePulse: wavePulse
        }
    }
    property real stateSquash: 0
    property real stateStretch: 0
    property real stateLean: 0
    property real stateTip: 0
    property real orientationAngle: 0
    property real viewYaw: -15
    property real viewPitch: 0
    property real rollingAngle: 0 // Legacy input retained but no longer controls body pose.
    property var coworkPose: null
    property bool coworkPropVisible: false
    property bool thinking: false
    property string thinkingStage: ""
    property real thinkingPhase: 0
    readonly property real thinkingWave: thinking ? (0.5 - 0.5 * Math.cos(thinkingPhase * Math.PI * 2)) : 0
    property real thinkingBlend: thinking ? 1 : 0
    Behavior on thinkingBlend { enabled: root.motionEnabled; NumberAnimation { duration: 320; easing.type: Easing.OutCubic } }
    readonly property bool propDampsInspect: thinking && (effectiveAmbientProp === "book" || effectiveAmbientProp === "coffee")
    property real musicBeatLevel: 0.0
    readonly property real musicBeatSway: (effectiveAmbientProp === "headphones" || musicBeatLevel > 0.02) ? Math.sin(shimmer * Math.PI * 6) * (2.5 + musicBeatLevel * 5.5) : 0
    readonly property real thinkingFloatY: -thinkingBlend * (propDampsInspect || coworkPropVisible ? (0.8 + thinkingWave * 1.0) : (thinkingStage === "deep" ? (3.0 + thinkingWave * 2.6) : (2.6 + thinkingWave * 2.4)))
    readonly property real effectiveGaitLift: propDampsInspect ? gait.lift * 0.35 : gait.lift
    readonly property real effectiveGaitRoll: propDampsInspect ? gait.roll * 0.42 : gait.roll
    readonly property real effectiveGaitPitch: propDampsInspect ? gait.pitch * 0.42 : gait.pitch
    readonly property real modelRoll: effectiveGaitRoll + actionPlayer.roll + root.humTilt + (coworkPose?.roll ?? musicBeatSway)
    readonly property real modelYaw: viewYaw + smoothedLookYaw + gait.yaw + actionPlayer.yaw + (coworkPose?.yaw ?? 0)
    readonly property real modelPitch: viewPitch + smoothedLookPitch + effectiveGaitPitch + actionPlayer.pitch + (coworkPose?.pitch ?? (effectiveAmbientProp==="book" ? 5 : 0))
    // These three angles feed five ShaderEffect instances (torso + four
    // limbs). Convert each shared pose angle once per pose revision instead of
    // repeating identical degree-to-radian work in every consumer.
    readonly property real modelYawRadians: modelYaw * Math.PI / 180
    readonly property real modelPitchRadians: modelPitch * Math.PI / 180
    readonly property real modelRollRadians: modelRoll * Math.PI / 180
    // Small ambient/cowork downward glances (<=7°) still tilt faceOverlay via
    // poseRotation while keeping the 76x76 droplet shader on its analytic fast
    // path instead of 32-40 step 3D raymarching every frame.
    readonly property real materialPitchRadians: (!gait.active && !root.dragging && !root.traveling && Math.abs(modelPitch) <= 7.0) ? 0 : modelPitchRadians
    // Shader uniforms below are identical across repeated limb/droplet
    // delegates. Construct each shared QVector4D once per input revision.
    readonly property vector4d materialRenderingUniform: Qt.vector4d(qualityLevel, translucency, 0, 0)
    // Small hands/feet/orbital droplets cover very few pixels but otherwise
    // pay the same tiered liquid ray cost as the 76 px torso. Tier 0 keeps the
    // same implicit surface/material shader while dropping high-tier secondary
    // traces and studio-light detail that is sub-pixel at these sizes.
    readonly property vector4d smallMaterialRenderingUniform: Qt.vector4d(0, translucency, 0, 0)
    readonly property vector4d zeroPoseUniform: Qt.vector4d(0, 0, 0, 0)
    readonly property vector4d limbMotionUniform: (octopus || tentacleGrip) ? Qt.vector4d(shimmer, 0, pulse, effectsEnabled ? 1 : 0) : zeroPoseUniform
    readonly property vector4d limbOpticsUniform: (octopus || tentacleGrip) ? Qt.vector4d(modelYawRadians, 3, 0, 0) : zeroPoseUniform
    readonly property vector4d handPoseUniform: zeroPoseUniform
    readonly property vector4d footPoseUniform: zeroPoseUniform
    readonly property vector4d limbPoseUniform: zeroPoseUniform
    readonly property vector4d dropletMotionUniform: Qt.vector4d(0.35, 0, pulse, 0)
    readonly property vector4d dropletOpticsUniform: Qt.vector4d(0, 1, 0, 0)
    readonly property var poseRotation: Pose.rotation(modelYaw,modelPitch,modelRoll)
    readonly property real poseScaleX: gait.scaleX
    readonly property real poseScaleY: gait.scaleY
    readonly property real poseDepthScale: 1 / (poseScaleX * poseScaleY)
    function project(x,y,z): var {return Pose.project(poseRotation,x,y,z,poseScaleX,poseScaleY)}
    function projectX(x: real, y: real, z: real): real {
        const r = poseRotation
        return r[0] * (x * poseScaleX) + r[1] * (y * poseScaleY) + r[2] * (z * poseDepthScale)
    }
    function projectY(x: real, y: real, z: real): real {
        const r = poseRotation
        return r[3] * (x * poseScaleX) + r[4] * (y * poseScaleY) + r[5] * (z * poseDepthScale)
    }
    function projectZ(x: real, y: real, z: real): real {
        const r = poseRotation
        return r[6] * (x * poseScaleX) + r[7] * (y * poseScaleY) + r[8] * (z * poseDepthScale)
    }
    property bool walking: false
    property bool flying: false
    property bool grounded: true
    property bool dragging: false
    property bool traveling: false
    property bool leaving: false
    property string ambientProp: ""
    property string motionAction: ""
    property real motionProgress: -1
    property real walkingDirection: 1
    property real ripple: 0
    property real eyeOpen: 1
    property real mouthCurve: 0.12
    property real pulse: 0
    property real reveal: 1
    property real reactionPhase: 1
    readonly property real reactionLift: curves.sample("hop", "lift", reactionPhase) * 0.6
    property real reactionRipple: 0
    property real shine: 0
    property real tapPhase: 1
    property real tapPulse: 0
    property real tapX: 38
    property real tapY: 48
    property bool pocketDragActive: false
    property real swallowPhase: 1
    property real chompPhase: 0
    property int swallowCount: 1
    property real swallowStartX: 38
    property real swallowStartY: 8
    readonly property var expressionProfile: Expressions.profile(effectiveExpression)
    property real expressionSquash: expressionProfile.squash
    readonly property real motionAmount: motionEnabled ? AbyssStyle.motionIntensity * motionScale : 0
    readonly property bool hovered: hoverHandler.hovered
    // Qt reports handler positions in this item's already rotated coordinates.
    readonly property real hoverGazeX: Math.max(-1,Math.min(1,(hoverHandler.point.position.x-width/2)/(width/2)))
    readonly property real hoverGazeY: Math.max(-1,Math.min(1,(hoverHandler.point.position.y-height/2)/(height/2)))
    // QSB reflection reuse may leave status Uncompiled after drawing. A real
    // presented frame and a supported API are the authoritative readiness.
    property bool framePresented: false
    readonly property bool softwareFallback: GraphicsInfo.api === GraphicsInfo.Software
    readonly property bool marine3DMode: marineCustom && !softwareFallback && GraphicsInfo.api !== GraphicsInfo.Null
    readonly property bool sharkGrin: character === "shark" && (["happy", "excited", "surprised"].includes(String(expressionProfile?.name ?? effectiveExpression ?? "")) || mouthCurve > 0.28 || chompPhase > 0.05)
    readonly property bool materialReady: framePresented && GraphicsInfo.api !== GraphicsInfo.Software
        && GraphicsInfo.api !== GraphicsInfo.Null && material.status !== ShaderEffect.Error
    Window.onWindowChanged: root.framePresented = false
    Connections {
        target: root.Window.window
        enabled: !root.framePresented
        function onFrameSwapped(): void { root.framePresented = true }
    }
    signal chatRequested()
    signal pocketRequested()
    signal pressed()
    signal petted(string character)
    signal settingsRequested()
    property int _effectTriggerSeq: 0
    property string _effectBurstOverride: ""
    property int _effectTierRankOverride: 0
    property var _effectPaletteOverride: null
    function _playEffectBurst(burstOverride = "", tierRankOv = 0, paletteOv = null): void {
        if (!effectsEnabled || !motionEnabled) return
        _effectBurstOverride = String(burstOverride || "")
        _effectTierRankOverride = Math.max(0, Number(tierRankOv) || 0)
        _effectPaletteOverride = paletteOv || null
        _effectTriggerSeq = _effectTriggerSeq + 1
    }
    function _maybePlayEquipFlourish(itemId): void {
        if (!root._wardrobeReady || !root.visible || !root.effectsEnabled || !root.motionEnabled) return
        const it = WardrobeCatalog.byId(itemId)
        if (!it) return
        const r = WardrobeCatalog.tierRank(it.tier)
        if (r < 5) return
        const cols = it.visual && Array.isArray(it.visual.colors) ? it.visual.colors : null
        _playEffectBurst(r >= 6 ? "stars" : "sparkles", r, cols)
        if (root.effectsEnabled) shineBurst.restart()
    }
    onEquippedAccessoryChanged: _maybePlayEquipFlourish(equippedAccessory)
    onEquippedClothesChanged: _maybePlayEquipFlourish(equippedClothes)
    onEquippedAuraChanged: _maybePlayEquipFlourish(equippedAura)
    onEquippedEffectChanged: _maybePlayEquipFlourish(equippedEffect)
    onActionSeqChanged: if (actionSeq > _lastActionSeq) { _lastActionSeq = actionSeq; actionPlayer.play(actionId) }
    onTrickSeqChanged: if (trickSeq > _lastTrickSeq) { _lastTrickSeq = trickSeq; triggerTrick(trickKind) }
    readonly property bool rewardCelebrating: wardrobeEffect.playing
    property int _lastCelebrationSeq: 0
    onCelebrationSeqChanged: if (celebrationSeq > _lastCelebrationSeq) {
        _lastCelebrationSeq = celebrationSeq
        _playEffectBurst(celebrationKind || "confetti", Math.max(root.highestWardrobeTierRank, 1), null)
    }
    function triggerTrick(kind = ""): void {
        const key = String(kind || Cast.meta(root.character).signatureTrick)
        actionPlayer.play(key)
    }
    function reactToTap(px,py): void {
        pressed()
        if (!root.enabled || root.leaving)
            return
        const prevCel = root.celebrationSeq
        petted(root.character)
        if (root.celebrationSeq === prevCel) {
            if (root.highestWardrobeTierRank >= 4 && root._wardrobeTierMeta.colors) {
                const burstKind = root.highestWardrobeTierRank >= 6 ? "stars" : (root.highestWardrobeTierRank >= 5 ? "sparkles" : "heart")
                _playEffectBurst(burstKind, root.highestWardrobeTierRank, root._wardrobeTierMeta.colors)
            } else {
                _playEffectBurst("heart")
            }
        }
        if (!motionEnabled) return
        tapX=Math.max(8,Math.min(width-8,px)); tapY=Math.max(12,Math.min(height-12,py))
        squashBurst.restart(); tapBurst.restart()
        reactionBounce.restart()
    }
    function triggerPocketSwallow(count = 1, startX = 38, startY = 8): void {
        swallowCount = Math.max(1, Math.min(4, Number(count) || 1))
        swallowStartX = Math.max(-640, Math.min(width + 640, Number.isFinite(startX) ? startX : 38))
        swallowStartY = Math.max(-640, Math.min(height + 640, Number.isFinite(startY) ? startY : 8))
        if (!motionEnabled) {
            swallowPhase = 1
            chompPhase = 0
            return
        }
        swallowBurst.restart()
        squashBurst.restart()
        reactionBounce.restart()
        if (effectsEnabled) shineBurst.restart()
    }

    AquaMotion {
        id: gait
        character: root.character
        walking: root.walking
        flying: root.flying
        action: root.motionAction
        progress: root.motionProgress
        direction: Math.abs(root.walkingDirection)>.05 ? root.walkingDirection : 1
        motionEnabled: root.motionEnabled && root.visible
    }
    AquaMotion {
        id: gripMotion
        character: "octo"
        action: root.tentacleGrip ? "pull" : ""
        progress: root.gripProgress
        motionEnabled: root.tentacleGrip && root.motionEnabled && root.visible
    }
    readonly property real gripWrapAmount: root.tentacleGrip ? gripMotion.sample("gripWrap") : 0

    CompanionActionPlayer {
        id: actionPlayer
        body: root
        motionEnabled: root.motionEnabled
        motionScale: root.motionScale
        direction: Math.abs(root.walkingDirection) > 0.05 ? root.walkingDirection : 1
        onEffectRequested: burstKind => root._playEffectBurst(burstKind)
    }
    CompanionBehaviorDirector {
        id: behaviorDirector
        body: root
        equippedBehavior: root.equippedBehavior
        powerSaver: root.powerSaverActive
        motionEnabled: root.motionEnabled
        blocked: root.behaviorBlocked || root.dragging || root.traveling || root.walking || root.flying
            || root.pocketDragActive || root.swallowPhase < 0.99 || root.thinking || root.coworkPropVisible
            || root.hovered || root.turnEffect !== "" || root.tentacleGrip || root.ambientProp !== ""
            || actionPlayer.active || !root._windowVisible
        onActionRequested: aid => actionPlayer.play(aid)
        onEffectRequested: burstKind => root._playEffectBurst(burstKind)
    }

    // Preserve placement and native input bounds. The body itself is square.
    implicitWidth: 76
    implicitHeight: 92
    transformOrigin: Item.Bottom
    scale: 1 + squash * 0.035 + hoverAmount * 0.015
    rotation: orientationAngle + ((gait.active ? 0 : sway * 2.2) + stateLean * 5.0 + stateTip * 2.4 + expressionProfile.tilt * 4) * motionAmount
    transform: [
        Scale {
            origin.x: root.width * 0.5; origin.y: root.octopus ? 74.5 : 77.5
            xScale: (1 + (root.stateSquash + root.expressionSquash + root.napSquash) * 0.05 - root.stateStretch * 0.025 + root.squash * 0.06 - root.gripWrapAmount * 0.045) * actionPlayer.scaleX
            yScale: (1 - (root.stateSquash + root.expressionSquash + root.napSquash) * 0.035 + root.stateStretch * 0.06 - root.squash * 0.05 + root.gripWrapAmount * 0.05) * actionPlayer.scaleY
        },
        // Action flips pivot on the body centre so spins turn in place cleanly.
        Rotation {
            origin.x: root.width * 0.5; origin.y: root.height * 0.5
            angle: actionPlayer.rotZ
        },
        Translate {
            x: actionPlayer.tx
            y: actionPlayer.ty + (gait.active || root.grounded ? 0 : root.bob) * root.motionAmount + (1 - root.reveal) * 6 * root.motionAmount
        }
    ]
    Item {
        id: contact
        visible: root.floorReflectionEnabled && root.grounded
        width: root.qualityLevel > 1 ? 102 : 94
        height: root.qualityLevel > 1 ? 18 : root.qualityLevel > 0 ? 15 : 13
        x: (root.width - width) * 0.5
        y: 78.3 - height * 0.5
        z: -1
        Shape {
            anchors.fill: parent
            antialiasing: true
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillGradient: RadialGradient {
                    centerX: contact.width * 0.5; centerY: contact.height * 0.5; centerRadius: contact.width * 0.5
                    focalX: centerX; focalY: centerY
                    GradientStop { position: 0; color: Qt.alpha(root.liquidAccent, 0.18) }
                    GradientStop { position: 1; color: "transparent" }
                }
                startX: 0; startY: contact.height * 0.5
                PathArc { x: contact.width; y: contact.height * 0.5; radiusX: contact.width * 0.5; radiusY: contact.height * 0.5 }
                PathArc { x: 0; y: contact.height * 0.5; radiusX: contact.width * 0.5; radiusY: contact.height * 0.5 }
            }
        }
        Repeater {
            model: (contact.visible && (root.softwareFallback || material.status === ShaderEffect.Error || !root.detailedEffects)) ? 3 : 0
            Shape {
                id: rippleRing
                required property int index
                visible: root.softwareFallback || material.status === ShaderEffect.Error || !root.detailedEffects
                anchors.centerIn: parent
                width: contact.width * (0.55 + index * 0.18)
                height: contact.height * (0.50 + index * 0.24)
                antialiasing: true
                preferredRendererType: Shape.CurveRenderer
                scale: 1 + Math.max(root.ripple, root.reactionRipple) * (0.03 + index * 0.015) + root.shimmer * 0.02
                ShapePath {
                    fillColor: "transparent"; strokeWidth: 0.65
                    strokeColor: Qt.alpha(root.liquidAccent, 0.78 - rippleRing.index * 0.20)
                    startX: 0; startY: rippleRing.height / 2
                    PathArc { x: rippleRing.width; y: rippleRing.height / 2; radiusX: rippleRing.width / 2; radiusY: rippleRing.height / 2 }
                    PathArc { x: 0; y: rippleRing.height / 2; radiusX: rippleRing.width / 2; radiusY: rippleRing.height / 2 }
                }
            }
        }
        ShaderEffect {
            id: contactShader
            anchors.fill: parent
            visible: contact.visible && root.detailedEffects && !root.softwareFallback && material.status !== ShaderEffect.Error
            property var surfaceSource: reflectionSource
            property color accent: root.liquidAccent
            property color specular: root.reflectionColor
            property vector4d motion: visible ? Qt.vector4d(root.shimmer, Math.max(root.ripple, root.reactionRipple), contact.width / material.width, 0) : root.zeroPoseUniform
            property vector4d rendering: Qt.vector4d(root.qualityLevel, 0, 0, 0)
            property vector4d feet: visible ? Qt.vector4d(
                0.5, 0.5,
                Math.max(0, 1 - Math.abs(root.effectiveGaitLift) / 10),
                Math.max(0, 1 - Math.abs(root.effectiveGaitLift) / 10)) : root.zeroPoseUniform
            fragmentShader: Qt.resolvedUrl("WaterDropletContact.frag.qsb")
        }
    }
    ShaderEffectSource {
        id: reflectionSource
        objectName: "aquaFloorReflectionSource"
        sourceItem: root.floorReflectionEnabled && root.grounded && root.detailedEffects && !root.softwareFallback && material.status !== ShaderEffect.Error ? reflectionLayer : null
        sourceRect: Qt.rect(0, 7, 76, 82)
        // The reflection is finally compressed into a 13-18 px-tall puddle
        // and sampled with a three-tap softening kernel. A 2x capture at tier 2
        // quadruples offscreen pixels without preserving visible extra detail.
        textureSize: Qt.size(76, 82)
        smooth: true
        live: root.floorReflectionEnabled && root.visible && root._windowVisible && root.grounded && root.detailedEffects && (!root.idleLoopPaused || gait.active)
        visible: false
    }
    // Single on-demand 32x32 3D droplet render reused across all 6-8 orbiting
    // bubbles while idle/normal (live: false, updated only when material colors,
    // translucency or pulse change). Live per-bubble ShaderEffects mount only
    // during thinkingBlend > 0.001 when each bubble tints independently.
    readonly property bool _orbitalCacheEligible: root.bubbleCount > 0 && !root.softwareFallback
        && GraphicsInfo.api !== GraphicsInfo.Null && material.status !== ShaderEffect.Error
    function _requestOrbitalBubbleUpdate(): void {
        if (root._orbitalCacheEligible && orbitalBubbleAtlas.sourceItem !== null)
            orbitalBubbleAtlas.scheduleUpdate()
    }
    onLiquidAccentChanged: root._requestOrbitalBubbleUpdate()
    onReflectionColorChanged: root._requestOrbitalBubbleUpdate()
    onTranslucencyChanged: root._requestOrbitalBubbleUpdate()
    onPulseChanged: root._requestOrbitalBubbleUpdate()
    onFramePresentedChanged: if (root.framePresented) root._requestOrbitalBubbleUpdate()
    on_WindowVisibleChanged: if (root._windowVisible) root._requestOrbitalBubbleUpdate()
    onVisibleChanged: if (root.visible) root._requestOrbitalBubbleUpdate()
    Component.onCompleted: {
        root._requestOrbitalBubbleUpdate()
        Qt.callLater(() => { root._wardrobeReady = true })
    }
    ShaderEffect {
        id: orbitalBubbleMaster
        objectName: "aquaOrbitalBubbleMaster"
        width: 32; height: 32
        x: -64; y: -64
        visible: root._orbitalCacheEligible && status !== ShaderEffect.Error
        property color accent: root.liquidAccent
        property color specular: root.reflectionColor
        property vector4d motion: root.dropletMotionUniform
        property vector4d optics: root.dropletOpticsUniform
        property vector4d rendering: root.smallMaterialRenderingUniform
        property vector4d pose: root.zeroPoseUniform
        fragmentShader: Qt.resolvedUrl("WaterDropletMaterial.frag.qsb")
        onStatusChanged: if (status !== ShaderEffect.Error) root._requestOrbitalBubbleUpdate()
    }
    ShaderEffectSource {
        id: orbitalBubbleAtlas
        objectName: "aquaOrbitalBubbleAtlas"
        width: 32; height: 32
        textureSize: Qt.size(32, 32)
        sourceItem: (root._orbitalCacheEligible && orbitalBubbleMaster.status !== ShaderEffect.Error) ? orbitalBubbleMaster : null
        hideSource: true
        live: false
        mipmap: true
        smooth: true
        visible: false
        onSourceItemChanged: if (sourceItem !== null) scheduleUpdate()
    }
    // Reflect only our body, bubbles and face; never desktop content.
    Item {
        id: reflectionLayer
        width: root.width; height: root.height
        // Aqua is a pure limbless water droplet; Octo uses its tentacle rig below.
        Repeater {
            objectName: "aquaWaterLimbs"
            model: 0
            Item {}
        }
        Loader {
            id: mythicArcanaSigilLoader
            objectName: "aquaMythicArcanaSigilLoader"
            active: root.highestWardrobeTierRank >= 6 && root.effectsEnabled && !root.powerSaverActive && root.qualityLevel > 0 && !root._auraAlreadyMythic
            y: torso.y
            width: root.width; height: root.height
            z: -11
            sourceComponent: Item {
                anchors.fill: parent
                readonly property var cols: root._wardrobeTierMeta.colors || [root.liquidAccent, Qt.lighter(root.liquidAccent, 1.35), "#fef08a"]
                readonly property real p: (root.orbitPhase * 2.0 + root.shimmer * 0.5) % 1
                readonly property color cA: root.mixColor(Qt.color(cols[0]), Qt.color(cols[1]), 0.5 + 0.5 * Math.sin(p * Math.PI * 2))
                readonly property color cB: Qt.color(cols[2])
                Shape {
                    objectName: "aquaMythicArcanaSigilOuter"
                    x: 38 - width * 0.5
                    y: 44 - height * 0.5
                    width: 90; height: 90
                    transformOrigin: Item.Center
                    rotation: -p * 360
                    opacity: 0.44 + 0.22 * Math.sin(p * Math.PI * 4) + root.hoverAmount * 0.14
                    antialiasing: true; preferredRendererType: Shape.CurveRenderer
                    ShapePath {
                        fillColor: "transparent"
                        strokeColor: cA
                        strokeWidth: 1.15
                        strokeStyle: ShapePath.DashLine
                        dashPattern: [5, 5]
                        startX: 4; startY: 45
                        PathArc { x: 86; y: 45; radiusX: 41; radiusY: 41 }
                        PathArc { x: 4; y: 45; radiusX: 41; radiusY: 41 }
                    }
                    ShapePath {
                        strokeWidth: 0
                        fillColor: cB
                        startX: 45; startY: 0.5
                        PathLine { x: 48.5; y: 4.5 }
                        PathLine { x: 45; y: 8.5 }
                        PathLine { x: 41.5; y: 4.5 }
                        PathLine { x: 45; y: 0.5 }
                        PathMove { x: 89.5; y: 45 }
                        PathLine { x: 85.5; y: 48.5 }
                        PathLine { x: 81.5; y: 45 }
                        PathLine { x: 85.5; y: 41.5 }
                        PathLine { x: 89.5; y: 45 }
                        PathMove { x: 45; y: 89.5 }
                        PathLine { x: 48.5; y: 85.5 }
                        PathLine { x: 45; y: 81.5 }
                        PathLine { x: 41.5; y: 85.5 }
                        PathLine { x: 45; y: 89.5 }
                        PathMove { x: 0.5; y: 45 }
                        PathLine { x: 4.5; y: 48.5 }
                        PathLine { x: 8.5; y: 45 }
                        PathLine { x: 4.5; y: 41.5 }
                        PathLine { x: 0.5; y: 45 }
                    }
                }
                Shape {
                    objectName: "aquaMythicArcanaSigilInner"
                    x: 38 - width * 0.5
                    y: 44 - height * 0.5
                    width: 74; height: 74
                    transformOrigin: Item.Center
                    rotation: p * 240
                    opacity: 0.36 + 0.18 * Math.cos(p * Math.PI * 2) + root.tapPulse * 0.25
                    antialiasing: true; preferredRendererType: Shape.CurveRenderer
                    ShapePath {
                        fillColor: "transparent"
                        strokeColor: Qt.alpha(cB, 0.85)
                        strokeWidth: 1.0
                        joinStyle: ShapePath.RoundJoin
                        startX: 37; startY: 7
                        PathLine { x: 63; y: 52 }
                        PathLine { x: 11; y: 52 }
                        PathLine { x: 37; y: 7 }
                        PathMove { x: 37; y: 67 }
                        PathLine { x: 63; y: 22 }
                        PathLine { x: 11; y: 22 }
                        PathLine { x: 37; y: 67 }
                    }
                }
            }
        }
        Loader {
            id: rewardAuraLoader
            objectName: "aquaRewardAuraLoader"
            active: root.auraActive
            y: torso.y
            width: root.width; height: root.height
            z: -10
            sourceComponent: WardrobeAura {
                body: root
                itemId: root.equippedAura
                visualOverride: root.auraVisualOverride
                renderLayer: "back"
            }
        }
        Loader {
            id: wardrobeClothesBackLoader
            active: root.equippedClothes !== "none" || root.clothesVisualOverride !== null
            y: torso.y
            width: root.width; height: root.height
            z: -8
            sourceComponent: WardrobeClothes {
                body: root
                itemId: root.equippedClothes
                visualOverride: root.clothesVisualOverride
                renderLayer: "back"
            }
        }
        Loader {
            active: root.octopus
            sourceComponent: OctoTentacles {
                body: root
                motion: gait
            }
        }
        Loader {
            active: root.tentacleGrip && !root.octopus
            z: -.5
            sourceComponent: OctoTentacles {
                body: root;motion: gripMotion;gripping: true;tentacleIndices: [1,2]
                objectName: "octoGripBack"
                opacity: Math.min(1,gripMotion.sample("gripRise")*4)
            }
        }
        Loader {
            active: root.tentacleGrip && !root.octopus
            z: .5
            sourceComponent: OctoTentacles {
                body: root;motion: gripMotion;gripping: true;tentacleIndices: [0,3]
                objectName: "octoGripFront"
                opacity: Math.min(1,gripMotion.sample("gripRise")*4)
            }
        }
        Item {
            id: torso
            width: root.width; height: root.height
            y: root.effectiveGaitLift + (root.reactionLift + (gait.active || !root.grounded ? 0 : root.bob * 0.35) + root.thinkingFloatY) * root.motionAmount
            Loader {
                id: marineBodyLoader
                objectName: "marineCompanionBodyLoader"
                active: root.marineCustom
                anchors.fill: parent
                sourceComponent: MarineCompanionBody {
                    body: root
                    character: root.character
                }
            }
            Loader {
                id: turnEffectsLoader
                objectName: "companionTurnEffectsLoader"
                active: root.turnEffect !== "" && root.effectsEnabled
                anchors.fill: parent
                z: 6
                sourceComponent: CompanionTurnEffects {
                    body: root
                    turnClip: root.turnEffect
                    progress: root.turnProgress
                }
            }
            Loader {
                id: wardrobeClothesFrontLoader
                active: root.equippedClothes !== "none" || root.clothesVisualOverride !== null
                anchors.fill: parent
                z: 7
                sourceComponent: WardrobeClothes {
                    body: root
                    itemId: root.equippedClothes
                    visualOverride: root.clothesVisualOverride
                    renderLayer: "front"
                }
            }
            Loader {
                id: rewardEffectsLoader
                objectName: "aquaRewardEffectsLoader"
                active: root.equippedAccessory !== "none" || root.accessoryVisualOverride !== null
                anchors.fill: parent
                z: 8
                sourceComponent: WardrobeAccessory {
                    body: root
                    itemId: root.equippedAccessory
                    visualOverride: root.accessoryVisualOverride
                    renderLayer: "head"
                }
            }
            Loader {
                id: wardrobeAuraFrontLoader
                active: root.auraActive
                anchors.fill: parent
                z: 9
                sourceComponent: WardrobeAura {
                    body: root
                    itemId: root.equippedAura
                    visualOverride: root.auraVisualOverride
                    renderLayer: "front"
                }
            }
            WardrobeEffect {
                id: wardrobeEffect
                anchors.fill: parent
                z: 10
                body: root
                itemId: root.equippedEffect
                triggerSeq: root._effectTriggerSeq
                burstOverride: root._effectBurstOverride
                tierRankOverride: root._effectTierRankOverride
                paletteOverride: root._effectPaletteOverride
                visualOverride: root.effectVisualOverride
            }
            // Rounded vector fallback only for the software renderer or a shader
            // error; every companion's volume optics otherwise require a GPU.
            Loader {
                objectName: "aquaSoftwareFallbackBody"
                active: root.marineCustom ? !root.marine3DMode : (root.softwareFallback || material.status === ShaderEffect.Error)
                anchors.fill: parent
                sourceComponent: Item {
                    // Octo: plump flat chibi head with rim, glass gloss and freckle glow.
                    Shape {
                        id: octoFlatHead
                        visible: root.octopus
                        // Match the 3D round head: radius 0.89 of the 1.075 half-box, centred 1.5% low.
                        width: material.width * 0.828; height: width
                        x: material.x + (material.width - width) / 2
                        y: material.y + material.height * 0.515 - height / 2
                        antialiasing: true
                        preferredRendererType: Shape.CurveRenderer
                        ShapePath {
                            strokeWidth: 1.1; strokeColor: root.mixColor(root.reflectionColor, "#ffffff", 0.35)
                            fillGradient: RadialGradient {
                                centerX: octoFlatHead.width * 0.38; centerY: octoFlatHead.height * 0.30
                                centerRadius: octoFlatHead.width * 0.72
                                focalX: centerX; focalY: centerY
                                GradientStop { position: 0; color: Qt.lighter(root.liquidAccent, 1.35) }
                                GradientStop { position: 0.55; color: root.liquidAccent }
                                GradientStop { position: 1; color: Qt.darker(root.liquidAccent, 1.55) }
                            }
                            startX: 0; startY: octoFlatHead.height / 2
                            PathArc { x: octoFlatHead.width; y: octoFlatHead.height / 2; radiusX: octoFlatHead.width / 2; radiusY: octoFlatHead.height / 2 }
                            PathArc { x: 0; y: octoFlatHead.height / 2; radiusX: octoFlatHead.width / 2; radiusY: octoFlatHead.height / 2 }
                        }
                        ShapePath {
                            strokeWidth: 0; fillColor: Qt.alpha("#ffffff", 0.34)
                            startX: octoFlatHead.width * 0.20; startY: octoFlatHead.height * 0.34
                            PathCubic { x: octoFlatHead.width * 0.50; y: octoFlatHead.height * 0.14; control1X: octoFlatHead.width * 0.22; control1Y: octoFlatHead.height * 0.20; control2X: octoFlatHead.width * 0.36; control2Y: octoFlatHead.height * 0.12 }
                            PathCubic { x: octoFlatHead.width * 0.20; y: octoFlatHead.height * 0.34; control1X: octoFlatHead.width * 0.40; control1Y: octoFlatHead.height * 0.24; control2X: octoFlatHead.width * 0.27; control2Y: octoFlatHead.height * 0.30 }
                        }
                    }
                    // Aqua: flat chibi droplet with deep-to-bright water gradient, rim and gloss.
                    Shape {
                        x: 0; y: 7; width: 76; height: 76
                        visible: !root.octopus
                        opacity: 1 - Math.max(0, Math.min(0.35, root.translucency)) * 0.55
                        antialiasing: true
                        preferredRendererType: Shape.CurveRenderer
                        ShapePath {
                            strokeWidth: 1.1; strokeColor: root.mixColor(root.reflectionColor, "#ffffff", 0.35)
                            fillGradient: LinearGradient {
                                x1: 38; y1: 0; x2: 38; y2: 76
                                GradientStop { position: 0; color: Qt.darker(root.liquidAccent, 1.9) }
                                GradientStop { position: 0.55; color: root.liquidAccent }
                                GradientStop { position: 1; color: Qt.lighter(root.liquidAccent, 1.65) }
                            }
                            startX: 38; startY: 4.2
                            PathCubic { x: 15; y: 28.5; control1X: 32; control1Y: 14; control2X: 23; control2Y: 21 }
                            PathCubic { x: 5.1; y: 47.3; control1X: 8; control1Y: 34; control2X: 5.1; control2Y: 41 }
                            PathCubic { x: 38; y: 69.9; control1X: 5.1; control1Y: 62; control2X: 16; control2Y: 69.9 }
                            PathCubic { x: 70.9; y: 47.3; control1X: 60; control1Y: 69.9; control2X: 71; control2Y: 62 }
                            PathCubic { x: 61; y: 28.5; control1X: 70.9; control1Y: 41; control2X: 68; control2Y: 34 }
                            PathCubic { x: 38; y: 4.2; control1X: 53; control1Y: 21; control2X: 44; control2Y: 14 }
                        }
                        // Inner luminous core near the base, like the 3D caustic.
                        ShapePath {
                            strokeWidth: 0; fillColor: Qt.alpha(Qt.lighter(root.liquidAccent, 1.8), 0.42)
                            startX: 18; startY: 56
                            PathCubic { x: 58; y: 56; control1X: 24; control1Y: 48; control2X: 52; control2Y: 48 }
                            PathCubic { x: 38; y: 67; control1X: 58; control1Y: 63; control2X: 48; control2Y: 67 }
                            PathCubic { x: 18; y: 56; control1X: 28; control1Y: 67; control2X: 18; control2Y: 63 }
                        }
                        // Glass highlight on the upper-left shoulder.
                        ShapePath {
                            strokeWidth: 0; fillColor: Qt.alpha("#ffffff", 0.36)
                            startX: 16; startY: 40
                            PathCubic { x: 30; y: 20; control1X: 16; control1Y: 31; control2X: 22; control2Y: 24 }
                            PathCubic { x: 16; y: 40; control1X: 26; control1Y: 28; control2X: 20; control2Y: 34 }
                        }
                        ShapePath {
                            strokeWidth: 0; fillColor: Qt.alpha("#ffffff", 0.55)
                            startX: 52; startY: 30
                            PathArc { x: 57; y: 30; radiusX: 2.5; radiusY: 2.5 }
                            PathArc { x: 52; y: 30; radiusX: 2.5; radiusY: 2.5 }
                        }
                    }
                }
            }
            ShaderEffect {
                id: material
                objectName:"aquaVolumeMaterial"
                x: root.octopus ? 38+root.headCenter.x-root.headSize/2 : 0
                y: root.octopus ? 46.14-root.headCenter.y-root.headSize/2 : 7
                width: root.octopus ? root.headSize : 76; height: width
                visible: !root.marineCustom && GraphicsInfo.api !== GraphicsInfo.Software
                property color accent: root.liquidAccent
                property color specular: root.reflectionColor
                property vector4d motion: visible ? Qt.vector4d(root.shimmer, root.stateTip + root.sway * 0.25,
                    Math.max(root.pulse,root.tapPulse*.65) + root.hoverAmount*.16 + (root.thinkingBlend > 0.001 ? root.thinkingBlend * ((root.thinkingStage === "tool" ? 0.36 : 0.26) + root.thinkingWave * 0.56) : 0), root.effectsEnabled ? 1 : 0) : root.zeroPoseUniform
                property vector4d optics: visible ? Qt.vector4d(root.modelYawRadians, root.octopus ? 4 : 0, 0, 0) : root.zeroPoseUniform
                property vector4d rendering: visible ? root.materialRenderingUniform : root.zeroPoseUniform
                property vector4d pose: visible ? Qt.vector4d(root.materialPitchRadians,root.modelRollRadians,root.poseScaleX-1,root.poseScaleY-1) : root.zeroPoseUniform
                fragmentShader: Qt.resolvedUrl("WaterDropletMaterial.frag.qsb")
            }
            // Decorative droplets fit the enclosing host; the body hitbox stays 76x92.
            Repeater {
                objectName: "aquaExternalDroplets"
                model: root.bubbleCount
                Item {
                    id: floatingDroplet
                    required property int index
                    readonly property real _blend: Math.max(0, Math.min(1, root.thinkingBlend))
                    readonly property bool _useLiveThinkingShader: root.thinkingBlend > 0.001 && root.effectsEnabled
                    readonly property real _idlePhase: Expressions.bubblePhase[index] ?? 0
                    readonly property real _phaseDelta: root._bubblePhaseDeltas[index] ?? 0
                    readonly property real _blendedPhase: _idlePhase + _phaseDelta * _blend
                    readonly property real _angle: root.effectiveOrbitAngle + _blendedPhase
                    readonly property real _oc: Math.cos(_angle)
                    readonly property real _os: Math.sin(_angle)
                    readonly property real thinkPulse: _blend > 0.001
                        ? (0.5 + 0.5 * Math.sin(root.thinkingPhase * Math.PI * 2 - index * (Math.PI * 2 / Math.max(1, root.bubbleCount))))
                        : 0
                    readonly property real _rx: _blend > 0.001 ? (47 - _blend * 0.8 + (thinkPulse - 0.5) * 2.2 * _blend) : 47
                    readonly property real _idleY: 4.14 - 37 * _os
                    readonly property real _thinkY: (root.octopus ? 13.0 : 8.5) + (thinkPulse - 0.5) * 6.5 - 36.5 * _os
                    readonly property real _localX: _rx * _oc
                    readonly property real _localY: _blend > 0.001 ? (_idleY + (_thinkY - _idleY) * _blend) : _idleY
                    readonly property real _localZ: (25 + _blend * 2.5) * _os
                    readonly property var _r: root.poseRotation
                    readonly property real _sx: _localX * root.poseScaleX
                    readonly property real _sy: _localY * root.poseScaleY
                    readonly property real _sz: _localZ * root.poseDepthScale
                    readonly property real depth: _r[6] * _sx + _r[7] * _sy + _r[8] * _sz
                    x: 38 + (_r[0] * _sx + _r[1] * _sy + _r[2] * _sz) - width / 2
                    y: 46.14 - (_r[3] * _sx + _r[4] * _sy + _r[5] * _sz) - height / 2
                    z: depth < 0 ? -1 : 2
                    // Smooth depth fade instead of a hard front/back opacity flip.
                    opacity: 0.78 + root.thinkingBlend * 0.10 + (0.22 - root.thinkingBlend * 0.10) * Math.max(0, Math.min(1, depth / 40 + 0.5))
                    width: Expressions.dropletSize[index]; height: width
                    scale: 1 + root.thinkingBlend * (0.04 + thinkPulse * 0.24)
                    Item {
                        id: droplet3d
                        objectName: "aquaDroplet3D"
                        anchors.fill: parent
                        visible: !root.softwareFallback && orbitalBubbleMaster.status !== ShaderEffect.Error
                            && material.status !== ShaderEffect.Error
                            && (liveDropletLoader.item?.status !== ShaderEffect.Error)
                        ShaderEffect {
                            id: cachedDropletSprite
                            anchors.fill: parent
                            visible: !floatingDroplet._useLiveThinkingShader && orbitalBubbleAtlas.sourceItem !== null
                            property var source: orbitalBubbleAtlas
                        }
                        Loader {
                            id: liveDropletLoader
                            anchors.fill: parent
                            active: floatingDroplet._useLiveThinkingShader && !root.softwareFallback && material.status !== ShaderEffect.Error
                            sourceComponent: ShaderEffect {
                                anchors.fill: parent
                                property color accent: root.mixColor(root.liquidAccent, root.thinkingBubbleColor, root.thinkingBlend * (0.35 + 0.50 * floatingDroplet.thinkPulse))
                                property color specular: root.mixColor(root.reflectionColor, "#ffffff", root.thinkingBlend * (0.30 + 0.55 * floatingDroplet.thinkPulse))
                                property vector4d motion: root.dropletMotionUniform
                                property vector4d optics: root.dropletOpticsUniform
                                property vector4d rendering: root.smallMaterialRenderingUniform
                                property vector4d pose: root.zeroPoseUniform
                                fragmentShader: Qt.resolvedUrl("WaterDropletMaterial.frag.qsb")
                            }
                        }
                    }
                    Loader {
                        objectName: "aquaDropletFallback"
                        anchors.fill: parent
                        active: root.softwareFallback || orbitalBubbleMaster.status === ShaderEffect.Error
                            || material.status === ShaderEffect.Error
                            || (liveDropletLoader.item?.status === ShaderEffect.Error)
                        sourceComponent: Shape {
                            antialiasing: true
                            preferredRendererType: Shape.CurveRenderer
                            ShapePath {
                                strokeWidth: 0.4; strokeColor: root.reflectionColor
                                fillGradient: LinearGradient {
                                    x1: 0; y1: 0; x2: 0; y2: floatingDroplet.height
                                    GradientStop { position: 0; color: root.reflectionColor }
                                    GradientStop { position: 0.4; color: Qt.alpha(root.liquidAccent, 0.18) }
                                    GradientStop { position: 1; color: root.liquidAccent }
                                }
                                startX: 0; startY: floatingDroplet.height / 2
                                PathArc { x: floatingDroplet.width; y: floatingDroplet.height / 2; radiusX: floatingDroplet.width / 2; radiusY: floatingDroplet.height / 2 }
                                PathArc { x: 0; y: floatingDroplet.height / 2; radiusX: floatingDroplet.width / 2; radiusY: floatingDroplet.height / 2 }
                            }
                        }
                    }
                    Rectangle {
                        objectName: "aquaBubbleThinkingRim"
                        visible: root.effectsEnabled && root.thinkingBlend > 0.04
                        anchors.centerIn: parent
                        width: parent.width + 2.4
                        height: width
                        radius: width * 0.5
                        color: "transparent"
                        border.width: 1.05
                        border.color: Qt.alpha(root.thinkingBubbleColor, root.thinkingBlend * (0.28 + 0.58 * floatingDroplet.thinkPulse))
                    }
                    Loader {
                        id: bubbleSparkLoader
                        anchors.centerIn: parent
                        width: Math.max(5.5, floatingDroplet.width * 0.72)
                        height: width
                        active: root.effectsEnabled && root.thinkingBlend > 0.04
                        sourceComponent: Shape {
                            id: bubbleSpark
                            objectName: "aquaBubbleThinkingSpark"
                            visible: root.effectsEnabled && root.thinkingBlend > 0.06 && (floatingDroplet.index < 4 || floatingDroplet.thinkPulse > 0.58)
                            anchors.fill: parent
                            opacity: root.thinkingBlend * (0.45 + 0.55 * floatingDroplet.thinkPulse)
                            scale: 0.55 + 0.45 * floatingDroplet.thinkPulse
                            rotation: root.thinkingPhase * 90 * (floatingDroplet.index % 2 === 0 ? 1 : -1)
                            antialiasing: true
                            preferredRendererType: Shape.CurveRenderer
                            ShapePath {
                                strokeWidth: 0.65
                                strokeColor: Qt.alpha(root.thinkingBubbleColor, 0.85)
                                fillColor: root.thinkingSparkColor
                                startX: bubbleSpark.width * 0.5; startY: bubbleSpark.width * 0.08
                                PathLine { x: bubbleSpark.width * 0.61; y: bubbleSpark.width * 0.39 }
                                PathLine { x: bubbleSpark.width * 0.92; y: bubbleSpark.width * 0.5 }
                                PathLine { x: bubbleSpark.width * 0.61; y: bubbleSpark.width * 0.61 }
                                PathLine { x: bubbleSpark.width * 0.5; y: bubbleSpark.width * 0.92 }
                                PathLine { x: bubbleSpark.width * 0.39; y: bubbleSpark.width * 0.61 }
                                PathLine { x: bubbleSpark.width * 0.08; y: bubbleSpark.width * 0.5 }
                                PathLine { x: bubbleSpark.width * 0.39; y: bubbleSpark.width * 0.39 }
                                PathLine { x: bubbleSpark.width * 0.5; y: bubbleSpark.width * 0.08 }
                            }
                        }
                    }
                }
            }
            Item {
                id: faceOverlay
                anchors.fill: parent
                transformOrigin: Item.Center
                opacity:Math.max(0,Math.min(1,root.poseRotation[8]*5))
                transform:Matrix4x4 {
                    matrix: {
                        const m=Pose.faceMatrix(root.poseRotation,root.poseScaleX,root.poseScaleY,38,46.14,root.octopus ? 24 : 26)
                        return Qt.matrix4x4(m[0],m[1],m[2],m[3],m[4],m[5],m[6],m[7],m[8],m[9],m[10],m[11],m[12],m[13],m[14],m[15])
                    }
                }
                WaterDropletFace {
                    width: parent.width; height: parent.height
                    y: root.octopus ? -7 : Cast.meta(root.character).faceOffsetY
                    scale: root.octopus ? .9 : Cast.meta(root.character).faceScale
                    transformOrigin: Item.TopLeft
                    transform: Translate {
                        x: Cast.meta(root.character).faceOffsetX
                        y: root.octopus ? 5.4 : 0
                    }
                    expression: (root.tentacleGrip && !root.octopus && root.gripWrapAmount > 0.25 && !root.effectiveExpression) ? "surprised" : root.effectiveExpression
                    cheeksVisible: root.tentacleGrip ? true : !root.octopus
                    viewYaw: root.modelYaw
                    accent: root.liquidAccent
                    eyeOpen: root.coworkPose?.eyeOpen !== undefined ? root.eyeOpen * root.coworkPose.eyeOpen : root.eyeOpen
                    mouthCurve: root.mouthCurve
                    // Pointer feedback is interpolated locally, never streamed over IPC.
                    // The actor projects observed coordinates into this face's
                    // orientation, including sideways and upper water rims.
                    gazeX: root.effectiveGazeX
                    gazeY: root.effectiveGazeY
                    microX: (root.thinking && root.motionEnabled && !root.traveling && !root.hovered)
                        ? (root.effectiveAmbientProp === "book"
                            ? Math.sin(root.thinkingPhase * Math.PI * 2) * 0.42
                            : root.coworkPropVisible
                                ? Math.sin(root.thinkingPhase * Math.PI * 2) * 0.36
                                : Math.sin(root.thinkingPhase * Math.PI * 2) * 0.38)
                        : (root.motionEnabled && !root.traveling ? root.sway * .16 : 0)
                    microY: (root.thinking && root.motionEnabled && !root.traveling && !root.hovered)
                        ? (root.effectiveAmbientProp === "book"
                            ? 0.34 + 0.08 * Math.cos(root.thinkingPhase * Math.PI * 4)
                            : root.coworkPropVisible
                                ? 0.26
                                : -0.26 + 0.10 * Math.cos(root.thinkingPhase * Math.PI * 2))
                        : (root.motionEnabled && !root.traveling ? root.bob * .055 : 0)
                    thinkingActive: root.thinking
                    thinkingPhase: root.thinkingPhase
                    pulse: root.pulse
                    feedingOpen: root.pocketDragActive || root.swallowPhase < 0.88
                    chompPhase: root.chompPhase
                    motionEnabled: root.motionEnabled
                    qualityLevel: root.qualityLevel
                }
                // Chomp's mini fangs ride the face plane so they stay under the
                // grin in both the 3D volume and the flat 2D style.
                Loader {
                    objectName: "sharkGrinFangs"
                    active: root.sharkGrin
                    anchors.fill: parent
                    sourceComponent: Shape {
                        antialiasing: true
                        preferredRendererType: Shape.CurveRenderer
                        ShapePath {
                            strokeWidth: 0; fillColor: "#ffffff"
                            startX: 31; startY: 60.5
                            PathLine { x: 33.2; y: 64.2 }
                            PathLine { x: 35.4; y: 60.5 }
                        }
                        ShapePath {
                            strokeWidth: 0; fillColor: "#ffffff"
                            startX: 40.6; startY: 60.5
                            PathLine { x: 42.8; y: 64.2 }
                            PathLine { x: 45; y: 60.5 }
                        }
                    }
                }
                // Face-plane accessories (glasses, sunglasses, monocle, goggles,
                // star_glasses, mask) share WaterDropletFace's exact offset/scale
                // inside faceOverlay so they follow 3D yaw, pitch, and fade naturally.
                Loader {
                    id: wardrobeAccessoryFaceLoader
                    active: root.equippedAccessory !== "none" || root.accessoryVisualOverride !== null
                    anchors.fill: parent
                    sourceComponent: Item {
                        width: faceOverlay.width; height: faceOverlay.height
                        y: root.octopus ? -7 : Cast.meta(root.character).faceOffsetY
                        scale: root.octopus ? .9 : Cast.meta(root.character).faceScale
                        transformOrigin: Item.TopLeft
                        transform: Translate {
                            x: Cast.meta(root.character).faceOffsetX
                            y: root.octopus ? 5.4 : 0
                        }
                        WardrobeAccessory {
                            body: root
                            itemId: root.equippedAccessory
                            visualOverride: root.accessoryVisualOverride
                            renderLayer: "face"
                        }
                    }
                }
            }
        }
    }
    Repeater {
        objectName: "aquaPocketSwallowItems"
        model: root.swallowPhase < 0.88 ? root.swallowCount : 0
        Item {
            id: swallowItem
            required property int index
            readonly property real progress: Math.max(0, Math.min(1, (root.swallowPhase - index * 0.07) / 0.76))
            readonly property real flightT: Math.min(1, progress / 0.72)
            readonly property real bellyT: Math.max(0, (progress - 0.72) / 0.28)
            readonly property real mouthX: 38 + Cast.meta(root.character).faceOffsetX
            readonly property real mouthY: (root.octopus ? -1.6 : Cast.meta(root.character).faceOffsetY) + 62 * (root.octopus ? 0.9 : Cast.meta(root.character).faceScale) + root.effectiveGaitLift + root.reactionLift * root.motionAmount
            readonly property real bellyX: 38 + (root.octopus ? 2.0 : 0)
            readonly property real bellyY: 74 + (root.octopus ? -2.0 : 0) + root.effectiveGaitLift
            readonly property real originX: root.swallowStartX + (index - (root.swallowCount - 1) * 0.5) * 9
            readonly property real originY: root.swallowStartY - index * 5
            readonly property real distToMouth: Math.hypot(mouthX - originX, mouthY - originY)
            readonly property real arcLift: Math.sin(flightT * Math.PI) * Math.min(28, 10 + distToMouth * 0.1)
            width: 13
            height: 16
            z: 5
            x: (progress < 0.72
                ? originX + (mouthX - originX) * flightT
                : mouthX + (bellyX - mouthX) * bellyT) - width * 0.5
            y: (progress < 0.72
                ? originY + (mouthY - originY) * (flightT * (0.4 + 0.6 * flightT)) - arcLift
                : mouthY + (bellyY - mouthY) * bellyT) - height * 0.5
            scale: progress < 0.72
                ? (1 - flightT * 0.45) * (root.swallowPhase >= index * 0.07 ? 1 : 0)
                : Math.max(0.08, 0.55 * (1 - bellyT * 0.82))
            rotation: (index % 2 === 0 ? -18 : 18) * (1 - flightT) + progress * 28
            opacity: progress < 0.78 ? (root.swallowPhase >= index * 0.07 ? 1 : 0) : Math.max(0, (1 - progress) / 0.22)
            Shape {
                anchors.fill: parent
                antialiasing: true
                preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    strokeWidth: 0.9
                    strokeColor: root.accentColor
                    fillColor: "#f4fcff"
                    startX: 1; startY: 1
                    PathLine { x: 8.5; y: 1 }
                    PathLine { x: 12; y: 4.5 }
                    PathLine { x: 12; y: 15 }
                    PathLine { x: 1; y: 15 }
                    PathLine { x: 1; y: 1 }
                }
                ShapePath {
                    strokeWidth: 0.7
                    strokeColor: root.accentColor
                    fillColor: "#bfefff"
                    startX: 8.5; startY: 1
                    PathLine { x: 8.5; y: 4.5 }
                    PathLine { x: 12; y: 4.5 }
                }
            }
            Rectangle {
                x: 3; y: 6.5; width: 6.5; height: 1.2; radius: 0.6
                color: "#3d7a99"
            }
            Rectangle {
                x: 3; y: 9.2; width: 5.0; height: 1.2; radius: 0.6
                color: "#3d7a99"
            }
        }
    }
    Item {
        id: workingOrbit
        x: 0; y: 34; width: 76; height: 14
        visible: root.expressionProfile.orbit && root.effectsEnabled
        rotation: visible ? -12 + root.shimmer * 24 : -12
        Shape {
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeWidth: 0.6
                strokeColor: Qt.alpha(root.liquidAccent, 0.65)
                startX: 0; startY: workingOrbit.height / 2
                PathArc { x: workingOrbit.width; y: workingOrbit.height / 2; radiusX: workingOrbit.width / 2; radiusY: workingOrbit.height / 2 }
                PathArc { x: 0; y: workingOrbit.height / 2; radiusX: workingOrbit.width / 2; radiusY: workingOrbit.height / 2 }
            }
        }
        Rectangle {
            x: workingOrbit.visible ? workingOrbit.width / 2 + (workingOrbit.width / 2 - 3) * Math.cos(root.shimmer * Math.PI * 2) - 1.5 : 0
            y: workingOrbit.visible ? workingOrbit.height / 2 + workingOrbit.height / 2 * Math.sin(root.shimmer * Math.PI * 2) - 1.5 : 0
            width: 3; height: 3; radius: 1.5; color: "#d7fbff"
        }
    }
    Loader {
        id: ambientPropLoader
        objectName: "aquaAmbientPropLoader"
        active: root.effectiveAmbientProp !== "" && !root.coworkPropVisible && !root.walking && !root.flying && !root.dragging && !root.traveling
        z: 3
        sourceComponent: AquaAmbientProp {
            body: root
            propKind: root.effectiveAmbientProp
            accentColor: root.liquidAccent
            specularColor: root.reflectionColor
            shimmer: root.shimmer
            lift: root.effectiveGaitLift + (root.reactionLift + root.thinkingFloatY) * root.motionAmount
            thinking: root.thinking
            thinkingPhase: root.thinkingPhase
        }
    }
    Loader {
        id: laptopPropLoader
        objectName: "aquaLaptopPropLoader"
        active: root.coworkPropVisible && root.coworkPose !== null && !root.walking && !root.flying && !root.dragging && !root.traveling
        z: 3
        sourceComponent: AquaLaptopProp {
            body: root
            pose: root.coworkPose
            accentColor: root.liquidAccent
            specularColor: root.reflectionColor
            lift: root.effectiveGaitLift + (root.reactionLift + root.thinkingFloatY) * root.motionAmount
            thinking: root.thinking
            thinkingPhase: root.thinkingPhase
        }
    }
    Loader {
        id: thinkingAuraLoader
        objectName: "aquaThinkingAuraLoader"
        active: root.thinking && root.effectsEnabled && !root.walking && !root.flying && !root.dragging && !root.traveling
        z: 4
        sourceComponent: AquaThinkingAura {
            body: root
            accentColor: root.liquidAccent
            specularColor: root.reflectionColor
            thinkingPhase: root.thinkingPhase
            thinkingWave: root.thinkingWave
            thinkingBlend: root.thinkingBlend
            thinkingStage: root.thinkingStage
            qualityLevel: root.qualityLevel
            octopus: root.octopus
            floatOffset: root.effectiveGaitLift + (root.reactionLift + (gait.active || !root.grounded ? 0 : root.bob * 0.35) + root.thinkingFloatY) * root.motionAmount
        }
    }
    HoverHandler { id: hoverHandler; enabled: root.enabled }
    Repeater {
        model: root.effectsEnabled && root.tapPhase<1 ? 2 : 0
        Shape {
            id: tapRing
            required property int index
            objectName: "aquaTapRipple"+index
            width: 36+index*12; height: width
            x: root.tapX-width/2; y: root.tapY-height/2
            scale: .35+root.tapPhase*(1.1+index*.2)
            opacity: (1-root.tapPhase)*(.6-index*.15)
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: root.reflectionColor; strokeWidth: .8
                startX: 0; startY: tapRing.height/2
                PathArc { x: tapRing.width; y: tapRing.height/2; radiusX: tapRing.width/2; radiusY: tapRing.height/2 }
                PathArc { x: 0; y: tapRing.height/2; radiusX: tapRing.width/2; radiusY: tapRing.height/2 }
            }
        }
    }
    Repeater {
        model: root.effectsEnabled && root.shine > 0 ? 5 : 0
        Shape {
            required property int index
            x: Expressions.shineX[index]
            y: Expressions.shineY[index]
            width: 5; height: 5; opacity: root.shine
            ShapePath {
                fillColor: "#fff2b6"; strokeWidth: 0
                startX: 2.5; startY: 0
                PathLine { x: 3.2; y: 1.8 }
                PathLine { x: 5; y: 2.5 }
                PathLine { x: 3.2; y: 3.2 }
                PathLine { x: 2.5; y: 5 }
                PathLine { x: 1.8; y: 3.2 }
                PathLine { x: 0; y: 2.5 }
                PathLine { x: 1.8; y: 1.8 }
                PathLine { x: 2.5; y: 0 }
            }
        }
    }
    TapHandler {
        id: primaryTap
        enabled: root.enabled && !root.dragging
        acceptedButtons: Qt.LeftButton
        gesturePolicy: TapHandler.DragThreshold
        onTapped: root.reactToTap(point.position.x,point.position.y)
        onDoubleTapped: root.chatRequested()
    }
    TapHandler {
        enabled: root.enabled
        acceptedButtons: Qt.MiddleButton
        onTapped: root.pocketRequested()
    }
    TapHandler {
        enabled: root.enabled
        acceptedButtons: Qt.RightButton
        onTapped: root.settingsRequested()
    }
    onMotionEnabledChanged: {
        if (!motionEnabled) {
            squashBurst.stop(); reactionBounce.stop(); shineBurst.stop(); tapBurst.stop(); swallowBurst.stop(); actionPlayer.stop(); wardrobeEffect.stop()
            squash = 0; bob = 0; sway = 0; orbitPhase = 0; thinkingPhase = 0; thinkingDriftPhase = 0; reactionPhase = 1; reactionRipple = 0; shine = 0; tapPhase = 1; tapPulse = 0; swallowPhase = 1; chompPhase = 0
        }
    }
    onLeavingChanged: {
        if (leaving) {
            squashBurst.stop(); reactionBounce.stop(); tapBurst.stop(); shineBurst.stop(); actionPlayer.stop()
            squash = 0; reactionPhase = 1; reactionRipple = 0; tapPhase = 1; tapPulse = 0; shine = 0
        }
    }
    onThinkingChanged: if (!thinking) thinkingPhase = 0
    onExpressionChanged: {
        if (motionEnabled && !root.leaving && !actionPlayer.active && ["happy", "excited", "surprised", "alert"].includes(expression)) {
            reactionBounce.restart()
            if (["happy", "excited"].includes(expression) && effectsEnabled) shineBurst.restart()
        }
    }
    Behavior on accentColor { enabled: root.motionEnabled; ColorAnimation { duration: 480 } }
    Behavior on hoverAmount { enabled: root.motionEnabled; NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
    Behavior on viewYaw { enabled: root.motionEnabled; NumberAnimation { duration: root.pocketDragActive ? 140 : 600; easing.type: Easing.InOutCubic } }
    Behavior on viewPitch { enabled: root.motionEnabled; NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
    Behavior on expressionSquash { enabled: root.motionEnabled; SpringAnimation { spring: 3; damping: 0.42 } }
    Behavior on stateSquash { enabled: root.motionEnabled; SpringAnimation { spring: 3.2; damping: 0.34 } }
    Behavior on stateStretch { enabled: root.motionEnabled; SpringAnimation { spring: 2.8; damping: 0.36 } }
    Behavior on stateLean { enabled: root.motionEnabled; SpringAnimation { spring: 2.5; damping: 0.42 } }
    Behavior on stateTip { enabled: root.motionEnabled; SpringAnimation { spring: 2.4; damping: 0.44 } }
    Behavior on eyeOpen { enabled: root.motionEnabled; NumberAnimation { duration: 110; easing.type: Easing.OutQuad } }
    Behavior on mouthCurve { enabled: root.motionEnabled; NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
    Behavior on pulse { enabled: root.motionEnabled; NumberAnimation { duration: 240; easing.type: Easing.OutCubic } }
    SequentialAnimation {
        id: squashBurst
        NumberAnimation { target: root; property: "squash"; to: 1; duration: 85; easing.type: Easing.OutQuad }
        NumberAnimation { target: root; property: "squash"; to: -0.35; duration: 150; easing.type: Easing.OutBack }
        NumberAnimation { target: root; property: "squash"; to: 0; duration: 210; easing.type: Easing.OutCubic }
    }
    ParallelAnimation {
        id: tapBurst
        NumberAnimation { target: root; property: "tapPhase"; from: 0; to: 1; duration: 650; easing.type: Easing.OutCubic }
        NumberAnimation { target: root; property: "tapPulse"; from: 1; to: 0; duration: 500; easing.type: Easing.OutCubic }
    }
    ParallelAnimation {
        id: reactionBounce
        NumberAnimation { target: root; property: "reactionPhase"; from: 0; to: 1; duration: curves.clips.hop.duration }
        NumberAnimation { target: root; property: "reactionRipple"; from: 1; to: 0; duration: curves.clips.hop.duration; easing.type: Easing.OutCubic }
    }
    SequentialAnimation {
        id: shineBurst
        NumberAnimation { target: root; property: "shine"; to: 1; duration: 160 }
        NumberAnimation { target: root; property: "shine"; to: 0; duration: 850 }
    }
    ParallelAnimation {
        id: swallowBurst
        NumberAnimation { target: root; property: "swallowPhase"; from: 0; to: 1; duration: 680; easing.type: Easing.InOutQuad }
        SequentialAnimation {
            PauseAnimation { duration: 240 }
            NumberAnimation { target: root; property: "chompPhase"; from: 0; to: 1.0; duration: 360; easing.type: Easing.InOutSine }
            NumberAnimation { target: root; property: "chompPhase"; to: 0; duration: 80; easing.type: Easing.OutQuad }
        }
    }
    readonly property bool powerSaverActive: root.powerProfile === "power-saver" || Boolean(Config.options?.performance?.lowPower ?? false)
    readonly property bool _windowVisible: root.Window.window ? root.Window.window.visible : true
    readonly property bool burstActive: squashBurst.running || tapBurst.running || reactionBounce.running || shineBurst.running || swallowBurst.running || actionPlayer.active || wardrobeEffect.playing
    readonly property bool idleLoopPaused: !root._windowVisible || root.motionAmount <= 0.001 || (root.quietSettled && !root.thinking && !root.burstActive && !root.hovered && !root.dragging && !root.walking && !root.flying && !root.traveling && !root.pocketDragActive)
    readonly property bool effectiveNearbyInteraction: root._windowVisible && (root.nearbyInteraction || root.thinking || root.hovered || root.dragging || root.walking || root.flying || root.traveling || root.pocketDragActive || root.burstActive)
    NumberAnimation on thinkingPhase {
        running: root.thinking && root.motionEnabled && root.visible && root._windowVisible
        from: 0; to: 1; duration: 3600
        loops: Animation.Infinite
    }
    NumberAnimation on thinkingDriftPhase {
        running: root.motionEnabled && root.visible && root.bubblesEnabled
        paused: running && (!root.thinking || !root._windowVisible || root.motionAmount <= 0.001)
        from: 0; to: 1; duration: 96000
        loops: Animation.Infinite
    }
    SequentialAnimation on bob {
        running: root.motionEnabled && root.visible && !gait.active && !(root.powerSaverActive && root.idleLoopPaused); paused: root.idleLoopPaused && running; loops: Animation.Infinite
        NumberAnimation { to: -1.2 - root.effectiveEnergy * 2.4; duration: 1570; easing.type: Easing.InOutSine }
        NumberAnimation { to: 0.6 + root.effectiveEnergy * 1.2; duration: 2110; easing.type: Easing.InOutSine }
    }
    SequentialAnimation on sway {
        running: root.motionEnabled && root.visible && !gait.active && !(root.powerSaverActive && root.idleLoopPaused); paused: root.idleLoopPaused && running; loops: Animation.Infinite
        NumberAnimation { to: 0.45 + root.effectiveEnergy; duration: 2390; easing.type: Easing.InOutSine }
        NumberAnimation { to: -0.3 - root.effectiveEnergy * 0.7; duration: 3170; easing.type: Easing.InOutSine }
    }
    SequentialAnimation on shimmer {
        running: root.motionEnabled && root.visible && root.effectsEnabled && !(root.powerSaverActive && root.idleLoopPaused); paused: root.idleLoopPaused && running; loops: Animation.Infinite
        NumberAnimation { to: 1; duration: 2800; easing.type: Easing.InOutSine }
        NumberAnimation { to: 0; duration: 4300; easing.type: Easing.InOutSine }
    }
    readonly property bool auraActive: (root.equippedAura !== "none" || root.auraVisualOverride !== null) && root.effectsEnabled
    property real auraBlend: root.auraActive ? 1 : 0
    Behavior on auraBlend { enabled: root.motionEnabled; NumberAnimation { duration: 380; easing.type: Easing.InOutCubic } }
    property real auraPhase: 0.12
    readonly property real _auraTargetSpeed: (!root.auraActive || !root.motionEnabled || !root.visible || !root._windowVisible || root.motionAmount <= 0.001 || root.idleLoopPaused || (root.powerSaverActive && !root.effectiveNearbyInteraction))
        ? 0 : (root.powerSaverActive ? 0.65 : 1.0)
    property real auraSpeed: _auraTargetSpeed
    Behavior on auraSpeed { enabled: root.motionEnabled; NumberAnimation { duration: 750; easing.type: Easing.InOutSine } }
    FrameAnimation {
        id: auraAnim
        running: root.auraActive && root.motionEnabled && root.visible && root._windowVisible && (root.auraSpeed > 0.0005 || root._auraTargetSpeed > 0)
        onTriggered: {
            const dtMs = Math.max(0, Math.min(100, frameTime * 1000))
            root.auraPhase = (root.auraPhase + dtMs * root.auraSpeed / 9000) % 1
        }
    }
    readonly property bool _orbitEligible: root.motionEnabled && root.visible && root.bubblesEnabled
        && root._windowVisible && root.motionAmount > 0.001
    // Orbit velocity eases between moving and resting (never a hard stop or a
    // low-rate step timer). It rests only when the companion is settled, or
    // idle in Power Saver; otherwise bubbles glide at full frame rate.
    readonly property real _orbitTargetSpeed: !root._orbitEligible || root.idleLoopPaused
        || (root.powerSaverActive && !root.effectiveNearbyInteraction) ? 0 : (root.thinking ? root.orbitSpeedFactor : 1)
    property real orbitSpeed: _orbitTargetSpeed
    Behavior on orbitSpeed { enabled: root.motionEnabled; NumberAnimation { duration: 900; easing.type: Easing.InOutSine } }
    FrameAnimation {
        id: orbitAnim
        running: root._orbitEligible && (root.orbitSpeed > 0.0005 || root._orbitTargetSpeed > 0)
        onTriggered: {
            const dur = Math.max(1000, curves.clips.orbit.duration || 24000)
            const dtMs = Math.max(0, Math.min(100, frameTime * 1000))
            root.orbitPhase = (root.orbitPhase + dtMs * root.orbitSpeed / dur) % 1
        }
    }
}
