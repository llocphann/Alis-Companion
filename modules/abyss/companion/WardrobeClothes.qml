pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes
import "WardrobeAnchors.js" as Anchors
import "WardrobeCatalog.js" as Catalog

// Parametric chibi clothes renderer supporting all 25 templates, 3-color palettes,
// 6 patterns, sparkle glints, per-species neck/belly/back anchors, and back/front layering.
Item {
    id: root
    required property var body
    property string itemId: "none"
    property var visualOverride: null
    property string renderLayer: "front" // "back" | "front"

    readonly property var catalogItem: Catalog.byId(itemId)
    readonly property string itemTier: catalogItem ? String(catalogItem.tier || "common") : "common"
    readonly property int tierRank: Math.max(1, Catalog.tierRank(itemTier) || 1)
    readonly property var visual: visualOverride ? visualOverride : Anchors.resolveCatalogVisual(Catalog, "clothes", itemId)
    readonly property string tpl: visual ? String(visual.template || "") : ""
    readonly property bool isBackOnly: tpl === "cape" || tpl === "wings"
    readonly property bool hasBackPart: isBackOnly || tpl === "life_ring" || tpl === "hoodie" || tpl === "kimono_sash"
    readonly property bool layerActive: !!visual && tpl !== "" && (renderLayer === "back" ? hasBackPart : true)

    visible: layerActive
    anchors.fill: parent

    readonly property var colors: Anchors.normalizeColors(visual?.colors, ["#38bdf8", "#f8fafc", "#facc15"])
    readonly property color c0: colors[0]
    readonly property color c1: colors[1]
    readonly property color c2: colors[2]
    readonly property string pattern: String(visual?.pattern || "solid")
    readonly property bool hasSparkle: tierRank >= 2 && (Boolean(visual?.sparkle) || tierRank >= 2)

    readonly property string character: String(body?.character || "aqua")
    readonly property var anchor: Anchors.anchorFor(character)
    readonly property bool motionEnabled: body?.motionEnabled ?? true
    readonly property bool effectsEnabled: body?.effectsEnabled ?? true
    readonly property bool powerSaver: body?.powerSaverActive ?? false
    readonly property real shimmer: body?.shimmer ?? 0
    readonly property real orbitPhase: body?.orbitPhase ?? 0
    readonly property real hoverAmount: body?.hoverAmount ?? 0
    readonly property real tapPulse: body?.tapPulse ?? 0
    readonly property real thinkingBlend: body?.thinkingBlend ?? 0
    readonly property color thinkingTint: body?.thinkingBubbleColor ?? c2
    function _mixCol(a: color, b: color, t: real): color {
        const w = Math.max(0, Math.min(1, t))
        return Qt.rgba(a.r + (b.r - a.r) * w, a.g + (b.g - a.g) * w, a.b + (b.b - a.b) * w, a.a + (b.a - a.a) * w)
    }
    readonly property color tierAccentColor: {
        if (tierRank >= 6 && effectsEnabled) {
            const p = (orbitPhase * 3.0 + shimmer) * Math.PI * 2
            const u = 0.5 + 0.5 * Math.sin(p)
            return _mixCol(_mixCol(c2, c1, u), c0, 0.30 * (0.5 + 0.5 * Math.cos(p * 0.8)))
        }
        if (tierRank >= 4 && thinkingBlend > 0.01 && effectsEnabled) {
            return _mixCol(c2, thinkingTint, thinkingBlend * 0.58)
        }
        return c2
    }
    readonly property real tierScaleBoost: (tierRank >= 2 && motionEnabled) ? (1.0 + hoverAmount * 0.035 + tapPulse * 0.065) : 1.0
    readonly property real tierSwayDeg: (tierRank >= 3 && motionEnabled) ? Math.sin(shimmer * Math.PI * 2 + 0.4) * (tierRank >= 5 ? 2.6 : 1.5) : 0

    readonly property var neckPt: Anchors.projectPoint(body, anchor.neck)
    readonly property var bellyPt: Anchors.projectPoint(body, anchor.belly)
    readonly property var backPt: Anchors.projectPoint(body, anchor.back)
    readonly property real nw: anchor.neck.width
    readonly property real bw: anchor.belly.width
    readonly property real bh: anchor.belly.height

    component ClothFill: LinearGradient {
        property real spanX: 48
        property real spanY: 16
        x1: 0; y1: 0
        x2: root.pattern === "stripes" ? 7 : spanX * 0.25
        y2: root.pattern === "stripes" ? 7 : spanY
        spread: root.pattern === "stripes" ? Gradient.RepeatSpread : Gradient.PadSpread
        GradientStop { position: 0.0; color: root.c0 }
        GradientStop { position: root.pattern === "stripes" ? 0.48 : 1.0; color: root.pattern === "stripes" ? root.c0 : (root.pattern === "gradient" ? root.c1 : root.c0) }
        GradientStop { position: root.pattern === "stripes" ? 0.50 : 1.0; color: root.pattern === "stripes" ? root.c1 : (root.pattern === "gradient" ? root.c1 : root.c0) }
        GradientStop { position: 1.0; color: root.pattern === "solid" || root.pattern === "dots" || root.pattern === "stars" || root.pattern === "plaid" ? root.c0 : root.c1 }
    }

    component ClothPattern: Shape {
        id: cPat
        property real cx: 24
        property real cy: 8
        property real spreadW: 16
        property real spreadH: 6
        visible: root.pattern === "dots" || root.pattern === "stars" || root.pattern === "plaid"
        anchors.fill: parent
        antialiasing: true
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeWidth: 0
            fillColor: root.pattern === "dots" ? Qt.alpha(root.c1, 0.88) : "transparent"
            startX: cPat.cx - cPat.spreadW * 0.48 - 1.3; startY: cPat.cy
            PathArc { x: cPat.cx - cPat.spreadW * 0.48 + 1.3; y: cPat.cy; radiusX: 1.3; radiusY: 1.3 }
            PathArc { x: cPat.cx - cPat.spreadW * 0.48 - 1.3; y: cPat.cy; radiusX: 1.3; radiusY: 1.3 }
            PathMove { x: cPat.cx + cPat.spreadW * 0.48 - 1.3; y: cPat.cy }
            PathArc { x: cPat.cx + cPat.spreadW * 0.48 + 1.3; y: cPat.cy; radiusX: 1.3; radiusY: 1.3 }
            PathArc { x: cPat.cx + cPat.spreadW * 0.48 - 1.3; y: cPat.cy; radiusX: 1.3; radiusY: 1.3 }
            PathMove { x: cPat.cx - 1.4; y: cPat.cy - cPat.spreadH * 0.3 }
            PathArc { x: cPat.cx + 1.4; y: cPat.cy - cPat.spreadH * 0.3; radiusX: 1.4; radiusY: 1.4 }
            PathArc { x: cPat.cx - 1.4; y: cPat.cy - cPat.spreadH * 0.3; radiusX: 1.4; radiusY: 1.4 }
        }
        ShapePath {
            strokeWidth: 0
            fillColor: root.pattern === "stars" ? Qt.alpha(root.c2, 0.95) : "transparent"
            startX: cPat.cx; startY: cPat.cy - 2.4
            PathLine { x: cPat.cx + 0.7; y: cPat.cy - 0.7 }
PathLine { x: cPat.cx + 2.4; y: cPat.cy }
            PathLine { x: cPat.cx + 0.7; y: cPat.cy + 0.7 }
PathLine { x: cPat.cx; y: cPat.cy + 2.4 }
            PathLine { x: cPat.cx - 0.7; y: cPat.cy + 0.7 }
PathLine { x: cPat.cx - 2.4; y: cPat.cy }
            PathLine { x: cPat.cx - 0.7; y: cPat.cy - 0.7 }
PathLine { x: cPat.cx; y: cPat.cy - 2.4 }
        }
        ShapePath {
            fillColor: "transparent"
            strokeColor: root.pattern === "plaid" ? Qt.alpha(root.c1, 0.65) : "transparent"
            strokeWidth: 0.9; capStyle: ShapePath.RoundCap
            startX: cPat.cx - cPat.spreadW * 0.48; startY: cPat.cy - cPat.spreadH * 0.35
            PathLine { x: cPat.cx + cPat.spreadW * 0.48; y: cPat.cy + cPat.spreadH * 0.35 }
            PathMove { x: cPat.cx + cPat.spreadW * 0.48; y: cPat.cy - cPat.spreadH * 0.35 }
            PathLine { x: cPat.cx - cPat.spreadW * 0.48; y: cPat.cy + cPat.spreadH * 0.35 }
        }
    }

    // ==================== BACK LAYER (behind body) ====================
    Item {
        id: backLayer
        visible: root.layerActive && root.renderLayer === "back"
        x: root.backPt.x - width * 0.5
        y: root.backPt.y - height * 0.5
        width: 84; height: 64
        scale: root.anchor.back.scale * root.tierScaleBoost
        rotation: root.tierSwayDeg * 0.6

        // 1. Cape (billowing behind shoulders)
        Shape {
            id: capeShape
            visible: root.tpl === "cape"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            readonly property real billow: root.motionEnabled ? Math.sin(root.shimmer * Math.PI * 2) * 2.2 : 0
            ShapePath {
                strokeColor: root.c2; strokeWidth: 1.1; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: 84; spanY: 56 }
                startX: 20; startY: 22
                PathCubic { x: 4 - capeShape.billow * 0.5; y: 54; control1X: 12; control1Y: 34; control2X: 6; control2Y: 46 }
                PathQuad { x: 42; y: 58; controlX: 24; controlY: 60 }
                PathQuad { x: 80 + capeShape.billow * 0.5; y: 54; controlX: 60; controlY: 60 }
                PathCubic { x: 64; y: 22; control1X: 78; control1Y: 46; control2X: 72; control2Y: 34 }
                PathQuad { x: 20; y: 22; controlX: 42; controlY: 26 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: Qt.alpha(root.c1, 0.72); strokeWidth: 1.6; capStyle: ShapePath.RoundCap
                startX: 9; startY: 53
                PathQuad { x: 75; y: 53; controlX: 42; controlY: 58 }
            }
            ClothPattern { cx: 42; cy: 44; spreadW: 36; spreadH: 10 }
        }

        // 2. Wings (twin cute feathered/fairy/angel wings)
        Shape {
            id: wingsShape
            visible: root.tpl === "wings"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            readonly property real flap: root.motionEnabled ? Math.sin(root.shimmer * Math.PI * 4) * 3.0 : 0
            // Left upper + lower wing
            ShapePath {
                strokeColor: Qt.lighter(root.c1, 1.3); strokeWidth: 1.0; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: 38; spanY: 40 }
                startX: 30; startY: 30
                PathCubic { x: 3; y: 12 - wingsShape.flap; control1X: 18; control1Y: 10; control2X: 5; control2Y: 6 }
                PathCubic { x: 10; y: 34 - wingsShape.flap * 0.5; control1X: 1; control1Y: 22; control2X: 4; control2Y: 32 }
                PathCubic { x: 12; y: 47; control1X: 5; control1Y: 39; control2X: 6; control2Y: 45 }
                PathCubic { x: 30; y: 38; control1X: 20; control1Y: 49; control2X: 26; control2Y: 44 }
                PathLine { x: 30; y: 30 }
            }
            // Right upper + lower wing
            ShapePath {
                strokeColor: Qt.lighter(root.c1, 1.3); strokeWidth: 1.0; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: 38; spanY: 40 }
                startX: 54; startY: 30
                PathCubic { x: 81; y: 12 - wingsShape.flap; control1X: 66; control1Y: 10; control2X: 79; control2Y: 6 }
                PathCubic { x: 74; y: 34 - wingsShape.flap * 0.5; control1X: 83; control1Y: 22; control2X: 80; control2Y: 32 }
                PathCubic { x: 72; y: 47; control1X: 79; control1Y: 39; control2X: 78; control2Y: 45 }
                PathCubic { x: 54; y: 38; control1X: 64; control1Y: 49; control2X: 58; control2Y: 44 }
                PathLine { x: 54; y: 30 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: Qt.alpha(root.c2, 0.78); strokeWidth: 1.0; capStyle: ShapePath.RoundCap
                startX: 24; startY: 30; PathQuad { x: 9; y: 20 - wingsShape.flap * 0.6; controlX: 16; controlY: 22 }
                PathMove { x: 60; y: 30 }
                PathQuad { x: 75; y: 20 - wingsShape.flap * 0.6; controlX: 68; controlY: 22 }
            }
        }

        // Back hood rim for hoodie & back arc for life_ring & back bow for kimono_sash
        Shape {
            visible: root.tpl === "hoodie"
            x: 14; y: 26; width: 56; height: 22
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 1.0
                fillColor: Qt.darker(root.c0, 1.15)
                startX: 6; startY: 18
                PathCubic { x: 50; y: 18; control1X: 10; control1Y: 2; control2X: 46; control2Y: 2 }
                PathQuad { x: 6; y: 18; controlX: 28; controlY: 21 }
            }
        }
        Shape {
            visible: root.tpl === "life_ring"
            x: 6; y: 38; width: 72; height: 22
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: Qt.darker(root.c0, 1.25); strokeWidth: 6.5; capStyle: ShapePath.RoundCap
                startX: 6; startY: 14
                PathCubic { x: 66; y: 14; control1X: 14; control1Y: 4; control2X: 58; control2Y: 4 }
            }
        }
        Shape {
            visible: root.tpl === "kimono_sash"
            x: 8; y: 40; width: 68; height: 22
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: root.c1; strokeColor: root.c2; strokeWidth: 0.9
                startX: 12; startY: 8; PathLine { x: 3; y: 3 }
PathLine { x: 3; y: 15 }
PathLine { x: 12; y: 12 }
                PathMove { x: 56; y: 8 }
PathLine { x: 65; y: 3 }
PathLine { x: 65; y: 15 }
PathLine { x: 56; y: 12 }
            }
        }
    }

    // ==================== FRONT NECKWEAR & COLLARS (1..12 + cape clasp) ====================
    Item {
        id: neckHost
        visible: root.layerActive && root.renderLayer === "front" && ["scarf", "bowtie", "necktie", "bandana", "necklace", "pearl_necklace", "lei", "medal", "bell_collar", "ribbon", "ao_dai_collar", "sailor_collar", "cape"].includes(root.tpl)
        x: root.neckPt.x - width * 0.5
        y: root.neckPt.y - 6
        width: root.nw + 14
        height: 24
        transformOrigin: Item.Top
        scale: root.anchor.neck.scale * root.tierScaleBoost
        rotation: root.tierSwayDeg * 0.75

        // Cape front clasps & cord
        Shape {
            visible: root.tpl === "cape"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c2; strokeWidth: 1.5; capStyle: ShapePath.RoundCap
                startX: 11; startY: 5; PathQuad { x: neckHost.width - 11; y: 5; controlX: neckHost.width * 0.5; controlY: 11 }
            }
            Rectangle { x: 8.5; y: 3; width: 5; height: 5; radius: 2.5; color: root.c2; border.width: 0.7; border.color: root.c1 }
            Rectangle { x: neckHost.width - 13.5; y: 3; width: 5; height: 5; radius: 2.5; color: root.c2; border.width: 0.7; border.color: root.c1 }
        }

        // 3. Scarf
        Shape {
            visible: root.tpl === "scarf"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            // Draped tail
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: 14; spanY: 16 }
                startX: neckHost.width * 0.62; startY: 7
                PathLine { x: neckHost.width * 0.74; y: 20 }
                PathLine { x: neckHost.width * 0.58; y: 21.5 }
                PathLine { x: neckHost.width * 0.54; y: 8 }
            }
            // Neck wrap
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.9
                fillGradient: ClothFill { spanX: neckHost.width; spanY: 12 }
                startX: 6; startY: 3.5
                PathQuad { x: neckHost.width - 6; y: 3.5; controlX: neckHost.width * 0.5; controlY: 8.5 }
                PathQuad { x: neckHost.width - 6; y: 9.2; controlX: neckHost.width - 3.5; controlY: 6.3 }
                PathQuad { x: 6; y: 9.2; controlX: neckHost.width * 0.5; controlY: 13.8 }
                PathQuad { x: 6; y: 3.5; controlX: 3.5; controlY: 6.3 }
            }
            ClothPattern { cx: neckHost.width * 0.45; cy: 7.5; spreadW: neckHost.nw * 0.5; spreadH: 3 }
        }

        // 4. Bowtie
        Shape {
            visible: root.tpl === "bowtie"
            x: neckHost.width * 0.5 - 12; y: 1; width: 24; height: 13
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.85; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: 24; spanY: 13 }
                startX: 12; startY: 6.5
                PathLine { x: 2.5; y: 1.5 }
PathQuad { x: 2.5; y: 11.5; controlX: 0.5; controlY: 6.5 }
PathLine { x: 12; y: 6.5 }
                PathLine { x: 21.5; y: 1.5 }
PathQuad { x: 21.5; y: 11.5; controlX: 23.5; controlY: 6.5 }
PathLine { x: 12; y: 6.5 }
            }
            Rectangle { x: 9.5; y: 4; width: 5; height: 5; radius: 2.2; color: root.c2; border.width: 0.7; border.color: root.c1 }
            ClothPattern { cx: 6.5; cy: 6.5; spreadW: 4; spreadH: 4 }
        }

        // 5. Necktie
        Shape {
            visible: root.tpl === "necktie"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c1; strokeWidth: 1.4; capStyle: ShapePath.RoundCap
                startX: 8; startY: 4; PathQuad { x: neckHost.width - 8; y: 4; controlX: neckHost.width * 0.5; controlY: 8.5 }
            }
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.85; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: 12; spanY: 16 }
                startX: neckHost.width * 0.5 - 2.4; startY: 7
                PathLine { x: neckHost.width * 0.5 + 2.4; y: 7 }
                PathLine { x: neckHost.width * 0.5 + 4.2; y: 17.5 }
                PathLine { x: neckHost.width * 0.5; y: 21.8 }
                PathLine { x: neckHost.width * 0.5 - 4.2; y: 17.5 }
                PathLine { x: neckHost.width * 0.5 - 2.4; y: 7 }
            }
            Rectangle { x: neckHost.width * 0.5 - 3; y: 4.5; width: 6; height: 4.5; radius: 1.8; color: root.c2; border.width: 0.7; border.color: Qt.darker(root.c0, 1.3) }
            ClothPattern { cx: neckHost.width * 0.5; cy: 14.5; spreadW: 4; spreadH: 5 }
        }

        // 6. Bandana
        Shape {
            visible: root.tpl === "bandana"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: neckHost.width; spanY: 19 }
                startX: 8; startY: 5.5
                PathQuad { x: neckHost.width - 8; y: 5.5; controlX: neckHost.width * 0.5; controlY: 10.2 }
                PathCubic { x: neckHost.width * 0.5; y: 20.5; control1X: neckHost.width - 11; control1Y: 13.5; control2X: neckHost.width * 0.62; control2Y: 18.2 }
                PathCubic { x: 8; y: 5.5; control1X: neckHost.width * 0.38; control1Y: 18.2; control2X: 11; control2Y: 13.5 }
            }
            ClothPattern { cx: neckHost.width * 0.5; cy: 12.5; spreadW: 11; spreadH: 4 }
        }

        // 7. Necklace
        Shape {
            visible: root.tpl === "necklace"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c1; strokeWidth: 1.4; capStyle: ShapePath.RoundCap
                startX: 9; startY: 3.5
                PathQuad { x: neckHost.width - 9; y: 3.5; controlX: neckHost.width * 0.5; controlY: 11.5 }
            }
            ShapePath {
                strokeColor: "#ffffff"; strokeWidth: 0.8; fillColor: root.c0; joinStyle: ShapePath.RoundJoin
                startX: neckHost.width * 0.5; startY: 7.5
                PathLine { x: neckHost.width * 0.5 + 3.6; y: 11.5 }
                PathLine { x: neckHost.width * 0.5; y: 15.5 }
                PathLine { x: neckHost.width * 0.5 - 3.6; y: 11.5 }
                PathLine { x: neckHost.width * 0.5; y: 7.5 }
            }
            Rectangle { x: neckHost.width * 0.5 - 1.3; y: 10.2; width: 2.6; height: 2.6; radius: 1.3; color: root.c2 }
        }

        // 8. Pearl Necklace
        Item {
            visible: root.tpl === "pearl_necklace"
            anchors.fill: parent
            Repeater {
                model: 7
                Rectangle {
                    required property int index
                    readonly property real t: index / 6.0
                    x: 9 + t * (neckHost.width - 18) - width * 0.5
                    y: 4 + (1 - Math.pow(2 * t - 1, 2)) * 5.2 - height * 0.5
                    width: index === 3 ? 5.0 : 4.0; height: width; radius: width * 0.5
                    color: index % 2 === 0 ? root.c0 : root.c1
                    border.width: 0.65; border.color: root.c2
                }
            }
        }

        // 9. Lei
        Item {
            visible: root.tpl === "lei"
            anchors.fill: parent
            Repeater {
                model: 7
                Item {
                    id: leiFlower
                    required property int index
                    readonly property real t: index / 6.0
                    readonly property color col: index % 3 === 0 ? root.c0 : index % 3 === 1 ? root.c1 : root.c2
                    x: 8 + t * (neckHost.width - 16) - 4
                    y: 4 + (1 - Math.pow(2 * t - 1, 2)) * 5.5 - 4
                    width: 8; height: 8
                    Repeater {
                        model: 5
                        Rectangle {
                            required property int index
                            readonly property real a: index * Math.PI * 2 / 5
                            x: 2.6 + Math.cos(a) * 1.9; y: 2.6 + Math.sin(a) * 1.9
                            width: 2.8; height: 2.8; radius: 1.4; color: leiFlower.col
                        }
                    }
                    Rectangle { x: 2.8; y: 2.8; width: 2.4; height: 2.4; radius: 1.2; color: "#fef08a" }
                }
            }
        }

        // 10. Medal
        Shape {
            visible: root.tpl === "medal"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c0; strokeWidth: 2.4; capStyle: ShapePath.RoundCap
                startX: 11; startY: 2.5; PathLine { x: neckHost.width * 0.5; y: 11.5 }
PathLine { x: neckHost.width - 11; y: 2.5 }
            }
            ShapePath {
                strokeColor: root.c1; strokeWidth: 1.0; fillColor: root.c2
                startX: neckHost.width * 0.5 - 4.8; startY: 14.5
                PathArc { x: neckHost.width * 0.5 + 4.8; y: 14.5; radiusX: 4.8; radiusY: 4.8 }
                PathArc { x: neckHost.width * 0.5 - 4.8; y: 14.5; radiusX: 4.8; radiusY: 4.8 }
            }
            Rectangle { x: neckHost.width * 0.5 - 1.8; y: 12.7; width: 3.6; height: 3.6; radius: 1.8; color: root.c1 }
        }

        // 11. Bell Collar
        Shape {
            visible: root.tpl === "bell_collar"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c0; strokeWidth: 2.6; capStyle: ShapePath.RoundCap
                startX: 8; startY: 4; PathQuad { x: neckHost.width - 8; y: 4; controlX: neckHost.width * 0.5; controlY: 10.5 }
            }
            ShapePath {
                strokeColor: Qt.darker(root.c2, 1.3); strokeWidth: 0.9; fillColor: root.c2
                startX: neckHost.width * 0.5 - 4.2; startY: 11.5
                PathArc { x: neckHost.width * 0.5 + 4.2; y: 11.5; radiusX: 4.2; radiusY: 4.2 }
                PathArc { x: neckHost.width * 0.5 - 4.2; y: 11.5; radiusX: 4.2; radiusY: 4.2 }
            }
            Rectangle { x: neckHost.width * 0.5 - 1; y: 11; width: 2; height: 3.4; radius: 1; color: Qt.darker(root.c2, 1.8) }
        }

        // 12. Ribbon
        Shape {
            visible: root.tpl === "ribbon"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c0; strokeWidth: 2.0; capStyle: ShapePath.RoundCap
                startX: 8; startY: 4; PathQuad { x: neckHost.width - 8; y: 4; controlX: neckHost.width * 0.5; controlY: 9.8 }
            }
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.8; fillColor: root.c1; joinStyle: ShapePath.RoundJoin
                startX: neckHost.width * 0.5; startY: 7.5
                PathCubic { x: neckHost.width * 0.5; y: 7.5; control1X: neckHost.width * 0.5 - 9; control1Y: 2.5; control2X: neckHost.width * 0.5 - 9; control2Y: 12.5 }
                PathCubic { x: neckHost.width * 0.5; y: 7.5; control1X: neckHost.width * 0.5 + 9; control1Y: 2.5; control2X: neckHost.width * 0.5 + 9; control2Y: 12.5 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c0; strokeWidth: 1.5; capStyle: ShapePath.RoundCap
                startX: neckHost.width * 0.5 - 1; startY: 8.5; PathQuad { x: neckHost.width * 0.5 - 5.5; y: 18; controlX: neckHost.width * 0.5 - 4; controlY: 12 }
                PathMove { x: neckHost.width * 0.5 + 1; y: 8.5 }
PathQuad { x: neckHost.width * 0.5 + 5.5; y: 18; controlX: neckHost.width * 0.5 + 4; controlY: 12 }
            }
            Rectangle { x: neckHost.width * 0.5 - 2; y: 5.5; width: 4; height: 4; radius: 2; color: root.c2 }
        }

        // 13. Áo Dài Collar (mandarin collar + graceful front chest panel)
        Shape {
            visible: root.tpl === "ao_dai_collar"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: root.c2; strokeWidth: 1.0; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: neckHost.width; spanY: 19 }
                startX: 11; startY: 5.5
                PathQuad { x: neckHost.width - 11; y: 5.5; controlX: neckHost.width * 0.5; controlY: 9.2 }
                PathLine { x: neckHost.width - 13; y: 18.2 }
                PathQuad { x: 13; y: 18.2; controlX: neckHost.width * 0.5; controlY: 21.4 }
                PathLine { x: 11; y: 5.5 }
            }
            // Mandarin stand collar rim + diagonal placket line
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c1; strokeWidth: 1.5; capStyle: ShapePath.RoundCap
                startX: 14; startY: 5.8
                PathQuad { x: neckHost.width - 14; y: 5.8; controlX: neckHost.width * 0.5; controlY: 8.8 }
                PathMove { x: neckHost.width * 0.5; y: 8.4 }
                PathQuad { x: neckHost.width - 15; y: 15.5; controlX: neckHost.width * 0.62; controlY: 12 }
            }
            ClothPattern { cx: neckHost.width * 0.5; cy: 14.2; spreadW: 11; spreadH: 4 }
        }

        // 14. Sailor Collar (wide V-flap with double crisp stripes & front tie)
        Shape {
            visible: root.tpl === "sailor_collar"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: neckHost.width; spanY: 18 }
                startX: 7; startY: 3
                PathLine { x: neckHost.width * 0.5; y: 11.5 }
                PathLine { x: neckHost.width - 7; y: 3 }
                PathLine { x: neckHost.width - 5; y: 12.5 }
                PathLine { x: neckHost.width * 0.5; y: 18 }
                PathLine { x: 5; y: 12.5 }
                PathLine { x: 7; y: 3 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c1; strokeWidth: 1.05; capStyle: ShapePath.RoundCap
                startX: 7.5; startY: 11.5; PathLine { x: neckHost.width * 0.5; y: 15.8 }
PathLine { x: neckHost.width - 7.5; y: 11.5 }
            }
            ShapePath {
                fillColor: root.c2; strokeColor: Qt.darker(root.c2, 1.3); strokeWidth: 0.7; joinStyle: ShapePath.RoundJoin
                startX: neckHost.width * 0.5; startY: 11.5
                PathLine { x: neckHost.width * 0.5 + 3.5; y: 19 }
PathLine { x: neckHost.width * 0.5; y: 17.5 }
PathLine { x: neckHost.width * 0.5 - 3.5; y: 19 }
PathLine { x: neckHost.width * 0.5; y: 11.5 }
            }
        }
    }

    // ==================== TORSO / BODY GARMENTS (15..25) ====================
    Item {
        id: bellyHost
        visible: root.layerActive && root.renderLayer === "front" && ["vest", "sweater", "hoodie", "raincoat", "life_ring", "kimono_sash", "tutu", "overalls", "apron", "jersey", "armor"].includes(root.tpl)
        x: root.bellyPt.x - width * 0.5
        y: root.bellyPt.y - height * 0.45
        width: root.bw + 12
        height: root.bh + 8
        transformOrigin: Item.Center
        scale: root.anchor.belly.scale * root.tierScaleBoost

        // 15. Vest
        Shape {
            visible: root.tpl === "vest"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: bellyHost.width; spanY: bellyHost.height }
                startX: 7; startY: 3
                PathLine { x: bellyHost.width * 0.44; y: 6 }
                PathLine { x: bellyHost.width * 0.44; y: bellyHost.height - 3 }
                PathQuad { x: 6; y: bellyHost.height - 5; controlX: bellyHost.width * 0.24; controlY: bellyHost.height }
                PathLine { x: 7; y: 3 }
                PathMove { x: bellyHost.width - 7; y: 3 }
                PathLine { x: bellyHost.width * 0.56; y: 6 }
                PathLine { x: bellyHost.width * 0.56; y: bellyHost.height - 3 }
                PathQuad { x: bellyHost.width - 6; y: bellyHost.height - 5; controlX: bellyHost.width * 0.76; controlY: bellyHost.height }
                PathLine { x: bellyHost.width - 7; y: 3 }
            }
            Rectangle { x: bellyHost.width * 0.48 - 1.2; y: 9; width: 2.4; height: 2.4; radius: 1.2; color: root.c2 }
            Rectangle { x: bellyHost.width * 0.48 - 1.2; y: 14; width: 2.4; height: 2.4; radius: 1.2; color: root.c2 }
            ClothPattern { cx: bellyHost.width * 0.26; cy: 12; spreadW: 7; spreadH: 5 }
        }

        // 16. Sweater
        Shape {
            visible: root.tpl === "sweater"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: bellyHost.width; spanY: bellyHost.height }
                startX: 5; startY: 4
                PathQuad { x: bellyHost.width - 5; y: 4; controlX: bellyHost.width * 0.5; controlY: 8.5 }
                PathLine { x: bellyHost.width - 7; y: bellyHost.height - 4.5 }
                PathQuad { x: 7; y: bellyHost.height - 4.5; controlX: bellyHost.width * 0.5; controlY: bellyHost.height + 1 }
                PathLine { x: 5; y: 4 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c1; strokeWidth: 2.0; capStyle: ShapePath.RoundCap
                startX: 8; startY: bellyHost.height - 5.2
                PathQuad { x: bellyHost.width - 8; y: bellyHost.height - 5.2; controlX: bellyHost.width * 0.5; controlY: bellyHost.height - 1.5 }
            }
            ClothPattern { cx: bellyHost.width * 0.5; cy: 11.5; spreadW: 16; spreadH: 5 }
        }

        // 17. Hoodie
        Shape {
            visible: root.tpl === "hoodie"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: bellyHost.width; spanY: bellyHost.height }
                startX: 5; startY: 3.5
                PathQuad { x: bellyHost.width - 5; y: 3.5; controlX: bellyHost.width * 0.5; controlY: 8.2 }
                PathLine { x: bellyHost.width - 7; y: bellyHost.height - 4.5 }
                PathQuad { x: 7; y: bellyHost.height - 4.5; controlX: bellyHost.width * 0.5; controlY: bellyHost.height + 1 }
                PathLine { x: 5; y: 3.5 }
            }
            // Front kangaroo pocket
            ShapePath {
                strokeColor: root.c1; strokeWidth: 0.9; fillColor: Qt.darker(root.c0, 1.12)
                startX: bellyHost.width * 0.34; startY: 11.5
                PathLine { x: bellyHost.width * 0.66; y: 11.5 }
                PathLine { x: bellyHost.width * 0.69; y: bellyHost.height - 4 }
                PathQuad { x: bellyHost.width * 0.31; y: bellyHost.height - 4; controlX: bellyHost.width * 0.5; controlY: bellyHost.height - 2 }
                PathLine { x: bellyHost.width * 0.34; y: 11.5 }
            }
            // Drawstrings
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c2; strokeWidth: 1.1; capStyle: ShapePath.RoundCap
                startX: bellyHost.width * 0.43; startY: 6.5; PathLine { x: bellyHost.width * 0.42; y: 13 }
                PathMove { x: bellyHost.width * 0.57; y: 6.5 }
PathLine { x: bellyHost.width * 0.58; y: 13 }
            }
            ClothPattern { cx: bellyHost.width * 0.5; cy: 14.5; spreadW: 11; spreadH: 4 }
        }

        // 18. Raincoat
        Shape {
            visible: root.tpl === "raincoat"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 1.0; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: bellyHost.width; spanY: bellyHost.height }
                startX: 5.5; startY: 3.5
                PathQuad { x: bellyHost.width - 5.5; y: 3.5; controlX: bellyHost.width * 0.5; controlY: 7.8 }
                PathLine { x: bellyHost.width - 6.8; y: bellyHost.height - 4 }
                PathQuad { x: 6.8; y: bellyHost.height - 4; controlX: bellyHost.width * 0.5; controlY: bellyHost.height + 1 }
                PathLine { x: 5.5; y: 3.5 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c1; strokeWidth: 1.2; capStyle: ShapePath.RoundCap
                startX: bellyHost.width * 0.5; startY: 5.5; PathLine { x: bellyHost.width * 0.5; y: bellyHost.height - 2 }
            }
            Rectangle { x: bellyHost.width * 0.5 - 1.3; y: 8.5; width: 2.6; height: 2.6; radius: 1.3; color: root.c2 }
            Rectangle { x: bellyHost.width * 0.5 - 1.3; y: 13.5; width: 2.6; height: 2.6; radius: 1.3; color: root.c2 }
            ClothPattern { cx: bellyHost.width * 0.28; cy: 11.5; spreadW: 8; spreadH: 4 }
        }

        // 19. Life Ring (front plump striped float encircling waist)
        Shape {
            id: lifeRingShape
            visible: root.tpl === "life_ring"
            x: -4; y: 1; width: bellyHost.width + 8; height: bellyHost.height
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c0; strokeWidth: 7.4; capStyle: ShapePath.RoundCap
                startX: 5; startY: 8
                PathQuad { x: lifeRingShape.width - 5; y: 8; controlX: lifeRingShape.width * 0.5; controlY: 19 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c1; strokeWidth: 7.4; capStyle: ShapePath.FlatCap
                startX: lifeRingShape.width * 0.26; startY: 11.8
                PathQuad { x: lifeRingShape.width * 0.36; y: 13.1; controlX: lifeRingShape.width * 0.31; controlY: 12.6 }
                PathMove { x: lifeRingShape.width * 0.64; y: 13.1 }
                PathQuad { x: lifeRingShape.width * 0.74; y: 11.8; controlX: lifeRingShape.width * 0.69; controlY: 12.6 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: Qt.alpha("#ffffff", 0.55); strokeWidth: 1.1; capStyle: ShapePath.RoundCap
                startX: 8; startY: 6.2
                PathQuad { x: lifeRingShape.width - 8; y: 6.2; controlX: lifeRingShape.width * 0.5; controlY: 16.5 }
            }
        }

        // 20. Kimono Sash (V-wrap + wide obi)
        Shape {
            visible: root.tpl === "kimono_sash"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: bellyHost.width; spanY: bellyHost.height }
                startX: 7; startY: 3
                PathLine { x: bellyHost.width * 0.56; y: 9.5 }
                PathLine { x: bellyHost.width - 7; y: 3 }
                PathLine { x: bellyHost.width - 4.5; y: bellyHost.height - 4 }
                PathQuad { x: 4.5; y: bellyHost.height - 4; controlX: bellyHost.width * 0.5; controlY: bellyHost.height + 1 }
                PathLine { x: 7; y: 3 }
            }
            ShapePath {
                strokeColor: root.c2; strokeWidth: 0.9; fillColor: root.c1
                startX: 5.5; startY: 9.5
                PathQuad { x: bellyHost.width - 5.5; y: 9.5; controlX: bellyHost.width * 0.5; controlY: 12.2 }
                PathLine { x: bellyHost.width - 4.8; y: 15.5 }
                PathQuad { x: 4.8; y: 15.5; controlX: bellyHost.width * 0.5; controlY: 18.2 }
                PathLine { x: 5.5; y: 9.5 }
            }
            Rectangle { x: bellyHost.width * 0.5 - 3; y: 11.2; width: 6; height: 4.2; radius: 1.5; color: root.c2 }
            ClothPattern { cx: bellyHost.width * 0.30; cy: 8.5; spreadW: 8; spreadH: 3 }
        }

        // 21. Tutu (fluffy scalloped tulle)
        Shape {
            id: tutuShape
            visible: root.tpl === "tutu"
            x: -3; y: 3; width: bellyHost.width + 6; height: bellyHost.height
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: root.c1; strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: tutuShape.width; spanY: 16 }
                startX: 6; startY: 4
                PathQuad { x: tutuShape.width - 6; y: 4; controlX: tutuShape.width * 0.5; controlY: 8.2 }
                PathLine { x: tutuShape.width - 1; y: 14.5 }
                PathQuad { x: tutuShape.width * 0.78; y: 16; controlX: tutuShape.width * 0.90; controlY: 17.8 }
                PathQuad { x: tutuShape.width * 0.50; y: 16.5; controlX: tutuShape.width * 0.64; controlY: 18.5 }
                PathQuad { x: tutuShape.width * 0.22; y: 16; controlX: tutuShape.width * 0.36; controlY: 18.5 }
                PathQuad { x: 1; y: 14.5; controlX: tutuShape.width * 0.10; controlY: 17.8 }
                PathLine { x: 6; y: 4 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c2; strokeWidth: 1.8; capStyle: ShapePath.RoundCap
                startX: 6; startY: 4.5; PathQuad { x: tutuShape.width - 6; y: 4.5; controlX: tutuShape.width * 0.5; controlY: 8.5 }
            }
            ClothPattern { cx: tutuShape.width * 0.5; cy: 11.5; spreadW: 20; spreadH: 4 }
        }

        // 22. Overalls
        Shape {
            visible: root.tpl === "overalls"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            // Straps
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c0; strokeWidth: 3.0; capStyle: ShapePath.RoundCap
                startX: 12; startY: 2.5; PathLine { x: 16; y: 9.5 }
                PathMove { x: bellyHost.width - 12; y: 2.5 }
PathLine { x: bellyHost.width - 16; y: 9.5 }
            }
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: bellyHost.width; spanY: bellyHost.height }
                startX: 12; startY: 8.5
                PathQuad { x: bellyHost.width - 12; y: 8.5; controlX: bellyHost.width * 0.5; controlY: 10.2 }
                PathLine { x: bellyHost.width - 6; y: bellyHost.height - 4 }
                PathQuad { x: 6; y: bellyHost.height - 4; controlX: bellyHost.width * 0.5; controlY: bellyHost.height + 0.5 }
                PathLine { x: 12; y: 8.5 }
            }
            Rectangle { x: 14.5; y: 8.0; width: 3.0; height: 3.0; radius: 1.5; color: root.c2 }
            Rectangle { x: bellyHost.width - 17.5; y: 8.0; width: 3.0; height: 3.0; radius: 1.5; color: root.c2 }
            Rectangle { x: bellyHost.width * 0.5 - 5; y: 11.5; width: 10; height: 6.5; radius: 1.8; color: Qt.lighter(root.c0, 1.15); border.width: 0.7; border.color: root.c1 }
            ClothPattern { cx: bellyHost.width * 0.5; cy: 15; spreadW: 12; spreadH: 4 }
        }

        // 23. Apron
        Shape {
            visible: root.tpl === "apron"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c1; strokeWidth: 1.8; capStyle: ShapePath.RoundCap
                startX: 6; startY: 6.5; PathQuad { x: bellyHost.width - 6; y: 6.5; controlX: bellyHost.width * 0.5; controlY: 10 }
            }
            ShapePath {
                strokeColor: root.c1; strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: bellyHost.width; spanY: bellyHost.height }
                startX: 13; startY: 7
                PathQuad { x: bellyHost.width - 13; y: 7; controlX: bellyHost.width * 0.5; controlY: 9.2 }
                PathLine { x: bellyHost.width - 10; y: bellyHost.height - 3.5 }
                PathQuad { x: 10; y: bellyHost.height - 3.5; controlX: bellyHost.width * 0.5; controlY: bellyHost.height + 0.5 }
                PathLine { x: 13; y: 7 }
            }
            Rectangle { x: bellyHost.width * 0.5 - 5; y: 11.5; width: 10; height: 5.5; radius: 1.5; color: root.c2; border.width: 0.6; border.color: root.c1 }
            ClothPattern { cx: bellyHost.width * 0.5; cy: 14; spreadW: 10; spreadH: 4 }
        }

        // 24. Jersey
        Shape {
            visible: root.tpl === "jersey"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: bellyHost.width; spanY: bellyHost.height }
                startX: 6; startY: 3.5
                PathLine { x: bellyHost.width * 0.5; y: 8.5 }
                PathLine { x: bellyHost.width - 6; y: 3.5 }
                PathLine { x: bellyHost.width - 6.5; y: bellyHost.height - 4 }
                PathQuad { x: 6.5; y: bellyHost.height - 4; controlX: bellyHost.width * 0.5; controlY: bellyHost.height + 0.5 }
                PathLine { x: 6; y: 3.5 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c1; strokeWidth: 1.5; capStyle: ShapePath.RoundCap
                startX: 8; startY: 5; PathLine { x: bellyHost.width * 0.5; y: 9.5 }
PathLine { x: bellyHost.width - 8; y: 5 }
                PathMove { x: 7.5; y: bellyHost.height - 5.5 }
PathQuad { x: bellyHost.width - 7.5; y: bellyHost.height - 5.5; controlX: bellyHost.width * 0.5; controlY: bellyHost.height - 1.5 }
            }
            Rectangle { x: bellyHost.width * 0.5 - 2.5; y: 11; width: 5; height: 5; radius: 1.5; color: root.c2 }
            ClothPattern { cx: bellyHost.width * 0.28; cy: 12.5; spreadW: 8; spreadH: 4 }
        }

        // 25. Armor
        Shape {
            visible: root.tpl === "armor"
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            // Pauldrons + chestplate
            ShapePath {
                strokeColor: Qt.lighter(root.c1, 1.35); strokeWidth: 1.0; joinStyle: ShapePath.RoundJoin
                fillGradient: ClothFill { spanX: bellyHost.width; spanY: bellyHost.height }
                startX: 4; startY: 5
                PathQuad { x: 18; y: 4.5; controlX: 11; controlY: 1 }
                PathQuad { x: bellyHost.width - 18; y: 4.5; controlX: bellyHost.width * 0.5; controlY: 8.5 }
                PathQuad { x: bellyHost.width - 4; y: 5; controlX: bellyHost.width - 11; controlY: 1 }
                PathLine { x: bellyHost.width - 6; y: bellyHost.height - 4.5 }
                PathLine { x: bellyHost.width * 0.5; y: bellyHost.height }
                PathLine { x: 6; y: bellyHost.height - 4.5 }
                PathLine { x: 4; y: 5 }
            }
            ShapePath {
                strokeWidth: 0.7; strokeColor: "#ffffff"; fillColor: root.c2
                startX: bellyHost.width * 0.5; startY: 8.5
                PathLine { x: bellyHost.width * 0.5 + 3.2; y: 12.2 }
                PathLine { x: bellyHost.width * 0.5; y: 15.8 }
                PathLine { x: bellyHost.width * 0.5 - 3.2; y: 12.2 }
                PathLine { x: bellyHost.width * 0.5; y: 8.5 }
            }
            ClothPattern { cx: bellyHost.width * 0.26; cy: 11; spreadW: 7; spreadH: 4 }
        }
    }

    // ==================== TIER-SCALED SPARKLE GLEAMS & ESSENCE MOTES ====================
    Repeater {
        model: (root.layerActive && root.renderLayer === "front" && root.tierRank >= 2 && root.effectsEnabled)
            ? (root.powerSaver ? Math.min(2, root.tierRank) : (root.tierRank >= 6 ? 5 : root.tierRank >= 4 ? 4 : root.tierRank >= 3 ? 3 : 2))
            : 0
        Shape {
            id: clothGleam
            required property int index
            readonly property real ang: (root.tierRank >= 3 && root.motionEnabled)
                ? ((root.orbitPhase * 1.8 + index / Math.max(1, root.tierRank >= 4 ? 4 : 3)) * Math.PI * 2 + 0.9)
                : (index * 2.0 + 1.0)
            readonly property real pulse: root.motionEnabled ? (0.45 + 0.55 * Math.sin(root.shimmer * Math.PI * 4 + index * 2.0 + 1.0)) : 0.85
            x: root.bellyPt.x + (root.tierRank >= 3 ? Math.cos(ang) * (18 + (root.tierRank >= 6 ? 4 : 0)) : (-14 + index * 28)) - width * 0.5
            y: root.neckPt.y + (root.tierRank >= 3 ? (4 + Math.sin(ang) * 7) : ((index % 2) * 8)) - height * 0.5
            width: root.tierRank >= 6 ? 7.6 : 6.4
            height: width
            opacity: Math.min(1.0, pulse * (root.tierRank === 2 ? (0.56 + root.hoverAmount * 0.35 + root.tapPulse * 0.42) : (0.78 + root.hoverAmount * 0.22 + root.tapPulse * 0.28)))
            scale: 0.65 + pulse * 0.45 + root.tapPulse * 0.20
            rotation: root.tierRank >= 6 && root.motionEnabled ? (root.orbitPhase * 360 * (index % 2 === 0 ? -1 : 1)) : 0
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0; fillColor: clothGleam.index % 2 === 0 ? "#fffbeb" : root.tierAccentColor
                startX: clothGleam.width * 0.5; startY: 0.3
                PathLine { x: clothGleam.width * 0.61; y: clothGleam.height * 0.39 }
                PathLine { x: clothGleam.width - 0.3; y: clothGleam.height * 0.5 }
                PathLine { x: clothGleam.width * 0.61; y: clothGleam.height * 0.61 }
                PathLine { x: clothGleam.width * 0.5; y: clothGleam.height - 0.3 }
                PathLine { x: clothGleam.width * 0.39; y: clothGleam.height * 0.61 }
                PathLine { x: 0.3; y: clothGleam.height * 0.5 }
                PathLine { x: clothGleam.width * 0.39; y: clothGleam.height * 0.39 }
                PathLine { x: clothGleam.width * 0.5; y: 0.3 }
            }
        }
    }
}
