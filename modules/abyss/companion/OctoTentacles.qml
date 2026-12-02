import QtQuick
import QtQuick.Shapes
import "OctoRig.js" as Rig

// Editable Blender curves, projected in the head's 3D pose. Each
// trimmed quad traces a tapered volume; there are no sprite frames or clocks.
Item {
    id: root
    required property var body
    required property var motion
    property bool gripping: false
    property var tentacleIndices: [0,1,2,3]
    readonly property vector4d tentacleOpticsUniform: Qt.vector4d(0, 3, 0, 0)
    width: body.width; height: body.height
    Repeater {
        model: root.tentacleIndices
        Item {
            id: arm
            required property int modelData
            readonly property int index: modelData
            objectName: "octoTentacle"+index
            readonly property string propName: root.body.effectiveAmbientProp ?? root.body.ambientProp
            readonly property real targetCoworkReach: index < 2
                ? (root.body.coworkPose
                    ? (root.body.coworkPose["laptopReach" + index] ?? 0) * (index === 0 ? 12 : -12)
                    : propName === "book" ? (index === 0 ? 9.5 : -9.5)
                    : ["headphones", "umbrella"].includes(propName) ? (index === 0 ? 7.5 : -7.5)
                    : ["folder", "terminal", "magnifying_glass", "palette"].includes(propName) ? (index === 0 ? 10.5 : -4.0)
                    : propName === "coffee" && index === 1 ? -9.5 : 0)
                : (["sparkle", "moon", "headphones"].includes(propName) ? Math.sin((root.body.shimmer + index * 0.25) * Math.PI * 2) * 3.2 : 0)
            property real coworkReach: targetCoworkReach
            Behavior on coworkReach { enabled: root.body.motionEnabled; NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
            readonly property real coworkTap: index < 2
                ? (root.body.coworkPose
                    ? (root.body.coworkPose["laptopTap" + index] ?? 0) * -2.2
                    : propName === "book"
                        ? (root.body.thinking ? Math.sin((root.body.thinkingPhase + index * 0.5) * Math.PI * 2) * -1.8 : (root.body.shimmer - 0.5) * -1.8)
                        : propName === "headphones"
                            ? Math.sin((root.body.shimmer + index * 0.4) * Math.PI * 4) * -2.4
                            : propName !== "coffee" && root.body.thinking
                                ? Math.sin((root.body.thinkingPhase + index * 0.35) * Math.PI * 2) * -1.8
                                : 0)
                : (propName === "headphones" ? Math.cos((root.body.shimmer + index * 0.3) * Math.PI * 4) * -1.8 : 0)
            readonly property var curve: root.gripping
                ? Rig.gripControls(index,root.motion.sample("gripRise"),root.motion.sample("gripWrap"))
                : Rig.controls(index,root.motion.curl(index),root.motion.sample("tentacle"+index+"Lift")+coworkTap,root.motion.sample("tentacle"+index+"Reach")*root.motion.direction+coworkReach)
            readonly property var points: curve.map(p=>root.body.project(p.x,p.y,p.z))
            readonly property var bounds: {
                const radius=(Rig.geometry.rootRadius+5.5)*Math.max(root.body.poseScaleX,root.body.poseScaleY,1/(root.body.poseScaleX*root.body.poseScaleY))
                const p0=points[0],p1=points[1],p2=points[2],p3=points[3]
                return {left:Math.min(p0.x,p1.x,p2.x,p3.x)-radius,right:Math.max(p0.x,p1.x,p2.x,p3.x)+radius,
                    bottom:Math.min(p0.y,p1.y,p2.y,p3.y)-radius,top:Math.max(p0.y,p1.y,p2.y,p3.y)+radius}
            }
            x:38+bounds.left; y:46.14-bounds.top+root.motion.lift+(root.body.reactionLift+root.body.thinkingFloatY)*root.body.motionAmount
            width:bounds.right-bounds.left; height:bounds.top-bounds.bottom
            z:(points[0].z+points[1].z+points[2].z+points[3].z)*0.25
            readonly property real radialScale: Math.sqrt(root.body.poseScaleX*root.body.poseScaleY)
            function control(i): vector4d {const p=points[i];return Qt.vector4d(p.x/35.34884,p.y/35.34884,p.z/35.34884,curve[i].r*radialScale/35.34884)}
            ShaderEffect {
                id: material
                objectName:"octoTentacleMaterial"+arm.index
                anchors.fill: parent
                visible: !root.body.softwareFallback
                property color accent: root.gripping
                    ? Qt.tint(root.body.liquidAccent, Qt.rgba(0.68, 0.34, 0.90, 0.52))
                    : root.body.liquidAccent
                property color specular: root.body.reflectionColor
                property vector4d motion: root.body.limbMotionUniform
                property vector4d optics: root.tentacleOpticsUniform
                property vector4d rendering: root.body.qualityLevel > 0 ? root.body.materialRenderingUniform : root.body.smallMaterialRenderingUniform
                property vector4d pose: root.body.zeroPoseUniform
                property vector4d curve0: arm.control(0)
                property vector4d curve1: arm.control(1)
                property vector4d curve2: arm.control(2)
                property vector4d curve3: arm.control(3)
                property vector4d bounds: Qt.vector4d(arm.bounds.left/35.34884,arm.bounds.bottom/35.34884,arm.width/35.34884,arm.height/35.34884)
                fragmentShader: Qt.resolvedUrl("OctoTentacle.frag.qsb")
            }
            // Flat 2D chibi tentacle: an outlined, tapered disc chain sampled
            // along the same projected Bezier, with a glossy shine and cups.
            Item {
                id: fallbackShape
                visible: root.body.softwareFallback || material.status===ShaderEffect.Error
                anchors.fill: parent
                readonly property int discs: 14
                readonly property color fill: material.accent
                readonly property color rim: root.body.mixColor(root.body.reflectionColor, "#ffffff", 0.35)
                function at(t: real): point {
                    const u = 1 - t, a = u*u*u, b = 3*u*u*t, c = 3*u*t*t, d = t*t*t
                    const p = arm.points
                    return Qt.point(a*p[0].x + b*p[1].x + c*p[2].x + d*p[3].x - arm.bounds.left,
                        arm.bounds.top - (a*p[0].y + b*p[1].y + c*p[2].y + d*p[3].y))
                }
                function radiusAt(t: real): real {
                    return (arm.curve[0].r * (1 - t) + arm.curve[3].r * t) * arm.radialScale
                }
                Repeater {
                    model: fallbackShape.visible ? fallbackShape.discs * 2 : 0
                    Rectangle {
                        required property int index
                        readonly property bool outline: index < fallbackShape.discs
                        readonly property real t: (index % fallbackShape.discs) / (fallbackShape.discs - 1)
                        readonly property point c: fallbackShape.at(t)
                        readonly property real r: fallbackShape.radiusAt(t) + (outline ? 1.1 : 0)
                        x: c.x - r; y: c.y - r; width: r * 2; height: r * 2; radius: r
                        z: outline ? 0 : 1
                        antialiasing: true
                        color: outline ? fallbackShape.rim : Qt.lighter(fallbackShape.fill, 1 + t * 0.22)
                    }
                }
                Repeater {
                    model: fallbackShape.visible ? 3 : 0
                    Rectangle {
                        required property int index
                        readonly property real t: 0.48 + index * 0.18
                        readonly property point c: fallbackShape.at(t)
                        readonly property real r: Math.max(1.1, fallbackShape.radiusAt(t) * 0.34)
                        x: c.x - r; y: c.y - r + fallbackShape.radiusAt(t) * 0.35; width: r * 2; height: r * 2; radius: r
                        z: 2
                        antialiasing: true
                        color: Qt.alpha("#fff1f7", 0.62)
                    }
                }
                Shape {
                    anchors.fill: parent
                    z: 3
                    antialiasing: true
                    preferredRendererType: Shape.CurveRenderer
                    ShapePath {
                        fillColor:"transparent";strokeColor:Qt.alpha("#ffffff",0.38);strokeWidth:2.0
                        capStyle:ShapePath.RoundCap;joinStyle:ShapePath.RoundJoin
                        startX:fallbackShape.visible ? arm.points[0].x-arm.bounds.left-2 : 0;startY:fallbackShape.visible ? arm.bounds.top-arm.points[0].y-3 : 0
                        PathCubic {
                            x:fallbackShape.visible ? arm.points[2].x-arm.bounds.left-1.5 : 0;y:fallbackShape.visible ? arm.bounds.top-arm.points[2].y-2 : 0
                            control1X:fallbackShape.visible ? arm.points[1].x-arm.bounds.left-2 : 0;control1Y:fallbackShape.visible ? arm.bounds.top-arm.points[1].y-3 : 0
                            control2X:fallbackShape.visible ? arm.points[1].x-arm.bounds.left-1.5 : 0;control2Y:fallbackShape.visible ? arm.bounds.top-arm.points[1].y-2.5 : 0
                        }
                    }
                }
            }
        }
    }
}
