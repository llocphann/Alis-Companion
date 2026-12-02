pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes
import "WardrobeAnchors.js" as Anchors
import "WardrobeCatalog.js" as Catalog

// Parametric chibi accessory renderer supporting all 30 catalog templates,
// 6 patterns, palette colors, sparkle glints, scale, and per-species 3D anchors.
// `renderLayer`: "head" (placed inside WaterDropletBody torso) or
//                "face" (placed inside faceOverlay so it follows 3D face yaw).
Item {
    id: root
    required property var body
    property string itemId: "none"
    property var visualOverride: null
    property string renderLayer: "head"

    readonly property var catalogItem: Catalog.byId(itemId)
    readonly property string itemTier: catalogItem ? String(catalogItem.tier || "common") : "common"
    readonly property int tierRank: Math.max(1, Catalog.tierRank(itemTier) || 1)
    readonly property var visual: visualOverride ? visualOverride : Anchors.resolveCatalogVisual(Catalog, "accessory", itemId)
    readonly property string tpl: visual ? String(visual.template || "") : ""
    readonly property bool isFaceItem: Anchors.isFaceAccessory(tpl)
    readonly property bool layerMatches: renderLayer === "face" ? isFaceItem : !isFaceItem
    readonly property bool activeVisual: !!visual && tpl !== "" && layerMatches

    visible: activeVisual
    anchors.fill: parent

    readonly property var colors: Anchors.normalizeColors(visual?.colors, ["#38bdf8", "#bae6fd", "#fef08a"])
    readonly property color c0: colors[0]
    readonly property color c1: colors[1]
    readonly property color c2: colors[2]
    readonly property string pattern: String(visual?.pattern || "solid")
    readonly property bool hasSparkle: tierRank >= 2
    readonly property real itemScale: Math.max(0.65, Math.min(1.45, Number(visual?.scale ?? 1.0)))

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
    // Tier 6 (Mythic) prismatic accent cycling; Tier 4+ (Epic+) thinking resonance tint
    readonly property color tierAccentColor: {
        if (tierRank >= 6 && effectsEnabled) {
            const p = (orbitPhase * 3.0 + shimmer) * Math.PI * 2
            const u = 0.5 + 0.5 * Math.sin(p)
            const v = 0.5 + 0.5 * Math.cos(p * 0.7)
            return _mixCol(_mixCol(c2, c1, u), c0, v * 0.35)
        }
        if (tierRank >= 4 && thinkingBlend > 0.01 && effectsEnabled) {
            return _mixCol(c2, thinkingTint, thinkingBlend * 0.60)
        }
        return c2
    }
    // Tier 2+: reactive hover/tap bounce; Tier 3+: gentle living secondary sway & float
    readonly property real tierScaleBoost: (tierRank >= 2 && motionEnabled) ? (1.0 + hoverAmount * 0.045 + tapPulse * 0.085) : 1.0
    readonly property real tierSwayDeg: (tierRank >= 3 && motionEnabled) ? Math.sin(shimmer * Math.PI * 2) * (tierRank >= 5 ? 3.2 : 2.0) : 0
    readonly property real tierFloatY: (tierRank >= 3 && motionEnabled) ? Math.sin(shimmer * Math.PI * 2 + 0.7) * (tierRank >= 5 ? -1.4 : -0.8) : 0

    // Projected 3D head/ear/clip/halo anchor positions inside torso pixel space.
    readonly property var crownPt: Anchors.projectPoint(body, anchor.crown)
    readonly property var browPt: Anchors.projectPoint(body, anchor.brow)
    readonly property var haloPt: Anchors.projectPoint(body, anchor.halo)
    readonly property var clipPt: Anchors.projectPoint(body, anchor.clip)
    readonly property var earLeftPt: Anchors.projectPoint(body, { x: -anchor.ear.x, y: anchor.ear.y, z: anchor.ear.z })
    readonly property var earRightPt: Anchors.projectPoint(body, { x: anchor.ear.x, y: anchor.ear.y, z: anchor.ear.z })

    // Face-plane eye & mouth geometry in WaterDropletFace 76x92 coordinate space.
    readonly property real eyeLeftX: 25
    readonly property real eyeRightX: 51
    readonly property real eyeY: 54
    readonly property real mouthY: 63

    // Reusable pattern gradient factory component via inline helper properties.
    component PatternFill: LinearGradient {
        property real spanX: 32
        property real spanY: 18
        x1: 0; y1: 0
        x2: root.pattern === "stripes" ? 7 : spanX * 0.25
        y2: root.pattern === "stripes" ? 7 : spanY
        spread: root.pattern === "stripes" ? Gradient.RepeatSpread : Gradient.PadSpread
        GradientStop { position: 0.0; color: root.c0 }
        GradientStop { position: root.pattern === "stripes" ? 0.48 : 1.0; color: root.pattern === "stripes" ? root.c0 : (root.pattern === "gradient" ? root.c1 : root.c0) }
        GradientStop { position: root.pattern === "stripes" ? 0.50 : 1.0; color: root.pattern === "stripes" ? root.c1 : (root.pattern === "gradient" ? root.c1 : root.c0) }
        GradientStop { position: 1.0; color: root.pattern === "solid" || root.pattern === "dots" || root.pattern === "stars" || root.pattern === "plaid" ? root.c0 : root.c1 }
    }

    // Reusable subtle pattern motif overlay (dots, stars, plaid) placed in safe inner region.
    component PatternAccents: Shape {
        id: patShape
        property real cx: 18
        property real cy: 10
        property real spreadW: 12
        property real spreadH: 6
        visible: root.pattern === "dots" || root.pattern === "stars" || root.pattern === "plaid"
        anchors.fill: parent
        antialiasing: true
        preferredRendererType: Shape.CurveRenderer
        // Polka dots
        ShapePath {
            strokeWidth: 0
            fillColor: root.pattern === "dots" ? Qt.alpha(root.c1, 0.9) : "transparent"
            startX: patShape.cx - patShape.spreadW * 0.45 - 1.4; startY: patShape.cy
            PathArc { x: patShape.cx - patShape.spreadW * 0.45 + 1.4; y: patShape.cy; radiusX: 1.4; radiusY: 1.4 }
            PathArc { x: patShape.cx - patShape.spreadW * 0.45 - 1.4; y: patShape.cy; radiusX: 1.4; radiusY: 1.4 }
            PathMove { x: patShape.cx + patShape.spreadW * 0.45 - 1.4; y: patShape.cy }
            PathArc { x: patShape.cx + patShape.spreadW * 0.45 + 1.4; y: patShape.cy; radiusX: 1.4; radiusY: 1.4 }
            PathArc { x: patShape.cx + patShape.spreadW * 0.45 - 1.4; y: patShape.cy; radiusX: 1.4; radiusY: 1.4 }
            PathMove { x: patShape.cx - 1.5; y: patShape.cy - patShape.spreadH * 0.42 }
            PathArc { x: patShape.cx + 1.5; y: patShape.cy - patShape.spreadH * 0.42; radiusX: 1.5; radiusY: 1.5 }
            PathArc { x: patShape.cx - 1.5; y: patShape.cy - patShape.spreadH * 0.42; radiusX: 1.5; radiusY: 1.5 }
        }
        // Tiny 4-point star accents
        ShapePath {
            strokeWidth: 0
            fillColor: root.pattern === "stars" ? Qt.alpha(root.c2, 0.95) : "transparent"
            startX: patShape.cx; startY: patShape.cy - 2.6
            PathLine { x: patShape.cx + 0.8; y: patShape.cy - 0.8 }
            PathLine { x: patShape.cx + 2.6; y: patShape.cy }
            PathLine { x: patShape.cx + 0.8; y: patShape.cy + 0.8 }
            PathLine { x: patShape.cx; y: patShape.cy + 2.6 }
            PathLine { x: patShape.cx - 0.8; y: patShape.cy + 0.8 }
            PathLine { x: patShape.cx - 2.6; y: patShape.cy }
            PathLine { x: patShape.cx - 0.8; y: patShape.cy - 0.8 }
            PathLine { x: patShape.cx; y: patShape.cy - 2.6 }
        }
        // Delicate plaid lattice
        ShapePath {
            fillColor: "transparent"
            strokeColor: root.pattern === "plaid" ? Qt.alpha(root.c1, 0.65) : "transparent"
            strokeWidth: 0.95
            capStyle: ShapePath.RoundCap
            startX: patShape.cx - patShape.spreadW * 0.45; startY: patShape.cy - patShape.spreadH * 0.35
            PathLine { x: patShape.cx + patShape.spreadW * 0.45; y: patShape.cy + patShape.spreadH * 0.35 }
            PathMove { x: patShape.cx + patShape.spreadW * 0.45; y: patShape.cy - patShape.spreadH * 0.35 }
            PathLine { x: patShape.cx - patShape.spreadW * 0.45; y: patShape.cy + patShape.spreadH * 0.35 }
        }
    }

    // ==================== HEAD ANCHORED ACCESSORIES ====================
    Item {
        id: crownHost
        visible: root.activeVisual && !root.isFaceItem && !["tiara", "headband", "beanie", "cap", "flower_crown", "cat_ears", "bunny_ears", "horns", "halo", "headphones", "hairclip", "bow"].includes(root.tpl)
        x: root.crownPt.x - width * 0.5
        y: root.crownPt.y - height + 4.5 + root.tierFloatY
        width: 44
        height: 28
        transformOrigin: Item.Bottom
        scale: root.anchor.crown.scale * root.itemScale * root.tierScaleBoost
        rotation: root.anchor.crown.tilt + root.tierSwayDeg

        // 1. Crown
        Shape {
            visible: root.tpl === "crown"
            x: 6; y: 6; width: 32; height: 20
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.lighter(root.c2, 1.35); strokeWidth: 1.0; joinStyle: ShapePath.RoundJoin
                fillGradient: PatternFill { spanX: 32; spanY: 20 }
                startX: 3; startY: 18
                PathLine { x: 4.5; y: 6 }
                PathLine { x: 10.5; y: 11.5 }
                PathLine { x: 16; y: 3 }
                PathLine { x: 21.5; y: 11.5 }
                PathLine { x: 27.5; y: 6 }
                PathLine { x: 29; y: 18 }
                PathQuad { x: 3; y: 18; controlX: 16; controlY: 20.5 }
            }
            ShapePath {
                strokeWidth: 0.7; strokeColor: Qt.alpha("#ffffff", 0.55); fillColor: root.c1
                startX: 4; startY: 15.5
                PathQuad { x: 28; y: 15.5; controlX: 16; controlY: 17.6 }
                PathLine { x: 28.8; y: 18 }
                PathQuad { x: 3.2; y: 18; controlX: 16; controlY: 20.2 }
                PathLine { x: 4; y: 15.5 }
            }
            Rectangle { x: 14; y: 1; width: 4; height: 4; radius: 2; color: root.c2; border.width: 0.6; border.color: "#ffffff" }
            Rectangle { x: 3; y: 4; width: 3.4; height: 3.4; radius: 1.7; color: root.c1; border.width: 0.5; border.color: "#ffffff" }
            Rectangle { x: 25.6; y: 4; width: 3.4; height: 3.4; radius: 1.7; color: root.c1; border.width: 0.5; border.color: "#ffffff" }
            Rectangle { x: 14.3; y: 12.2; width: 3.4; height: 3.4; radius: 1.7; color: root.c2 }
            PatternAccents { cx: 16; cy: 13; spreadW: 12; spreadH: 5 }
        }

        // 3. Party Hat
        Shape {
            visible: root.tpl === "party_hat"
            x: 10; y: 1; width: 24; height: 26
            rotation: -7
            transformOrigin: Item.Bottom
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.lighter(root.c1, 1.3); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: PatternFill { spanX: 24; spanY: 24 }
                startX: 12; startY: 3.5
                PathLine { x: 21; y: 22 }
                PathQuad { x: 3; y: 22; controlX: 12; controlY: 24.5 }
                PathLine { x: 12; y: 3.5 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c2; strokeWidth: 2.2; capStyle: ShapePath.RoundCap
                startX: 3.5; startY: 22
                PathQuad { x: 20.5; y: 22; controlX: 12; controlY: 24.2 }
            }
            PatternAccents { cx: 12; cy: 15; spreadW: 9; spreadH: 7 }
            Rectangle { x: 9.5; y: 0.5; width: 5; height: 5; radius: 2.5; color: root.c2; border.width: 0.7; border.color: "#ffffff" }
        }

        // 4. Witch Hat
        Shape {
            visible: root.tpl === "witch_hat"
            x: 1; y: 0; width: 42; height: 27
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.lighter(root.c1, 1.25); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: PatternFill { spanX: 42; spanY: 26 }
                startX: 2; startY: 22.5
                PathQuad { x: 21; y: 19.5; controlX: 11; controlY: 20 }
                PathQuad { x: 40; y: 22.5; controlX: 31; controlY: 20 }
                PathQuad { x: 21; y: 25.8; controlX: 31; controlY: 26.2 }
                PathQuad { x: 2; y: 22.5; controlX: 11; controlY: 26.2 }
            }
            ShapePath {
                strokeColor: Qt.lighter(root.c1, 1.25); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: PatternFill { spanX: 42; spanY: 22 }
                startX: 11; startY: 21
                PathCubic { x: 24.5; y: 2.0; control1X: 14; control1Y: 11; control2X: 18; control2Y: 4 }
                PathCubic { x: 31; y: 21; control1X: 25; control1Y: 7; control2X: 27.5; control2Y: 14 }
                PathQuad { x: 11; y: 21; controlX: 21; controlY: 22.6 }
            }
            ShapePath {
                strokeWidth: 0; fillColor: root.c1
                startX: 12.3; startY: 17.8
                PathQuad { x: 29.7; y: 17.8; controlX: 21; controlY: 19.3 }
                PathLine { x: 30.6; y: 20.6 }
                PathQuad { x: 11.4; y: 20.6; controlX: 21; controlY: 22.2 }
                PathLine { x: 12.3; y: 17.8 }
            }
            Rectangle { x: 18.6; y: 17.4; width: 4.8; height: 4.0; radius: 1; color: "transparent"; border.width: 1.1; border.color: root.c2 }
            PatternAccents { cx: 21; cy: 13; spreadW: 10; spreadH: 6 }
        }

        // 5. Santa Hat
        Shape {
            visible: root.tpl === "santa_hat"
            x: 3; y: 2; width: 38; height: 24
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: PatternFill { spanX: 36; spanY: 22 }
                startX: 7; startY: 19
                PathCubic { x: 33; y: 14; control1X: 11; control1Y: 2; control2X: 28; control2Y: 1 }
                PathCubic { x: 28; y: 19; control1X: 30; control1Y: 16; control2X: 29; control2Y: 18 }
                PathQuad { x: 7; y: 19; controlX: 17.5; controlY: 21 }
            }
            PatternAccents { cx: 18; cy: 12; spreadW: 10; spreadH: 5 }
            ShapePath {
                strokeColor: Qt.alpha("#94a3b8", 0.55); strokeWidth: 0.7; fillColor: root.c1
                startX: 5; startY: 17.5
                PathQuad { x: 30; y: 17.5; controlX: 17.5; controlY: 15.2 }
                PathQuad { x: 30; y: 22; controlX: 32.5; controlY: 19.5 }
                PathQuad { x: 5; y: 22; controlX: 17.5; controlY: 24 }
                PathQuad { x: 5; y: 17.5; controlX: 2.5; controlY: 19.5 }
            }
            Rectangle { x: 30.5; y: 11.5; width: 6.2; height: 6.2; radius: 3.1; color: root.c2; border.width: 0.6; border.color: "#cbd5e1" }
        }

        // 6. Straw Hat
        Shape {
            visible: root.tpl === "straw_hat"
            x: 0; y: 7; width: 44; height: 20
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.9
                fillGradient: PatternFill { spanX: 44; spanY: 18 }
                startX: 2; startY: 14
                PathQuad { x: 22; y: 10.5; controlX: 11; controlY: 11 }
                PathQuad { x: 42; y: 14; controlX: 33; controlY: 11 }
                PathQuad { x: 22; y: 18.2; controlX: 34; controlY: 18.5 }
                PathQuad { x: 2; y: 14; controlX: 10; controlY: 18.5 }
            }
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.9
                fillGradient: PatternFill { spanX: 44; spanY: 16 }
                startX: 11; startY: 13.5
                PathCubic { x: 33; y: 13.5; control1X: 12; control1Y: 3.5; control2X: 32; control2Y: 3.5 }
                PathQuad { x: 11; y: 13.5; controlX: 22; controlY: 15.2 }
            }
            ShapePath {
                strokeWidth: 0; fillColor: root.c1
                startX: 11.4; startY: 10.8
                PathQuad { x: 32.6; y: 10.8; controlX: 22; controlY: 12.2 }
                PathLine { x: 33; y: 13.4 }
                PathQuad { x: 11; y: 13.4; controlX: 22; controlY: 14.8 }
                PathLine { x: 11.4; y: 10.8 }
            }
            PatternAccents { cx: 22; cy: 8.5; spreadW: 11; spreadH: 4 }
        }

        // 7. Pirate Hat (crisp upturned 3-cornered tricorn + trim + pirate emblem)
        Shape {
            visible: root.tpl === "pirate_hat"
            x: 0; y: 2; width: 44; height: 25
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            // Rounded dark inner crown peeking above front flap
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.45); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillColor: Qt.darker(root.c0, 1.32)
                startX: 11; startY: 14
                PathCubic { x: 33; y: 14; control1X: 13; control1Y: 3.5; control2X: 31; control2Y: 3.5 }
                PathLine { x: 33; y: 18 }
                PathLine { x: 11; y: 18 }
                PathLine { x: 11; y: 14 }
            }
            // Iconic wide upturned tricorn front brim
            ShapePath {
                strokeColor: root.c2; strokeWidth: 1.5; joinStyle: ShapePath.RoundJoin
                fillGradient: PatternFill { spanX: 44; spanY: 22 }
                startX: 1.5; startY: 13.5
                PathQuad { x: 11; y: 9.5; controlX: 5.5; controlY: 9.2 }
                PathQuad { x: 22; y: 5.0; controlX: 17; controlY: 6.5 }
                PathQuad { x: 33; y: 9.5; controlX: 27; controlY: 6.5 }
                PathQuad { x: 42.5; y: 13.5; controlX: 38.5; controlY: 9.2 }
                PathCubic { x: 22; y: 22.0; control1X: 39; control1Y: 20.5; control2X: 30; control2Y: 22.2 }
                PathCubic { x: 1.5; y: 13.5; control1X: 14; control1Y: 22.2; control2X: 5; control2Y: 20.5 }
            }
            // Crisp inner brim fold bevel + crossed bone strokes
            ShapePath {
                fillColor: "transparent"; strokeColor: Qt.alpha(root.c1, 0.72); strokeWidth: 1.0; capStyle: ShapePath.RoundCap
                startX: 6; startY: 15.5
                PathQuad { x: 38; y: 15.5; controlX: 22; controlY: 20.8 }
                PathMove { x: 17.8; y: 11.2 }
                PathLine { x: 26.2; y: 16.4 }
                PathMove { x: 26.2; y: 11.2 }
                PathLine { x: 17.8; y: 16.4 }
            }
            // Cute skull emblem at center
            Rectangle { x: 19; y: 10.6; width: 6; height: 5.4; radius: 2.7; color: "#f8fafc"; border.width: 0.6; border.color: Qt.darker(root.c0, 1.5) }
            Rectangle { x: 20.2; y: 12.6; width: 1.3; height: 1.3; radius: 0.65; color: Qt.darker(root.c0, 1.65) }
            Rectangle { x: 22.5; y: 12.6; width: 1.3; height: 1.3; radius: 0.65; color: Qt.darker(root.c0, 1.65) }
            PatternAccents { cx: 11.5; cy: 15; spreadW: 6; spreadH: 3 }
        }

        // 8. Beret
        Shape {
            visible: root.tpl === "beret"
            x: 5; y: 9; width: 34; height: 18
            rotation: -11
            transformOrigin: Item.Bottom
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.lighter(root.c1, 1.3); strokeWidth: 0.9
                fillGradient: PatternFill { spanX: 34; spanY: 16 }
                startX: 6; startY: 14.5
                PathCubic { x: 3; y: 8.5; control1X: 2; control1Y: 13.5; control2X: 1.5; control2Y: 10 }
                PathCubic { x: 31; y: 8.5; control1X: 9; control1Y: 2; control2X: 25; control2Y: 2 }
                PathCubic { x: 28; y: 14.5; control1X: 32.5; control1Y: 10; control2X: 32; control2Y: 13.5 }
                PathQuad { x: 6; y: 14.5; controlX: 17; controlY: 16.5 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c2; strokeWidth: 1.6; capStyle: ShapePath.RoundCap
                startX: 17; startY: 3.6; PathLine { x: 18.2; y: 1.0 }
            }
            PatternAccents { cx: 17; cy: 9; spreadW: 14; spreadH: 5 }
        }

        // 9. Top Hat
        Shape {
            visible: root.tpl === "top_hat"
            x: 6; y: 2; width: 32; height: 24
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.lighter(root.c1, 1.35); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: PatternFill { spanX: 32; spanY: 24 }
                startX: 7.5; startY: 4
                PathQuad { x: 24.5; y: 4; controlX: 16; controlY: 2.2 }
                PathLine { x: 23.2; y: 19.5 }
                PathQuad { x: 8.8; y: 19.5; controlX: 16; controlY: 21 }
                PathLine { x: 7.5; y: 4 }
            }
            ShapePath {
                strokeColor: Qt.lighter(root.c1, 1.35); strokeWidth: 0.9
                fillColor: root.c0
                startX: 2; startY: 19.5
                PathQuad { x: 30; y: 19.5; controlX: 16; controlY: 17.5 }
                PathQuad { x: 30; y: 22; controlX: 31.5; controlY: 20.8 }
                PathQuad { x: 2; y: 22; controlX: 16; controlY: 23.8 }
                PathQuad { x: 2; y: 19.5; controlX: 0.5; controlY: 20.8 }
            }
            ShapePath {
                strokeWidth: 0; fillColor: root.c1
                startX: 8.6; startY: 15.8
                PathQuad { x: 23.4; y: 15.8; controlX: 16; controlY: 17.2 }
                PathLine { x: 23.3; y: 18.8 }
                PathQuad { x: 8.7; y: 18.8; controlX: 16; controlY: 20.2 }
                PathLine { x: 8.6; y: 15.8 }
            }
            PatternAccents { cx: 16; cy: 10; spreadW: 9; spreadH: 6 }
        }

        // 10. Scholar Grad Cap
        Shape {
            visible: root.tpl === "grad_cap"
            x: 3; y: 6; width: 38; height: 20
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: Qt.darker(root.c0, 1.15); strokeColor: Qt.lighter(root.c1, 1.25); strokeWidth: 0.8
                startX: 10; startY: 9.5
                PathLine { x: 28; y: 9.5 }
                PathLine { x: 27; y: 17 }
                PathQuad { x: 11; y: 17; controlX: 19; controlY: 19.2 }
                PathLine { x: 10; y: 9.5 }
            }
            ShapePath {
                strokeColor: Qt.lighter(root.c1, 1.35); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: PatternFill { spanX: 38; spanY: 14 }
                startX: 19; startY: 2
                PathLine { x: 37; y: 7.8 }
                PathLine { x: 19; y: 13.6 }
                PathLine { x: 1; y: 7.8 }
                PathLine { x: 19; y: 2 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c2; strokeWidth: 1.6; capStyle: ShapePath.RoundCap
                startX: 19; startY: 7.8
                PathLine { x: 31; y: 10.2 }
                PathLine { x: 32.5; y: 17.5 }
            }
            Rectangle { x: 30.8; y: 16.5; width: 3.4; height: 3.4; radius: 1.7; color: root.c2 }
            PatternAccents { cx: 19; cy: 7.8; spreadW: 11; spreadH: 4 }
        }

        // 11. Captain Hat
        Shape {
            visible: root.tpl === "captain_hat"
            x: 4; y: 6; width: 36; height: 20
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.alpha("#64748b", 0.7); strokeWidth: 0.9
                fillGradient: PatternFill { spanX: 36; spanY: 18 }
                startX: 5; startY: 13.5
                PathCubic { x: 31; y: 13.5; control1X: 9; control1Y: 2; control2X: 27; control2Y: 2 }
                PathLine { x: 29; y: 16 }
                PathLine { x: 7; y: 16 }
                PathLine { x: 5; y: 13.5 }
            }
            ShapePath {
                fillColor: root.c1; strokeColor: root.c2; strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                startX: 6.5; startY: 14.5
                PathLine { x: 29.5; y: 14.5 }
                PathQuad { x: 33; y: 18.2; controlX: 31.5; controlY: 16.5 }
                PathQuad { x: 3; y: 18.2; controlX: 18; controlY: 20.5 }
                PathQuad { x: 6.5; y: 14.5; controlX: 4.5; controlY: 16.5 }
            }
            Rectangle { x: 15.8; y: 7.5; width: 4.4; height: 4.4; radius: 2.2; color: root.c2; border.width: 0.6; border.color: "#ffffff" }
            PatternAccents { cx: 18; cy: 9; spreadW: 12; spreadH: 4 }
        }

        // 12. Leaf Sprout
        Shape {
            visible: root.tpl === "leaf_sprout"
            x: 10; y: 5; width: 24; height: 21
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c1; strokeWidth: 2.0; capStyle: ShapePath.RoundCap
                startX: 12; startY: 20
                PathQuad { x: 12; y: 8; controlX: 10; controlY: 14 }
            }
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.85
                fillGradient: PatternFill { spanX: 14; spanY: 12 }
                startX: 12; startY: 9.5
                PathCubic { x: 2.5; y: 5.5; control1X: 9; control1Y: 4; control2X: 4; control2Y: 3.5 }
                PathCubic { x: 12; y: 9.5; control1X: 4.5; control1Y: 9.5; control2X: 9; control2Y: 11 }
            }
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.85
                fillGradient: PatternFill { spanX: 14; spanY: 12 }
                startX: 12; startY: 9.5
                PathCubic { x: 21.5; y: 4.5; control1X: 15; control1Y: 3.5; control2X: 20; control2Y: 2.5 }
                PathCubic { x: 12; y: 9.5; control1X: 19.5; control1Y: 8.8; control2X: 15; control2Y: 10.5 }
            }
            Rectangle { x: 5.5; y: 5.2; width: 2.2; height: 2.2; radius: 1.1; color: root.c2 }
        }

        // 13. Antenna
        Shape {
            id: antennaShape
            visible: root.tpl === "antenna"
            x: 6; y: 5; width: 32; height: 21
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            readonly property real bob: root.motionEnabled ? Math.sin(root.shimmer * Math.PI * 4) * 1.4 : 0
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c0; strokeWidth: 1.7; capStyle: ShapePath.RoundCap
                startX: 12; startY: 20
                PathQuad { x: 6 + antennaShape.bob * 0.4; y: 6.5; controlX: 8; controlY: 12 }
                PathMove { x: 20; y: 20 }
                PathQuad { x: 26 - antennaShape.bob * 0.4; y: 6.5; controlX: 24; controlY: 12 }
            }
            Rectangle { x: 3.2 + antennaShape.bob * 0.4; y: 3.5; width: 5.6; height: 5.6; radius: 2.8; color: root.c2; border.width: 0.8; border.color: root.c1 }
            Rectangle { x: 23.2 - antennaShape.bob * 0.4; y: 3.5; width: 5.6; height: 5.6; radius: 2.8; color: root.c2; border.width: 0.8; border.color: root.c1 }
        }
    }

    // ==================== BROW / BAND ANCHORED ACCESSORIES ====================
    Item {
        id: browHost
        visible: root.activeVisual && ["tiara", "headband", "beanie", "cap", "flower_crown", "cat_ears", "bunny_ears", "horns"].includes(root.tpl)
        readonly property real bw: root.anchor.brow.width
        x: root.browPt.x - width * 0.5
        y: root.browPt.y - height * 0.65 + root.tierFloatY * 0.6
        width: bw + 12
        height: 26
        transformOrigin: Item.Bottom
        scale: root.anchor.brow.scale * root.itemScale * root.tierScaleBoost
        rotation: root.tierSwayDeg * 0.65

        // 2. Tiara (perched on forehead band cleanly clear of spouts and dorsal fins)
        Shape {
            visible: root.tpl === "tiara"
            x: (browHost.width - 32) * 0.5; y: 3; width: 32; height: 16
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c0; strokeWidth: 2.0; capStyle: ShapePath.RoundCap; joinStyle: ShapePath.RoundJoin
                startX: 4; startY: 14
                PathQuad { x: 16; y: 4.5; controlX: 9; controlY: 12 }
                PathQuad { x: 28; y: 14; controlX: 23; controlY: 12 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c1; strokeWidth: 1.3; capStyle: ShapePath.RoundCap
                startX: 3; startY: 14
                PathQuad { x: 29; y: 14; controlX: 16; controlY: 11 }
            }
            ShapePath {
                strokeWidth: 0.7; strokeColor: "#ffffff"; fillColor: root.c2
                startX: 16; startY: 6.2
                PathLine { x: 18.4; y: 9.5 }
                PathLine { x: 16; y: 12.2 }
                PathLine { x: 13.6; y: 9.5 }
                PathLine { x: 16; y: 6.2 }
            }
            Rectangle { x: 14.5; y: 2.2; width: 3; height: 3; radius: 1.5; color: root.c1 }
            Rectangle { x: 8.5; y: 7.6; width: 2.6; height: 2.6; radius: 1.3; color: root.c2 }
            Rectangle { x: 20.9; y: 7.6; width: 2.6; height: 2.6; radius: 1.3; color: root.c2 }
        }

        // 14. Headband
        Shape {
            visible: root.tpl === "headband"
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c0; strokeWidth: 4.4; capStyle: ShapePath.RoundCap
                startX: 5; startY: 18
                PathCubic { x: browHost.width - 5; y: 18; control1X: browHost.width * 0.30; control1Y: 11; control2X: browHost.width * 0.70; control2Y: 11 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c1; strokeWidth: 1.4; capStyle: ShapePath.RoundCap
                startX: 8; startY: 16.6
                PathCubic { x: browHost.width - 8; y: 16.6; control1X: browHost.width * 0.32; control1Y: 11.4; control2X: browHost.width * 0.68; control2Y: 11.4 }
            }
            ShapePath {
                fillColor: root.c1; strokeColor: root.c2; strokeWidth: 0.7
                startX: browHost.width - 6; startY: 16
                PathLine { x: browHost.width; y: 12.5 }
                PathLine { x: browHost.width - 1.5; y: 18.8 }
                PathLine { x: browHost.width - 6; y: 16 }
            }
            PatternAccents { cx: browHost.width * 0.5; cy: 13.5; spreadW: browHost.bw * 0.45; spreadH: 2.5 }
        }

        // 15. Beanie
        Shape {
            visible: root.tpl === "beanie"
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.9
                fillGradient: PatternFill { spanX: browHost.width; spanY: 22 }
                startX: 5; startY: 19
                PathCubic { x: browHost.width - 5; y: 19; control1X: 8; control1Y: 3; control2X: browHost.width - 8; control2Y: 3 }
                PathQuad { x: 5; y: 19; controlX: browHost.width * 0.5; controlY: 21 }
            }
            ShapePath {
                strokeColor: Qt.darker(root.c1, 1.25); strokeWidth: 0.8; fillColor: root.c1
                startX: 4; startY: 17.5
                PathQuad { x: browHost.width - 4; y: 17.5; controlX: browHost.width * 0.5; controlY: 15.2 }
                PathQuad { x: browHost.width - 4; y: 21.8; controlX: browHost.width - 2.5; controlY: 19.6 }
                PathQuad { x: 4; y: 21.8; controlX: browHost.width * 0.5; controlY: 23.6 }
                PathQuad { x: 4; y: 17.5; controlX: 2.5; controlY: 19.6 }
            }
            Rectangle { x: browHost.width * 0.5 - 3.2; y: 1.5; width: 6.4; height: 6.4; radius: 3.2; color: root.c2; border.width: 0.6; border.color: "#ffffff" }
            PatternAccents { cx: browHost.width * 0.5; cy: 12; spreadW: browHost.bw * 0.5; spreadH: 5 }
        }

        // 16. Baseball Cap
        Shape {
            visible: root.tpl === "cap"
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.9
                fillGradient: PatternFill { spanX: browHost.width; spanY: 20 }
                startX: 6; startY: 18
                PathCubic { x: browHost.width - 6; y: 18; control1X: 9; control1Y: 4.5; control2X: browHost.width - 9; control2Y: 4.5 }
                PathQuad { x: 6; y: 18; controlX: browHost.width * 0.5; controlY: 19.8 }
            }
            // Visor bill extending forward-left
            ShapePath {
                strokeColor: Qt.darker(root.c1, 1.35); strokeWidth: 0.9; fillColor: root.c1
                startX: 5.5; startY: 17.5
                PathQuad { x: browHost.width - 11; y: 17.8; controlX: browHost.width * 0.42; controlY: 15.5 }
                PathCubic { x: 1.5; y: 20.5; control1X: browHost.width * 0.35; control1Y: 22.8; control2X: 5; control2Y: 22.5 }
                PathQuad { x: 5.5; y: 17.5; controlX: 2; controlY: 19 }
            }
            Rectangle { x: browHost.width * 0.5 - 1.6; y: 5.5; width: 3.2; height: 3.2; radius: 1.6; color: root.c2 }
            PatternAccents { cx: browHost.width * 0.5; cy: 12.5; spreadW: browHost.bw * 0.45; spreadH: 4 }
        }

        // 17. Flower Crown
        Item {
            visible: root.tpl === "flower_crown"
            anchors.fill: parent
            Shape {
                anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    fillColor: "transparent"; strokeColor: "#22c55e"; strokeWidth: 2.4; capStyle: ShapePath.RoundCap
                    startX: 5; startY: 18
                    PathCubic { x: browHost.width - 5; y: 18; control1X: browHost.width * 0.3; control1Y: 11.5; control2X: browHost.width * 0.7; control2Y: 11.5 }
                }
            }
            Repeater {
                model: 5
                Item {
                    id: crownFlower
                    required property int index
                    readonly property real t: index / 4.0
                    readonly property color petalCol: index % 2 === 0 ? root.c0 : root.c1
                    x: 7 + t * (browHost.width - 14) - 4.5
                    y: 13.5 + Math.pow(t - 0.5, 2) * 14 - 4.5
                    width: 9; height: 9
                    Repeater {
                        model: 5
                        Rectangle {
                            required property int index
                            readonly property real a: index * Math.PI * 2 / 5
                            x: 3.0 + Math.cos(a) * 2.1; y: 3.0 + Math.sin(a) * 2.1
                            width: 3.1; height: 3.1; radius: 1.55
                            color: crownFlower.petalCol
                        }
                    }
                    Rectangle { x: 3.2; y: 3.2; width: 2.6; height: 2.6; radius: 1.3; color: root.c2 }
                }
            }
        }

        // 18. Cat Ears
        Shape {
            visible: root.tpl === "cat_ears"
            x: -2; y: -3; width: browHost.width + 4; height: 28
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 1.0; joinStyle: ShapePath.RoundJoin
                fillGradient: PatternFill { spanX: browHost.width + 4; spanY: 22 }
                startX: 4; startY: 22
                PathLine { x: 8.5; y: 2.5 }
                PathLine { x: 19.5; y: 16.5 }
                PathQuad { x: 4; y: 22; controlX: 11.5; controlY: 20 }
                PathMove { x: browHost.width; y: 22 }
                PathLine { x: browHost.width - 4.5; y: 2.5 }
                PathLine { x: browHost.width - 15.5; y: 16.5 }
                PathQuad { x: browHost.width; y: 22; controlX: browHost.width - 7.5; controlY: 20 }
            }
            ShapePath {
                strokeWidth: 0; fillColor: root.c1
                startX: 7.4; startY: 18.8
                PathLine { x: 9.8; y: 7.0 }
                PathLine { x: 16.4; y: 15.8 }
                PathLine { x: 7.4; y: 18.8 }
                PathMove { x: browHost.width - 3.4; y: 18.8 }
                PathLine { x: browHost.width - 5.8; y: 7.0 }
                PathLine { x: browHost.width - 12.4; y: 15.8 }
                PathLine { x: browHost.width - 3.4; y: 18.8 }
            }
        }

        // 19. Bunny Ears
        Shape {
            visible: root.tpl === "bunny_ears"
            x: 0; y: -6; width: browHost.width; height: 32
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.3); strokeWidth: 0.9
                fillGradient: PatternFill { spanX: browHost.width; spanY: 28 }
                // Left upright ear
                startX: 10; startY: 25
                PathCubic { x: 11; y: 3; control1X: 5.5; control1Y: 15; control2X: 6.5; control2Y: 4 }
                PathCubic { x: 17.5; y: 23; control1X: 16; control1Y: 3; control2X: 19; control2Y: 14 }
                PathQuad { x: 10; y: 25; controlX: 13.5; controlY: 24.5 }
                // Right slightly tilted ear
                PathMove { x: browHost.width - 10; y: 25 }
                PathCubic { x: browHost.width - 7; y: 5; control1X: browHost.width - 4; control1Y: 16; control2X: browHost.width - 3; control2Y: 7 }
                PathCubic { x: browHost.width - 17.5; y: 23; control1X: browHost.width - 13; control1Y: 3; control2X: browHost.width - 18.5; control2Y: 14 }
                PathQuad { x: browHost.width - 10; y: 25; controlX: browHost.width - 13.5; controlY: 24.5 }
            }
            ShapePath {
                strokeWidth: 0; fillColor: root.c1
                startX: 11.8; startY: 21.5
                PathCubic { x: 11.6; y: 7.5; control1X: 9; control1Y: 15; control2X: 9.2; control2Y: 8.5 }
                PathCubic { x: 15.2; y: 20.5; control1X: 14.5; control1Y: 7.5; control2X: 16; control2Y: 15 }
                PathMove { x: browHost.width - 11.8; y: 21.5 }
                PathCubic { x: browHost.width - 9.2; y: 9; control1X: browHost.width - 8; control1Y: 16; control2X: browHost.width - 7.5; control2Y: 10.5 }
                PathCubic { x: browHost.width - 15.2; y: 20.5; control1X: browHost.width - 12.2; control1Y: 8; control2X: browHost.width - 15.8; control2Y: 15 }
            }
        }

        // 20. Horns
        Shape {
            visible: root.tpl === "horns"
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c1, 1.35); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                fillGradient: PatternFill { spanX: browHost.width; spanY: 18 }
                startX: 7; startY: 19.5
                PathCubic { x: 5; y: 4.5; control1X: 3.5; control1Y: 14; control2X: 2.5; control2Y: 8 }
                PathCubic { x: 16.5; y: 15.5; control1X: 9; control1Y: 7; control2X: 13; control2Y: 12 }
                PathQuad { x: 7; y: 19.5; controlX: 11.5; controlY: 18 }
                PathMove { x: browHost.width - 7; y: 19.5 }
                PathCubic { x: browHost.width - 5; y: 4.5; control1X: browHost.width - 3.5; control1Y: 14; control2X: browHost.width - 2.5; control2Y: 8 }
                PathCubic { x: browHost.width - 16.5; y: 15.5; control1X: browHost.width - 9; control1Y: 7; control2X: browHost.width - 13; control2Y: 12 }
                PathQuad { x: browHost.width - 7; y: 19.5; controlX: browHost.width - 11.5; controlY: 18 }
            }
        }
    }

    // ==================== 21. HALO ====================
    Item {
        visible: root.activeVisual && root.tpl === "halo"
        readonly property real floatDy: root.motionEnabled ? Math.sin(root.shimmer * Math.PI * 2) * 1.4 : 0
        x: root.haloPt.x - width * 0.5
        y: root.haloPt.y - height * 0.5 + floatDy
        width: 36; height: 12
        scale: root.anchor.halo.scale * root.itemScale
        Shape {
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: root.effectsEnabled ? Qt.alpha(root.c1, 0.42) : "transparent"; strokeWidth: 4.4
                startX: 3; startY: 6
                PathArc { x: 33; y: 6; radiusX: 15; radiusY: 4.2 }
                PathArc { x: 3; y: 6; radiusX: 15; radiusY: 4.2 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c0; strokeWidth: 2.2
                startX: 3; startY: 6
                PathArc { x: 33; y: 6; radiusX: 15; radiusY: 4.2 }
                PathArc { x: 3; y: 6; radiusX: 15; radiusY: 4.2 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: "#ffffff"; strokeWidth: 0.75
                startX: 6; startY: 4.4
                PathQuad { x: 18; y: 2.3; controlX: 11; controlY: 2.4 }
            }
        }
    }

    // ==================== 22. HEADPHONES ====================
    Item {
        id: headphonesHost
        visible: root.activeVisual && root.tpl === "headphones"
        anchors.fill: parent
        readonly property real archTopY: Math.min(root.crownPt.y - 5.5, root.earLeftPt.y - 24)
        readonly property real lx: root.earLeftPt.x
        readonly property real ly: root.earLeftPt.y
        readonly property real rx: root.earRightPt.x
        readonly property real ry: root.earRightPt.y
        Shape {
            anchors.fill: parent; antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c0; strokeWidth: 3.0; capStyle: ShapePath.RoundCap
                startX: headphonesHost.lx; startY: headphonesHost.ly
                PathCubic {
                    x: headphonesHost.rx; y: headphonesHost.ry
                    control1X: headphonesHost.lx - 1; control1Y: headphonesHost.archTopY
                    control2X: headphonesHost.rx + 1; control2Y: headphonesHost.archTopY
                }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: Qt.alpha("#ffffff", 0.55); strokeWidth: 1.0; capStyle: ShapePath.RoundCap
                startX: (headphonesHost.lx + headphonesHost.rx) * 0.34; startY: headphonesHost.archTopY + 3.2
                PathQuad { x: (headphonesHost.lx + headphonesHost.rx) * 0.66; y: headphonesHost.archTopY + 3.2; controlX: (headphonesHost.lx + headphonesHost.rx) * 0.5; controlY: headphonesHost.archTopY + 1.2 }
            }
        }
        Repeater {
            model: 2
            Rectangle {
                required property int index
                readonly property real cx: index === 0 ? headphonesHost.lx : headphonesHost.rx
                readonly property real cy: index === 0 ? headphonesHost.ly : headphonesHost.ry
                x: cx - width * 0.5; y: cy - height * 0.5
                width: 9.5 * root.itemScale; height: 13.5 * root.itemScale; radius: 4.8
                color: root.c1; border.width: 1.2; border.color: root.c0
                Rectangle {
                    anchors.centerIn: parent
                    width: parent.width * 0.55; height: parent.height * 0.58; radius: width * 0.5
                    color: root.c2
                }
            }
        }
    }

    // ==================== 23 & 24. TEMPLE HAIRCLIP & BOW ====================
    Item {
        visible: root.activeVisual && (root.tpl === "hairclip" || root.tpl === "bow")
        x: root.clipPt.x - width * 0.5
        y: root.clipPt.y - height * 0.5
        width: 20; height: 16
        rotation: root.anchor.clip.rot
        scale: root.itemScale
        Shape {
            visible: root.tpl === "hairclip"
            x: 3; y: 1; width: 14; height: 14
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillGradient: PatternFill { spanX: 14; spanY: 14 }
                strokeColor: Qt.darker(root.c2, 1.15); strokeWidth: 0.85; joinStyle: ShapePath.RoundJoin
                startX: 7; startY: 0.5
                PathLine { x: 9; y: 4.8 }
                PathLine { x: 13.5; y: 5.4 }
                PathLine { x: 10.1; y: 8.5 }
                PathLine { x: 11; y: 13 }
                PathLine { x: 7; y: 10.7 }
                PathLine { x: 3; y: 13 }
                PathLine { x: 3.9; y: 8.5 }
                PathLine { x: 0.5; y: 5.4 }
                PathLine { x: 5; y: 4.8 }
                PathLine { x: 7; y: 0.5 }
            }
            Rectangle { x: 5.7; y: 5.7; width: 2.6; height: 2.6; radius: 1.3; color: root.c2 }
        }
        Shape {
            visible: root.tpl === "bow"
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.85; joinStyle: ShapePath.RoundJoin
                fillGradient: PatternFill { spanX: 20; spanY: 16 }
                // Left loop
                startX: 10; startY: 8
                PathCubic { x: 10; y: 8; control1X: 1; control1Y: 1; control2X: 1; control2Y: 15 }
                // Right loop
                PathCubic { x: 10; y: 8; control1X: 19; control1Y: 1; control2X: 19; control2Y: 15 }
            }
            ShapePath {
                fillColor: root.c1; strokeColor: Qt.darker(root.c0, 1.3); strokeWidth: 0.7
                startX: 8.5; startY: 9.5; PathLine { x: 6.2; y: 15.2 }
PathLine { x: 9.4; y: 13.6 }
PathLine { x: 10; y: 9.5 }
                PathMove { x: 11.5; y: 9.5 }
PathLine { x: 13.8; y: 15.2 }
PathLine { x: 10.6; y: 13.6 }
PathLine { x: 10; y: 9.5 }
            }
            Rectangle { x: 7.5; y: 5.5; width: 5; height: 5; radius: 2.5; color: root.c2; border.width: 0.7; border.color: Qt.darker(root.c0, 1.3) }
            PatternAccents { cx: 5.2; cy: 8; spreadW: 3.5; spreadH: 3.5 }
        }
    }

    // ==================== FACE-PLANE ACCESSORIES (25..30) ====================
    Item {
        id: faceHost
        visible: root.activeVisual && root.isFaceItem
        anchors.fill: parent
        transformOrigin: Item.Center
        scale: root.itemScale * (1.0 + (root.tierScaleBoost - 1.0) * 0.55)

        // 25. Glasses (clear cute round frames)
        Shape {
            visible: root.tpl === "glasses"
            x: 13; y: root.eyeY - 8; width: 50; height: 16
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: Qt.alpha(root.c1, 0.24); strokeColor: Qt.alpha("#ffffff", 0.52); strokeWidth: 2.6
                startX: 5; startY: 8
                PathArc { x: 19; y: 8; radiusX: 7; radiusY: 6.2 }
                PathArc { x: 5; y: 8; radiusX: 7; radiusY: 6.2 }
            }
            ShapePath {
                fillColor: Qt.alpha(root.c1, 0.24); strokeColor: Qt.alpha("#ffffff", 0.52); strokeWidth: 2.6
                startX: 31; startY: 8
                PathArc { x: 45; y: 8; radiusX: 7; radiusY: 6.2 }
                PathArc { x: 31; y: 8; radiusX: 7; radiusY: 6.2 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c0; strokeWidth: 1.75
                startX: 5; startY: 8
                PathArc { x: 19; y: 8; radiusX: 7; radiusY: 6.2 }
                PathArc { x: 5; y: 8; radiusX: 7; radiusY: 6.2 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c0; strokeWidth: 1.75
                startX: 31; startY: 8
                PathArc { x: 45; y: 8; radiusX: 7; radiusY: 6.2 }
                PathArc { x: 31; y: 8; radiusX: 7; radiusY: 6.2 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c0; strokeWidth: 1.65; capStyle: ShapePath.RoundCap
                startX: 19; startY: 7.5; PathQuad { x: 31; y: 7.5; controlX: 25; controlY: 5.8 }
                PathMove { x: 1; y: 6.8 }
PathLine { x: 5.2; y: 7.5 }
                PathMove { x: 44.8; y: 7.5 }
PathLine { x: 49; y: 6.8 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: Qt.alpha("#ffffff", 0.78); strokeWidth: 0.95; capStyle: ShapePath.RoundCap
                startX: 8; startY: 5.2; PathLine { x: 11; y: 4.2 }
                PathMove { x: 34; y: 5.2 }
PathLine { x: 37; y: 4.2 }
            }
        }

        // 26. Sunglasses
        Shape {
            visible: root.tpl === "sunglasses"
            x: 14; y: root.eyeY - 8; width: 48; height: 16
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillGradient: PatternFill { spanX: 48; spanY: 16 }
                strokeColor: root.c1; strokeWidth: 1.2
                startX: 3; startY: 4.5
                PathCubic { x: 19.5; y: 4.5; control1X: 5; control1Y: 2.2; control2X: 17.5; control2Y: 2.2 }
                PathCubic { x: 3; y: 4.5; control1X: 19.5; control1Y: 14; control2X: 3; control2Y: 14 }
            }
            ShapePath {
                fillGradient: PatternFill { spanX: 48; spanY: 16 }
                strokeColor: root.c1; strokeWidth: 1.2
                startX: 28.5; startY: 4.5
                PathCubic { x: 45; y: 4.5; control1X: 30.5; control1Y: 2.2; control2X: 43; control2Y: 2.2 }
                PathCubic { x: 28.5; y: 4.5; control1X: 45; control1Y: 14; control2X: 28.5; control2Y: 14 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c1; strokeWidth: 1.5; capStyle: ShapePath.RoundCap
                startX: 19.5; startY: 5.2; PathLine { x: 28.5; y: 5.2 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: Qt.alpha("#ffffff", 0.65); strokeWidth: 1.0; capStyle: ShapePath.RoundCap
                startX: 6.5; startY: 6.0; PathLine { x: 10.5; y: 4.6 }
                PathMove { x: 32; y: 6.0 }
PathLine { x: 36; y: 4.6 }
            }
        }

        // 27. Monocle (over right eye with dangling chain)
        Shape {
            visible: root.tpl === "monocle"
            x: root.eyeRightX - 10; y: root.eyeY - 9; width: 22; height: 28
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: Qt.alpha(root.c1, 0.22); strokeColor: root.c0; strokeWidth: 1.65
                startX: 2.5; startY: 9
                PathArc { x: 17.5; y: 9; radiusX: 7.5; radiusY: 7.5 }
                PathArc { x: 2.5; y: 9; radiusX: 7.5; radiusY: 7.5 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c2; strokeWidth: 1.0; strokeStyle: ShapePath.DashLine; dashPattern: [1.4, 2.4]
                startX: 17.5; startY: 10
                PathCubic { x: 14; y: 26; control1X: 21; control1Y: 15; control2X: 19; control2Y: 23 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: Qt.alpha("#ffffff", 0.78); strokeWidth: 0.9; capStyle: ShapePath.RoundCap
                startX: 5.5; startY: 5.5; PathLine { x: 8.5; y: 4.2 }
            }
        }

        // 28. Goggles
        Shape {
            visible: root.tpl === "goggles"
            x: 11; y: root.eyeY - 9; width: 54; height: 18
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: root.c0; strokeColor: Qt.darker(root.c0, 1.35); strokeWidth: 0.9; joinStyle: ShapePath.RoundJoin
                startX: 4; startY: 6
                PathLine { x: 50; y: 6 }
PathLine { x: 50; y: 12 }
PathLine { x: 4; y: 12 }
PathLine { x: 4; y: 6 }
            }
            ShapePath {
                fillColor: Qt.alpha(root.c2, 0.55); strokeColor: root.c1; strokeWidth: 1.7
                startX: 6; startY: 9
                PathArc { x: 22; y: 9; radiusX: 8; radiusY: 6.8 }
                PathArc { x: 6; y: 9; radiusX: 8; radiusY: 6.8 }
            }
            ShapePath {
                fillColor: Qt.alpha(root.c2, 0.55); strokeColor: root.c1; strokeWidth: 1.7
                startX: 32; startY: 9
                PathArc { x: 48; y: 9; radiusX: 8; radiusY: 6.8 }
                PathArc { x: 32; y: 9; radiusX: 8; radiusY: 6.8 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: Qt.alpha("#ffffff", 0.8); strokeWidth: 1.1; capStyle: ShapePath.RoundCap
                startX: 9.5; startY: 5.6; PathLine { x: 13.5; y: 4.5 }
                PathMove { x: 35.5; y: 5.6 }
PathLine { x: 39.5; y: 4.5 }
            }
        }

        // 29. Star Glasses
        Shape {
            visible: root.tpl === "star_glasses"
            x: 12; y: root.eyeY - 10; width: 52; height: 20
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            // Left star lens
            ShapePath {
                fillColor: Qt.alpha(root.c0, 0.84); strokeColor: root.c1; strokeWidth: 1.2; joinStyle: ShapePath.RoundJoin
                startX: 13; startY: 1.5
                PathLine { x: 15.6; y: 6.8 }
PathLine { x: 21.5; y: 7.5 }
PathLine { x: 17.2; y: 11.4 }
                PathLine { x: 18.4; y: 17.2 }
PathLine { x: 13; y: 14.3 }
PathLine { x: 7.6; y: 17.2 }
                PathLine { x: 8.8; y: 11.4 }
PathLine { x: 4.5; y: 7.5 }
PathLine { x: 10.4; y: 6.8 }
PathLine { x: 13; y: 1.5 }
            }
            // Right star lens
            ShapePath {
                fillColor: Qt.alpha(root.c0, 0.84); strokeColor: root.c1; strokeWidth: 1.2; joinStyle: ShapePath.RoundJoin
                startX: 39; startY: 1.5
                PathLine { x: 41.6; y: 6.8 }
PathLine { x: 47.5; y: 7.5 }
PathLine { x: 43.2; y: 11.4 }
                PathLine { x: 44.4; y: 17.2 }
PathLine { x: 39; y: 14.3 }
PathLine { x: 33.6; y: 17.2 }
                PathLine { x: 34.8; y: 11.4 }
PathLine { x: 30.5; y: 7.5 }
PathLine { x: 36.4; y: 6.8 }
PathLine { x: 39; y: 1.5 }
            }
            ShapePath {
                fillColor: "transparent"; strokeColor: root.c2; strokeWidth: 1.5; capStyle: ShapePath.RoundCap
                startX: 20.5; startY: 8.5; PathLine { x: 31.5; y: 8.5 }
            }
        }

        // 30. Mask (supports sleep eye mask, lower cloth face mask, or domino masquerade)
        Item {
            id: maskHost
            visible: root.tpl === "mask"
            anchors.fill: parent
            readonly property string lowerId: String(root.itemId).toLowerCase()
            readonly property bool isSleepMask: lowerId.indexOf("sleep") >= 0
            readonly property bool isLowerMask: lowerId.indexOf("surgical") >= 0 || lowerId.indexOf("cloth") >= 0 || lowerId.indexOf("medical") >= 0 || lowerId.indexOf("ninja") >= 0 || lowerId.indexOf("kawaii") >= 0 || lowerId.indexOf("bear") >= 0
            // Domino masquerade eye mask with cutouts
            Shape {
                visible: !maskHost.isSleepMask && !maskHost.isLowerMask
                x: 13; y: root.eyeY - 10; width: 50; height: 20
                antialiasing: true; preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    fillGradient: PatternFill { spanX: 50; spanY: 18 }
                    strokeColor: root.c2; strokeWidth: 1.1; joinStyle: ShapePath.RoundJoin
                    startX: 2; startY: 8
                    PathCubic { x: 25; y: 5.5; control1X: 8; control1Y: 1.5; control2X: 19; control2Y: 3 }
                    PathCubic { x: 48; y: 8; control1X: 31; control1Y: 3; control2X: 42; control2Y: 1.5 }
                    PathCubic { x: 25; y: 12.5; control1X: 46; control1Y: 17; control2X: 33; control2Y: 16.5 }
                    PathCubic { x: 2; y: 8; control1X: 17; control1Y: 16.5; control2X: 4; control2Y: 17 }
                }
                ShapePath {
                    fillColor: Qt.alpha("#0f172a", 0.35); strokeColor: root.c1; strokeWidth: 0.9
                    startX: 7; startY: 9.5; PathArc { x: 18; y: 9.5; radiusX: 5.5; radiusY: 4.2 }
PathArc { x: 7; y: 9.5; radiusX: 5.5; radiusY: 4.2 }
                }
                ShapePath {
                    fillColor: Qt.alpha("#0f172a", 0.35); strokeColor: root.c1; strokeWidth: 0.9
                    startX: 32; startY: 9.5; PathArc { x: 43; y: 9.5; radiusX: 5.5; radiusY: 4.2 }
PathArc { x: 32; y: 9.5; radiusX: 5.5; radiusY: 4.2 }
                }
                Rectangle { x: 23.2; y: 4.8; width: 3.6; height: 3.6; radius: 1.8; color: root.c2 }
            }
            // Cozy sleep eye-mask
            Shape {
                visible: maskHost.isSleepMask
                x: 13; y: root.eyeY - 9; width: 50; height: 18
                antialiasing: true; preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    fillGradient: PatternFill { spanX: 50; spanY: 18 }
                    strokeColor: root.c1; strokeWidth: 1.1
                    startX: 3; startY: 9
                    PathCubic { x: 47; y: 9; control1X: 10; control1Y: 1; control2X: 40; control2Y: 1 }
                    PathCubic { x: 25; y: 12.5; control1X: 46; control1Y: 16; control2X: 32; control2Y: 15 }
                    PathCubic { x: 3; y: 9; control1X: 18; control1Y: 15; control2X: 4; control2Y: 16 }
                }
                ShapePath {
                    fillColor: "transparent"; strokeColor: root.c2; strokeWidth: 1.2; capStyle: ShapePath.RoundCap
                    startX: 9; startY: 9; PathQuad { x: 18; y: 9; controlX: 13.5; controlY: 12 }
                    PathMove { x: 32; y: 9 }
PathQuad { x: 41; y: 9; controlX: 36.5; controlY: 12 }
                }
            }
            // Kawaii lower-face mask
            Shape {
                visible: maskHost.isLowerMask
                x: 20; y: root.mouthY - 6; width: 36; height: 16
                antialiasing: true; preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    fillColor: "transparent"; strokeColor: root.c1; strokeWidth: 1.0
                    startX: 0; startY: 3; PathLine { x: 6; y: 4.5 }
                    PathMove { x: 36; y: 3 }
PathLine { x: 30; y: 4.5 }
                }
                ShapePath {
                    fillGradient: PatternFill { spanX: 36; spanY: 16 }
                    strokeColor: root.c1; strokeWidth: 1.0; joinStyle: ShapePath.RoundJoin
                    startX: 5; startY: 3.5
                    PathQuad { x: 18; y: 1.5; controlX: 11; controlY: 1.5 }
                    PathQuad { x: 31; y: 3.5; controlX: 25; controlY: 1.5 }
                    PathCubic { x: 18; y: 14.5; control1X: 30; control1Y: 11; control2X: 24; control2Y: 14.5 }
                    PathCubic { x: 5; y: 3.5; control1X: 12; control1Y: 14.5; control2X: 6; control2Y: 11 }
                }
                PatternAccents { cx: 18; cy: 8.5; spreadW: 10; spreadH: 4 }
            }
        }
    }

    // ==================== TIER 4+ THINKING RESONANCE / TIER 5+ CREST HALO ====================
    Shape {
        id: accTierHalo
        objectName: "wardrobeAccessoryTierHalo"
        visible: root.activeVisual && root.effectsEnabled && !root.powerSaver && !root.isFaceItem
            && (root.tierRank >= 5 || (root.tierRank >= 4 && root.thinkingBlend > 0.02))
        readonly property real haloPulse: root.motionEnabled ? (0.5 + 0.5 * Math.sin((root.shimmer + root.orbitPhase) * Math.PI * 2)) : 0.7
        x: root.crownPt.x - width * 0.5
        y: root.crownPt.y - 16 + root.tierFloatY - height * 0.5
        width: root.tierRank >= 6 ? 46 : 36
        height: root.tierRank >= 6 ? 16 : 12
        opacity: (root.tierRank >= 5 ? (0.34 + 0.30 * haloPulse) : (root.thinkingBlend * 0.65))
            * (1.0 + root.hoverAmount * 0.25 + root.tapPulse * 0.35)
        antialiasing: true
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            fillColor: "transparent"
            strokeColor: root.tierAccentColor
            strokeWidth: root.tierRank >= 6 ? 1.5 : 1.1
            startX: 2; startY: accTierHalo.height * 0.5
            PathArc { x: accTierHalo.width - 2; y: accTierHalo.height * 0.5; radiusX: (accTierHalo.width - 4) * 0.5; radiusY: (accTierHalo.height - 2) * 0.5 }
            PathArc { x: 2; y: accTierHalo.height * 0.5; radiusX: (accTierHalo.width - 4) * 0.5; radiusY: (accTierHalo.height - 2) * 0.5 }
        }
    }

    // ==================== TIER-SCALED SPARKLE GLEAMS & ESSENCE MOTES ====================
    // Tier 1 (Common): 0 gleams (clean skin variant only)
    // Tier 2 (Uncommon): 2 hover-reactive gleams
    // Tier 3 (Rare): 3 drifting essence motes
    // Tier 4-5 (Epic/Legendary): 4-5 resonance motes; Tier 6 (Mythic): 5 prismatic star runes
    Repeater {
        model: (root.activeVisual && root.tierRank >= 2 && root.effectsEnabled)
            ? (root.powerSaver ? Math.min(2, root.tierRank) : (root.tierRank >= 6 ? 5 : root.tierRank >= 4 ? 4 : root.tierRank >= 3 ? 3 : 2))
            : 0
        Shape {
            id: sparkleGleam
            required property int index
            readonly property real ang: (root.tierRank >= 3 && root.motionEnabled)
                ? ((root.orbitPhase * 2.0 + index / Math.max(1, root.tierRank >= 4 ? 4 : 3)) * Math.PI * 2)
                : (index * 2.1)
            readonly property var pt: root.isFaceItem
                ? ({ x: 18 + (index % 3) * 20, y: root.eyeY - 10 + (index % 2) * 14 })
                : (root.tpl === "hairclip" || root.tpl === "bow"
                    ? ({ x: root.clipPt.x - 6 + (index % 3) * 6 + (root.tierRank >= 3 ? Math.cos(ang) * 4 : 0),
                         y: root.clipPt.y - 6 + (index % 2) * 8 + (root.tierRank >= 3 ? Math.sin(ang) * 3 : 0) })
                    : ({ x: root.crownPt.x + (root.tierRank >= 3 ? Math.cos(ang) * (16 + (root.tierRank >= 6 ? 5 : 0)) : (-12 + index * 24)),
                         y: root.crownPt.y - 14 + root.tierFloatY + (root.tierRank >= 3 ? Math.sin(ang) * 6 : (index % 2) * 6) }))
            readonly property real pulse: root.motionEnabled ? (0.45 + 0.55 * Math.sin(root.shimmer * Math.PI * 4 + index * 2.1)) : 0.85
            x: pt.x - width * 0.5; y: pt.y - height * 0.5
            width: root.tierRank >= 6 ? 8.5 : (root.tierRank >= 5 ? 7.8 : 7.0)
            height: width
            opacity: Math.min(1.0, pulse * (root.tierRank === 2 ? (0.58 + root.hoverAmount * 0.35 + root.tapPulse * 0.42) : (0.78 + root.hoverAmount * 0.22 + root.tapPulse * 0.28)))
            scale: 0.65 + pulse * 0.45 + root.tapPulse * 0.22
            rotation: root.tierRank >= 6 && root.motionEnabled ? (root.orbitPhase * 360 * (index % 2 === 0 ? 1 : -1)) : 0
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillColor: sparkleGleam.index % 2 === 0 ? "#fffbeb" : root.tierAccentColor
                startX: sparkleGleam.width * 0.5; startY: 0.4
                PathLine { x: sparkleGleam.width * 0.61; y: sparkleGleam.height * 0.39 }
                PathLine { x: sparkleGleam.width - 0.4; y: sparkleGleam.height * 0.5 }
                PathLine { x: sparkleGleam.width * 0.61; y: sparkleGleam.height * 0.61 }
                PathLine { x: sparkleGleam.width * 0.5; y: sparkleGleam.height - 0.4 }
                PathLine { x: sparkleGleam.width * 0.39; y: sparkleGleam.height * 0.61 }
                PathLine { x: 0.4; y: sparkleGleam.height * 0.5 }
                PathLine { x: sparkleGleam.width * 0.39; y: sparkleGleam.height * 0.39 }
                PathLine { x: sparkleGleam.width * 0.5; y: 0.4 }
            }
        }
    }
}
