pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes

// Distinct take-turns exit/entry effects for each companion species
// ("leap" sonar rings for Finn, "breach" rainbow spout for Moby,
//  "glide" constellation trail for Raya, "stalk" dorsal wave for Chomp,
//  "sink" ink puffs for Octo, "pulled" splash droplets for Aqua).
Item {
    id: root
    required property var body
    property string turnClip: ""
    property real progress: 0
    anchors.fill: parent
    visible: root.turnClip !== "" && root.progress > 0.005 && root.progress < 0.995 && (root.body?.effectsEnabled ?? true)
    z: 6

    readonly property real t: Math.max(0, Math.min(1, root.progress))
    readonly property real env: Math.sin(t * Math.PI)

    // LEAP (Finn Dolphin): expanding sonar echo rings below/around belly (never across eyes)
    Repeater {
        model: root.turnClip === "leap" ? 3 : 0
        Shape {
            id: sonarRing
            required property int index
            readonly property real ringT: (root.t * 1.35 - index * 0.18)
            visible: ringT > 0 && ringT < 1
            width: 32 + ringT * 52; height: 12 + ringT * 18
            x: 38 - width / 2; y: 69 - height / 2 + index * 3.5
            opacity: Math.max(0, (1 - ringT) * 0.82)
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: "#67e8f9"; strokeWidth: 1.65
                startX: 0; startY: sonarRing.height / 2
                PathArc { x: sonarRing.width; y: sonarRing.height / 2; radiusX: sonarRing.width / 2; radiusY: sonarRing.height / 2 }
                PathArc { x: 0; y: sonarRing.height / 2; radiusX: sonarRing.width / 2; radiusY: sonarRing.height / 2 }
            }
        }
    }

    // BREACH (Moby Whale): rainbow droplet fountain arcing above & splashing out
    Repeater {
        model: root.turnClip === "breach" ? ["#93c5fd", "#67e8f9", "#a7f3d0", "#fde68a", "#fbcfe8", "#c4b5fd"] : []
        Rectangle {
            required property int index
            required property string modelData
            readonly property real spread: (index - 2.5) * 9.0
            readonly property real arcY: Math.sin(root.t * Math.PI) * (24 + (index % 2) * 8)
            x: 35 + spread * Math.min(1, root.t * 1.35)
            y: 16 - arcY + root.t * 22
            width: 5.5; height: 5.5; radius: 2.75
            color: modelData
            opacity: root.env * 0.92
        }
    }

    // GLIDE (Raya Manta): crisp 4-point constellation stardust wake behind wings
    Repeater {
        model: root.turnClip === "glide" ? 6 : 0
        Shape {
            id: glideStar
            required property int index
            readonly property real dx: (index % 2 === 0 ? -1 : 1) * (12 + index * 4.8)
            readonly property real dy: Math.sin(root.t * Math.PI * 3 + index) * 7
            x: 38 + dx * (0.45 + root.t * 0.72) - width * 0.5
            y: 44 + dy - root.t * 10 + index * 3.0 - height * 0.5
            width: 8.5 - index * 0.5; height: width
            rotation: root.t * 120 * (index % 2 === 0 ? 1 : -1)
            opacity: root.env * 0.92
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillColor: glideStar.index % 2 === 0 ? "#fef08a" : "#ddd6fe"
                startX: glideStar.width * 0.5; startY: 0.5
                PathLine { x: glideStar.width * 0.62; y: glideStar.height * 0.38 }
                PathLine { x: glideStar.width - 0.5; y: glideStar.height * 0.5 }
                PathLine { x: glideStar.width * 0.62; y: glideStar.height * 0.62 }
                PathLine { x: glideStar.width * 0.5; y: glideStar.height - 0.5 }
                PathLine { x: glideStar.width * 0.38; y: glideStar.height * 0.62 }
                PathLine { x: 0.5; y: glideStar.height * 0.5 }
                PathLine { x: glideStar.width * 0.38; y: glideStar.height * 0.38 }
                PathLine { x: glideStar.width * 0.5; y: 0.5 }
            }
        }
    }

    // STALK (Chomp Shark): water surface ripple + peeking dorsal fin riding upper surface
    Item {
        visible: root.turnClip === "stalk"
        anchors.fill: parent
        Shape {
            x: 10; y: 48 - root.t * 4; width: 56; height: 14
            opacity: root.env * 0.88
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: "#bae6fd"; strokeWidth: 1.8; capStyle: ShapePath.RoundCap
                startX: 2; startY: 8
                PathCubic { x: 28; y: 8; control1X: 10; control1Y: 2; control2X: 20; control2Y: 14 }
                PathCubic { x: 54; y: 8; control1X: 36; control1Y: 2; control2X: 46; control2Y: 14 }
            }
        }
        Shape {
            x: 28 + Math.sin(root.t * Math.PI * 2) * 14
            y: 35 + Math.max(0, root.t - 0.65) * 18
            width: 20; height: 16
            opacity: root.env * 0.92
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "#64748b"; strokeColor: "#e2e8f0"; strokeWidth: 1.0
                startX: 2; startY: 14
                PathCubic { x: 15; y: 2; control1X: 3; control1Y: 6; control2X: 10; control2Y: 2 }
                PathCubic { x: 16; y: 14; control1X: 17; control1Y: 6; control2X: 16; control2Y: 11 }
                PathLine { x: 2; y: 14 }
            }
        }
    }

    // SINK / PULLED: pastel water & ink bubbles rising above the pull-down
    Repeater {
        model: (root.turnClip === "sink" || root.turnClip === "pulled") ? 5 : 0
        Rectangle {
            required property int index
            x: 16 + index * 11 + Math.sin(root.t * Math.PI * 3 + index) * 4
            y: 44 - root.t * (24 + index * 5)
            width: 4.5 + (index % 2) * 2; height: width; radius: width * 0.5
            color: root.turnClip === "sink" ? "#e9d5ff" : "#bae6fd"
            border.width: 0.7; border.color: Qt.alpha("#ffffff", 0.75)
            opacity: root.env * 0.85
        }
    }
}
