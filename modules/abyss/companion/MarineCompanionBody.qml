import QtQuick
import QtQuick.Shapes
import "CompanionCast.js" as Cast

// The 4 marine companions (dolphin, whale, manta, shark) are sculpted from the
// same living water as Aqua and Octo: MarineCompanion3D.frag sphere-traces a
// chibi water volume with Aqua's optics (panel accent, reflections, inner
// bubbles) that follows the same yaw/pitch/roll/squash pose and shares
// WaterDropletFace with every expression channel. Fins, flukes and wings are
// driven by a continuous swim cycle that eases in and out with activity.
Item {
    id: root
    required property var body
    property string character: "dolphin"
    anchors.fill: parent

    readonly property string species: Cast.isMarineCustom(character) ? character : "dolphin"
    readonly property color accentTint: body.liquidAccent
    readonly property int speciesIndex: species === "whale" ? 1 : species === "manta" ? 2 : species === "shark" ? 3 : 0
    readonly property bool use3D: body.marine3DMode && marine3d.status !== ShaderEffect.Error
    // Same water as Aqua/Octo; only a whisper of species tint for identity.
    readonly property color waterTint: species === "whale" ? body.mixColor(accentTint, "#3b82f6", 0.10)
        : species === "manta" ? body.mixColor(accentTint, "#8b5cf6", 0.16)
        : species === "shark" ? body.mixColor(accentTint, "#64748b", 0.18)
        : accentTint
    readonly property color foamTint: body.mixColor(Qt.lighter(waterTint, 1.6), "#ffffff", 0.55)

    // Continuous swim cycle (one full fin/fluke/wing beat per loop). Speed
    // follows locomotion/energy; amplitude eases to rest when settled so the
    // limbs never freeze mid-beat or snap back.
    property real swimPhase: 0
    readonly property bool swimActive: body.motionEnabled && body.visible && body._windowVisible && !body.idleLoopPaused
        && (!body.powerSaverActive || body.effectiveNearbyInteraction || body.walking || body.flying || body.traveling || (body.actionActive ?? false) || body.thinking || body.hovered || body.dragging)
    property real swimAmp: swimActive ? 1 : 0
    Behavior on swimAmp { NumberAnimation { duration: 700; easing.type: Easing.InOutSine } }
    readonly property real swimRate: (body.walking || body.flying || body.traveling || (body.actionActive ?? false) ? 1.85 : 1.0)
        * (0.8 + (body.effectiveEnergy ?? body.energy) * 0.5) * (body.thinking ? 1.15 : 1.0)
    FrameAnimation {
        running: root.swimAmp > 0.001 && body.motionEnabled && body.visible && body._windowVisible
        onTriggered: root.swimPhase = (root.swimPhase + Math.min(0.1, frameTime) * root.swimRate / 1.6) % 1
    }
    readonly property real phaseRad: swimPhase * Math.PI * 2
    readonly property real flipAngle: Math.sin(phaseRad) * (6.5 + (body.effectiveEnergy ?? body.energy) * 5.0) * swimAmp + body.sway * 4.0
    readonly property real tailWag: Math.sin(phaseRad + 1.1) * (8.0 + (body.effectiveEnergy ?? body.energy) * 6.0) * swimAmp
    readonly property real wingWave: Math.sin(phaseRad) * (3.6 + (body.effectiveEnergy ?? body.energy) * 3.0) * swimAmp
    readonly property real spoutLift: 0.4 + 0.6 * swimAmp * (0.5 + 0.5 * Math.sin(phaseRad + 2.0))
    readonly property real dir: body.walkingDirection < -0.05 ? -1 : 1
    readonly property var _zeroSpoutPt: ({x: 0, y: 0, z: 0, scale: 1})
    readonly property var spoutPt: species === "whale" ? body.project(0, 26.4, 3.0) : _zeroSpoutPt
    readonly property bool spoutCovered: body.crownHatCoversBlowhole ?? false

    ShaderEffect {
        id: marine3d
        objectName: "marineCompanion3D"
        // Extends past the 76x92 hitbox so flukes, fins and Raya's tail fit.
        x: -12; y: -6; width: 100; height: 104
        visible: root.use3D
        property color accent: root.waterTint
        property color specular: body.reflectionColor
        property color foam: root.foamTint
        property color star: "#fef08a"
        property vector4d pose: Qt.vector4d(body.modelYawRadians, body.modelPitchRadians, body.modelRollRadians, root.dir)
        property vector4d anim: Qt.vector4d(root.flipAngle * Math.PI / 180, root.tailWag * Math.PI / 180, root.wingWave * 0.045, root.speciesIndex)
        property vector4d frame: Qt.vector4d(x, y, width, height)
        property vector4d rendering: Qt.vector4d(body.qualityLevel, body.poseScaleX - 1, body.poseScaleY - 1, body.translucency)
        property vector4d extra: Qt.vector4d(body.shimmer, Math.max(body.pulse, body.tapPulse * 0.65) + body.hoverAmount * 0.16, root.spoutLift, body.effectsEnabled ? 1 : 0)
        fragmentShader: Qt.resolvedUrl("MarineCompanion3D.frag.qsb")
    }

    // Moby's little water fountain spout, anchored to the 3D blowhole and tucked when wearing a solid hat.
    Item {
        objectName: "marineWhaleSpout"
        property real _coverOpacity: root.spoutCovered ? 0.0 : 1.0
        Behavior on _coverOpacity { enabled: body.motionEnabled; NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
        visible: root.species === "whale" && root.use3D && opacity > 0.02
        z: 3
        x: 38 + root.spoutPt.x - width * 0.5
        y: 46.14 - root.spoutPt.y - height + 2.0
        width: 28; height: 22
        scale: 0.85 + root.spoutLift * 0.24
        opacity: _coverOpacity * (0.78 + root.spoutLift * 0.22)
        transformOrigin: Item.Bottom
        Shape {
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: Qt.lighter(root.waterTint, 1.45); strokeWidth: 2.2; capStyle: ShapePath.RoundCap
                startX: 14; startY: 20
                PathCubic { x: 4; y: 7; control1X: 14; control1Y: 9; control2X: 8; control2Y: 4 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: Qt.lighter(root.waterTint, 1.7); strokeWidth: 2.2; capStyle: ShapePath.RoundCap
                startX: 14; startY: 20
                PathCubic { x: 24; y: 7; control1X: 14; control1Y: 9; control2X: 20; control2Y: 4 }
            }
        }
        Rectangle { x: 1.5; y: 4.5 - root.spoutLift * 1.5; width: 4.5; height: 4.5; radius: 2.25; color: Qt.lighter(root.waterTint, 1.9) }
        Rectangle { x: 22; y: 4.5 - root.spoutLift * 1.5; width: 4.5; height: 4.5; radius: 2.25; color: Qt.lighter(root.waterTint, 1.9) }
    }
}
