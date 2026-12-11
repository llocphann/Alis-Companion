pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes
import "WardrobeAnchors.js" as Anchors
import "WardrobeCatalog.js" as Catalog

// Parametric aura renderer supporting 24 particle shapes x 8 continuous motions,
// back/front depth splitting, glow halo, and Power Saver particle scaling.
Item {
    id: root
    required property var body
    property string itemId: "none"
    property var visualOverride: null
    property string renderLayer: "back" // "back" | "front"

    readonly property var catalogItem: Catalog.byId(itemId)
    readonly property string itemTier: catalogItem ? String(catalogItem.tier || "common") : "common"
    readonly property int tierRank: Math.max(1, Catalog.tierRank(itemTier) || 1)
    readonly property var visual: visualOverride ? visualOverride : Anchors.resolveCatalogVisual(Catalog, "aura", itemId)
    readonly property string particleKind: visual ? String(visual.particle || "") : ""
    readonly property string motionKind: visual ? String(visual.motion || "orbit") : "orbit"
    readonly property bool effectsEnabled: body?.effectsEnabled ?? true
    readonly property bool activeVisual: !!visual && particleKind !== "" && effectsEnabled

    visible: activeVisual
    anchors.fill: parent

    readonly property var colors: Anchors.normalizeColors(visual?.colors, ["#bae6fd", "#e9d5ff", "#ffffff"])
    readonly property color c0: colors[0]
    readonly property color c1: colors[1]
    readonly property color c2: colors[2]
    readonly property real hoverAmount: body?.hoverAmount ?? 0
    readonly property real tapPulse: body?.tapPulse ?? 0
    readonly property real thinkingBlend: body?.thinkingBlend ?? 0
    readonly property color thinkingTint: body?.thinkingBubbleColor ?? c0
    function _mixCol(a: color, b: color, t: real): color {
        const w = Math.max(0, Math.min(1, t))
        return Qt.rgba(a.r + (b.r - a.r) * w, a.g + (b.g - a.g) * w, a.b + (b.b - a.b) * w, a.a + (b.a - a.a) * w)
    }
    readonly property color dynamicC0: {
        let base = c0
        if (tierRank >= 6) {
            const u = 0.5 + 0.5 * Math.sin(phase * Math.PI * 4)
            base = _mixCol(c0, c1, u * 0.65)
        }
        if (tierRank >= 4 && thinkingBlend > 0.01) {
            base = _mixCol(base, thinkingTint, thinkingBlend * 0.45)
        }
        return base
    }
    readonly property color dynamicC1: tierRank >= 6 ? _mixCol(c1, c2, 0.5 + 0.5 * Math.cos(phase * Math.PI * 4)) : c1
    readonly property real tierReactiveBoost: tierRank >= 2 ? (1.0 + hoverAmount * 0.18 + tapPulse * 0.28) : 1.0

    readonly property int rawCount: Math.max(4, Math.min(14, Math.round(Number(visual?.count ?? 8))))
    readonly property bool powerSaver: body?.powerSaverActive ?? false
    readonly property int qualityLevel: body?.qualityLevel ?? 1
    readonly property int effectiveCount: !activeVisual ? 0
        : powerSaver ? Math.max(2, Math.round(rawCount * 0.45))
        : qualityLevel === 0 ? Math.max(3, Math.round(rawCount * 0.65))
        : rawCount

    readonly property real auraSpeed: Math.max(0.3, Math.min(2.0, Number(visual?.speed ?? 1.0)))
    readonly property real sizeScale: Math.max(0.65, Math.min(1.5, Number(visual?.size ?? 1.0)))
    readonly property real glowAmount: Math.max(0, Math.min(1, Number(visual?.glow ?? 0.4)))
    readonly property real phase: ((body?.auraPhase ?? 0) * auraSpeed) % 1
    readonly property real blend: body?.auraBlend ?? 1.0
    readonly property string character: String(body?.character || "aqua")
    readonly property var anchor: Anchors.anchorFor(character)
    readonly property bool isBack: renderLayer === "back"

    // Ambient soft aura glow behind the companion
    Shape {
        id: auraGlowShape
        visible: root.activeVisual && root.isBack && root.glowAmount > 0.04 && root.qualityLevel > 0
        x: 38 - width * 0.5
        y: root.anchor.auraY - height * 0.5
        width: 84 + root.glowAmount * 14
        height: width
        opacity: visible ? Math.min(1.0, root.blend * (0.28 + root.glowAmount * 0.36) * (0.85 + 0.15 * Math.sin(root.phase * Math.PI * 2)) * root.tierReactiveBoost) : 0
        antialiasing: true
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeWidth: 0
            fillGradient: RadialGradient {
                centerX: auraGlowShape.width * 0.5; centerY: auraGlowShape.height * 0.5; centerRadius: auraGlowShape.width * 0.5
                focalX: centerX; focalY: centerY
                GradientStop { position: 0.0; color: Qt.alpha(root.dynamicC0, root.tierRank >= 5 ? 0.55 : 0.45) }
                GradientStop { position: 0.55; color: Qt.alpha(root.dynamicC1, root.tierRank >= 5 ? 0.28 : 0.22) }
                GradientStop { position: 1.0; color: "transparent" }
            }
            startX: 0; startY: auraGlowShape.height * 0.5
            PathArc { x: auraGlowShape.width; y: auraGlowShape.height * 0.5; radiusX: auraGlowShape.width * 0.5; radiusY: auraGlowShape.height * 0.5 }
            PathArc { x: 0; y: auraGlowShape.height * 0.5; radiusX: auraGlowShape.width * 0.5; radiusY: auraGlowShape.height * 0.5 }
        }
    }

    // Pulse / Halo ring accent (motion pulse/halo_ring OR Tier 3+ Rare harmonic halo)
    Shape {
        id: auraRingShape
        objectName: "wardrobeAuraRingShape"
        visible: root.activeVisual && root.isBack && (root.motionKind === "pulse" || root.motionKind === "halo_ring" || (root.tierRank >= 3 && !root.powerSaver))
        readonly property real ringPulse: visible ? (0.5 + 0.5 * Math.sin(root.phase * Math.PI * 2)) : 0
        x: 38 - width * 0.5
        y: (root.motionKind === "halo_ring" ? (46.14 - root.anchor.crown.y - 4) : root.anchor.auraY) - height * 0.5
        width: root.motionKind === "halo_ring" ? 56 : 68
        height: root.motionKind === "halo_ring" ? 16 : 68
        transformOrigin: Item.Center
        scale: visible && (root.motionKind === "pulse" || root.tierRank >= 3) ? ((62 + ringPulse * 12) / 68) : 1.0
        opacity: visible ? Math.min(1.0, root.blend * (root.motionKind === "pulse" || root.motionKind === "halo_ring" ? (0.30 + 0.35 * ringPulse) : (0.18 + 0.22 * ringPulse)) * root.tierReactiveBoost) : 0
        antialiasing: true; preferredRendererType: Shape.CurveRenderer
        ShapePath {
            fillColor: "transparent"
            strokeColor: root.dynamicC0
            strokeWidth: root.motionKind === "halo_ring" ? 1.8 : (root.tierRank >= 5 ? 1.7 : 1.35)
            startX: 0; startY: auraRingShape.height * 0.5
            PathArc { x: auraRingShape.width; y: auraRingShape.height * 0.5; radiusX: auraRingShape.width * 0.5; radiusY: auraRingShape.height * 0.5 }
            PathArc { x: 0; y: auraRingShape.height * 0.5; radiusX: auraRingShape.width * 0.5; radiusY: auraRingShape.height * 0.5 }
        }
    }

    // Tier 4+ (Epic+) Dual Counter-Orbiting Filaments & Tier 5+ (Legendary+) Rotating Filigree Crest
    Shape {
        id: auraTierCrestShape
        objectName: "wardrobeAuraTierCrestShape"
        visible: root.activeVisual && root.isBack && root.tierRank >= 4 && !root.powerSaver && root.qualityLevel > 0
        x: 38 - width * 0.5
        y: root.anchor.auraY - height * 0.5
        width: root.tierRank >= 6 ? 86 : 76
        height: width
        transformOrigin: Item.Center
        rotation: visible ? (root.phase * (root.tierRank >= 6 ? 360 : 180)) : 0
        opacity: visible ? Math.min(1.0, root.blend * (root.tierRank >= 6 ? 0.62 : (root.tierRank >= 5 ? 0.48 : 0.34)) * root.tierReactiveBoost) : 0
        antialiasing: true
        preferredRendererType: Shape.CurveRenderer
        // Epic+ twin orbital arc filaments
        ShapePath {
            fillColor: "transparent"
            strokeColor: root.dynamicC1
            strokeWidth: root.tierRank >= 6 ? 1.5 : 1.15
            capStyle: ShapePath.RoundCap
            startX: auraTierCrestShape.width * 0.14; startY: auraTierCrestShape.height * 0.5
            PathArc { x: auraTierCrestShape.width * 0.5; y: auraTierCrestShape.height * 0.14; radiusX: auraTierCrestShape.width * 0.36; radiusY: auraTierCrestShape.height * 0.36 }
            PathMove { x: auraTierCrestShape.width * 0.86; y: auraTierCrestShape.height * 0.5 }
            PathArc { x: auraTierCrestShape.width * 0.5; y: auraTierCrestShape.height * 0.86; radiusX: auraTierCrestShape.width * 0.36; radiusY: auraTierCrestShape.height * 0.36 }
        }
        // Legendary+ 6-point sacred star filigree
        ShapePath {
            fillColor: "transparent"
            strokeColor: root.tierRank >= 5 ? Qt.alpha(root.dynamicC0, 0.78) : "transparent"
            strokeWidth: 1.05
            joinStyle: ShapePath.RoundJoin
            startX: auraTierCrestShape.width * 0.5; startY: auraTierCrestShape.height * 0.12
            PathLine { x: auraTierCrestShape.width * 0.83; y: auraTierCrestShape.height * 0.69 }
            PathLine { x: auraTierCrestShape.width * 0.17; y: auraTierCrestShape.height * 0.69 }
            PathLine { x: auraTierCrestShape.width * 0.5; y: auraTierCrestShape.height * 0.12 }
            PathMove { x: auraTierCrestShape.width * 0.5; y: auraTierCrestShape.height * 0.88 }
            PathLine { x: auraTierCrestShape.width * 0.83; y: auraTierCrestShape.height * 0.31 }
            PathLine { x: auraTierCrestShape.width * 0.17; y: auraTierCrestShape.height * 0.31 }
            PathLine { x: auraTierCrestShape.width * 0.5; y: auraTierCrestShape.height * 0.88 }
        }
    }

    // Tier 6 (Mythic) Counter-Rotating Outer Astral Sigil & Cardinal Runic Diamonds
    Shape {
        id: auraMythicOuterSigil
        objectName: "wardrobeAuraMythicSigil"
        visible: root.activeVisual && root.isBack && root.tierRank >= 6 && !root.powerSaver && root.qualityLevel > 0
        x: 38 - width * 0.5
        y: root.anchor.auraY - height * 0.5
        width: 92
        height: 92
        transformOrigin: Item.Center
        rotation: visible ? (-root.phase * 240) : 0
        opacity: visible ? Math.min(1.0, root.blend * (0.48 + 0.24 * Math.sin(root.phase * Math.PI * 4)) * root.tierReactiveBoost) : 0
        antialiasing: true
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            fillColor: "transparent"
            strokeColor: root.dynamicC1
            strokeWidth: 1.1
            strokeStyle: ShapePath.DashLine
            dashPattern: [5, 5]
            startX: 4; startY: 46
            PathArc { x: 88; y: 46; radiusX: 42; radiusY: 42 }
            PathArc { x: 4; y: 46; radiusX: 42; radiusY: 42 }
        }
        ShapePath {
            strokeWidth: 0
            fillColor: root.c2
            // Top, right, bottom, left cardinal diamond runes
            startX: 46; startY: 0.5
            PathLine { x: 49.5; y: 4.5 }
            PathLine { x: 46; y: 8.5 }
            PathLine { x: 42.5; y: 4.5 }
            PathLine { x: 46; y: 0.5 }
            PathMove { x: 91.5; y: 46 }
            PathLine { x: 87.5; y: 49.5 }
            PathLine { x: 83.5; y: 46 }
            PathLine { x: 87.5; y: 42.5 }
            PathLine { x: 91.5; y: 46 }
            PathMove { x: 46; y: 91.5 }
            PathLine { x: 49.5; y: 87.5 }
            PathLine { x: 46; y: 83.5 }
            PathLine { x: 42.5; y: 87.5 }
            PathLine { x: 46; y: 91.5 }
            PathMove { x: 0.5; y: 46 }
            PathLine { x: 4.5; y: 49.5 }
            PathLine { x: 8.5; y: 46 }
            PathLine { x: 4.5; y: 42.5 }
            PathLine { x: 0.5; y: 46 }
        }
    }

    readonly property bool isVectorParticle: root.activeVisual
        && !["bubble", "firefly", "ember", "coin", "confetti"].includes(root.particleKind)
    readonly property Component activeVectorComponent: {
        switch (root.particleKind) {
            case "star": return vectorStarComp
            case "sparkle": return vectorSparkleComp
            case "petal":
            case "sakura": return vectorPetalComp
            case "leaf": return vectorLeafComp
            case "maple": return vectorMapleComp
            case "snowflake": return vectorSnowflakeComp
            case "heart": return vectorHeartComp
            case "note": return vectorNoteComp
            case "raindrop": return vectorRaindropComp
            case "lantern": return vectorLanternComp
            case "moon": return vectorMoonComp
            case "sun": return vectorSunComp
            case "cloud": return vectorCloudComp
            case "diamond": return vectorDiamondComp
            case "ghost": return vectorGhostComp
            case "pumpkin": return vectorPumpkinComp
            case "candy": return vectorCandyComp
            case "clover": return vectorCloverComp
            default: return null
        }
    }

    Component {
        id: vectorStarComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillColor: vecShape.pCol
                startX: 5.5; startY: 0.8
                PathLine { x: 6.9; y: 3.9 }
                PathLine { x: 10.2; y: 4.3 }
                PathLine { x: 7.7; y: 6.6 }
                PathLine { x: 8.4; y: 9.8 }
                PathLine { x: 5.5; y: 8.2 }
                PathLine { x: 2.6; y: 9.8 }
                PathLine { x: 3.3; y: 6.6 }
                PathLine { x: 0.8; y: 4.3 }
                PathLine { x: 4.1; y: 3.9 }
                PathLine { x: 5.5; y: 0.8 }
            }
        }
    }
    Component {
        id: vectorSparkleComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillColor: vecShape.pCol
                startX: 5.5; startY: 0.5
                PathLine { x: 6.7; y: 4.3 }
                PathLine { x: 10.5; y: 5.5 }
                PathLine { x: 6.7; y: 6.7 }
                PathLine { x: 5.5; y: 10.5 }
                PathLine { x: 4.3; y: 6.7 }
                PathLine { x: 0.5; y: 5.5 }
                PathLine { x: 4.3; y: 4.3 }
                PathLine { x: 5.5; y: 0.5 }
            }
        }
    }
    Component {
        id: vectorPetalComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0.5; strokeColor: Qt.alpha("#ffffff", 0.6)
                fillColor: vecShape.pCol
                startX: 5.5; startY: 9.8
                PathCubic { x: 5.5; y: 1.5; control1X: 1; control1Y: 6.5; control2X: 1.5; control2Y: 2 }
                PathLine { x: 5.5; y: 3.2 }
                PathCubic { x: 5.5; y: 9.8; control1X: 9.5; control1Y: 2; control2X: 10; control2Y: 6.5 }
            }
        }
    }
    Component {
        id: vectorLeafComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillColor: vecShape.pCol
                startX: 2; startY: 9
                PathCubic { x: 9.5; y: 1.8; control1X: 2; control1Y: 3.5; control2X: 5.5; control2Y: 1.8 }
                PathCubic { x: 2; y: 9; control1X: 9.5; control1Y: 6.5; control2X: 6; control2Y: 9 }
            }
        }
    }
    Component {
        id: vectorMapleComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillColor: vecShape.pCol
                startX: 5.5; startY: 1.0
                PathLine { x: 6.8; y: 4.0 }
                PathLine { x: 9.8; y: 3.5 }
                PathLine { x: 7.8; y: 6.0 }
                PathLine { x: 9.2; y: 8.2 }
                PathLine { x: 6.0; y: 7.6 }
                PathLine { x: 5.5; y: 10.2 }
                PathLine { x: 5.0; y: 7.6 }
                PathLine { x: 1.8; y: 8.2 }
                PathLine { x: 3.2; y: 6.0 }
                PathLine { x: 1.2; y: 3.5 }
                PathLine { x: 4.2; y: 4.0 }
                PathLine { x: 5.5; y: 1.0 }
            }
        }
    }
    Component {
        id: vectorSnowflakeComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"; strokeWidth: 1.1; capStyle: ShapePath.RoundCap
                strokeColor: vecShape.pCol
                startX: 5.5; startY: 1.2; PathLine { x: 5.5; y: 9.8 }
                PathMove { x: 1.8; y: 3.3 }
                PathLine { x: 9.2; y: 7.7 }
                PathMove { x: 9.2; y: 3.3 }
                PathLine { x: 1.8; y: 7.7 }
            }
        }
    }
    Component {
        id: vectorHeartComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillColor: vecShape.pCol
                startX: 5.5; startY: 9.4
                PathCubic { x: 1.2; y: 3.8; control1X: 2.2; control1Y: 7.4; control2X: 1.2; control2Y: 5.5 }
                PathCubic { x: 5.5; y: 3.3; control1X: 1.2; control1Y: 1.4; control2X: 4.4; control2Y: 1.3 }
                PathCubic { x: 9.8; y: 3.8; control1X: 6.6; control1Y: 1.3; control2X: 9.8; control2Y: 1.4 }
                PathCubic { x: 5.5; y: 9.4; control1X: 9.8; control1Y: 5.5; control2X: 8.8; control2Y: 7.4 }
            }
        }
    }
    Component {
        id: vectorNoteComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillColor: vecShape.pCol
                startX: 2.2; startY: 8.2
                PathArc { x: 5.8; y: 8.2; radiusX: 1.8; radiusY: 1.5 }
                PathArc { x: 2.2; y: 8.2; radiusX: 1.8; radiusY: 1.5 }
            }
            ShapePath {
                fillColor: "transparent"; strokeWidth: 1.2; capStyle: ShapePath.RoundCap
                strokeColor: vecShape.pCol
                startX: 5.4; startY: 8.0; PathLine { x: 5.4; y: 2.0 }
                PathQuad { x: 8.8; y: 3.6; controlX: 7.8; controlY: 2.0 }
            }
        }
    }
    Component {
        id: vectorRaindropComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillColor: vecShape.pCol
                startX: 5.5; startY: 1.2
                PathCubic { x: 2.5; y: 7.0; control1X: 3.5; control1Y: 4.0; control2X: 2.5; control2Y: 5.5 }
                PathCubic { x: 8.5; y: 7.0; control1X: 2.5; control1Y: 9.8; control2X: 8.5; control2Y: 9.8 }
                PathCubic { x: 5.5; y: 1.2; control1X: 8.5; control1Y: 5.5; control2X: 7.5; control2Y: 4.0 }
            }
        }
    }
    Component {
        id: vectorLanternComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0.7; strokeColor: root.c2
                fillColor: vecShape.pCol
                startX: 3.0; startY: 3.2
                PathQuad { x: 8.0; y: 3.2; controlX: 5.5; controlY: 2.0 }
                PathQuad { x: 8.0; y: 8.4; controlX: 9.6; controlY: 5.8 }
                PathQuad { x: 3.0; y: 8.4; controlX: 5.5; controlY: 9.5 }
                PathQuad { x: 3.0; y: 3.2; controlX: 1.4; controlY: 5.8 }
            }
        }
    }
    Component {
        id: vectorMoonComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillColor: vecShape.pCol
                startX: 6.8; startY: 1.6
                PathCubic { x: 7.4; y: 9.4; control1X: 2.0; control1Y: 2.4; control2X: 2.2; control2Y: 8.8 }
                PathCubic { x: 6.8; y: 1.6; control1X: 4.8; control1Y: 7.8; control2X: 4.6; control2Y: 3.4 }
            }
        }
    }
    Component {
        id: vectorSunComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillColor: vecShape.pCol
                startX: 3.1; startY: 5.5
                PathArc { x: 7.9; y: 5.5; radiusX: 2.4; radiusY: 2.4 }
                PathArc { x: 3.1; y: 5.5; radiusX: 2.4; radiusY: 2.4 }
            }
            ShapePath {
                fillColor: "transparent"; strokeWidth: 1.0; capStyle: ShapePath.RoundCap
                strokeColor: vecShape.pCol
                startX: 5.5; startY: 1.0; PathLine { x: 5.5; y: 2.2 }
                PathMove { x: 5.5; y: 8.8 }
                PathLine { x: 5.5; y: 10.0 }
                PathMove { x: 1.0; y: 5.5 }
                PathLine { x: 2.2; y: 5.5 }
                PathMove { x: 8.8; y: 5.5 }
                PathLine { x: 10.0; y: 5.5 }
            }
        }
    }
    Component {
        id: vectorCloudComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillColor: vecShape.pCol
                startX: 2.2; startY: 7.8
                PathCubic { x: 4.2; y: 4.2; control1X: 1.0; control1Y: 6.5; control2X: 2.2; control2Y: 4.2 }
                PathCubic { x: 8.2; y: 4.8; control1X: 5.2; control1Y: 2.4; control2X: 7.8; control2Y: 2.8 }
                PathCubic { x: 8.8; y: 7.8; control1X: 10.0; control1Y: 5.5; control2X: 10.0; control2Y: 7.8 }
                PathLine { x: 2.2; y: 7.8 }
            }
        }
    }
    Component {
        id: vectorDiamondComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0.6; strokeColor: "#ffffff"
                fillColor: vecShape.pCol
                startX: 5.5; startY: 1.0
                PathLine { x: 9.2; y: 5.5 }
                PathLine { x: 5.5; y: 10.0 }
                PathLine { x: 1.8; y: 5.5 }
                PathLine { x: 5.5; y: 1.0 }
            }
        }
    }
    Component {
        id: vectorGhostComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillColor: vecShape.pCol
                startX: 2.4; startY: 8.8
                PathCubic { x: 8.6; y: 8.8; control1X: 2.2; control1Y: 1.4; control2X: 8.8; control2Y: 1.4 }
                PathLine { x: 7.2; y: 7.6 }
                PathLine { x: 5.5; y: 9.0 }
                PathLine { x: 3.8; y: 7.6 }
                PathLine { x: 2.4; y: 8.8 }
            }
        }
    }
    Component {
        id: vectorPumpkinComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillColor: vecShape.pCol
                startX: 1.8; startY: 6.0
                PathArc { x: 9.2; y: 6.0; radiusX: 3.7; radiusY: 3.0 }
                PathArc { x: 1.8; y: 6.0; radiusX: 3.7; radiusY: 3.0 }
            }
            ShapePath {
                fillColor: "transparent"; strokeWidth: 1.2; capStyle: ShapePath.RoundCap
                strokeColor: "#22c55e"
                startX: 5.5; startY: 3.0; PathLine { x: 6.0; y: 1.6 }
            }
        }
    }
    Component {
        id: vectorCandyComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillColor: vecShape.pCol
                startX: 3.2; startY: 5.5
                PathArc { x: 7.8; y: 5.5; radiusX: 2.3; radiusY: 2.3 }
                PathArc { x: 3.2; y: 5.5; radiusX: 2.3; radiusY: 2.3 }
                PathMove { x: 3.2; y: 5.5 }
                PathLine { x: 1.2; y: 3.5 }
                PathLine { x: 1.2; y: 7.5 }
                PathLine { x: 3.2; y: 5.5 }
                PathMove { x: 7.8; y: 5.5 }
                PathLine { x: 9.8; y: 3.5 }
                PathLine { x: 9.8; y: 7.5 }
                PathLine { x: 7.8; y: 5.5 }
            }
        }
    }
    Component {
        id: vectorCloverComp
        Shape {
            id: vecShape
            property color pCol: root.c0
            anchors.fill: parent
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 0
                fillColor: vecShape.pCol
                startX: 3.8; startY: 3.8; PathArc { x: 5.5; y: 5.5; radiusX: 1.8; radiusY: 1.8 }
                PathArc { x: 3.8; y: 3.8; radiusX: 1.8; radiusY: 1.8 }
                PathMove { x: 7.2; y: 3.8 }
                PathArc { x: 5.5; y: 5.5; radiusX: 1.8; radiusY: 1.8 }
                PathArc { x: 7.2; y: 3.8; radiusX: 1.8; radiusY: 1.8 }
                PathMove { x: 3.8; y: 7.2 }
                PathArc { x: 5.5; y: 5.5; radiusX: 1.8; radiusY: 1.8 }
                PathArc { x: 3.8; y: 7.2; radiusX: 1.8; radiusY: 1.8 }
                PathMove { x: 7.2; y: 7.2 }
                PathArc { x: 5.5; y: 5.5; radiusX: 1.8; radiusY: 1.8 }
                PathArc { x: 7.2; y: 7.2; radiusX: 1.8; radiusY: 1.8 }
            }
        }
    }

    Repeater {
        model: root.effectiveCount
        Item {
            id: pItem
            required property int index
            readonly property int n: Math.max(1, root.effectiveCount)
            readonly property real frac: index / n
            readonly property real p: (root.phase + frac) % 1
            readonly property real ang: p * Math.PI * 2
            readonly property real jitter: ((index * 73) % 19) / 19.0
            readonly property color pCol: index % 3 === 0 ? root.c0 : index % 3 === 1 ? root.c1 : root.c2

            // Motion trajectory in 3D space (px relative to 38, auraY)
            readonly property real posX: {
                const rx = root.anchor.auraRx + (index % 2) * 3.5
                if (root.motionKind === "orbit") return 38 + Math.cos(ang) * rx
                if (root.motionKind === "spiral") return 38 + Math.cos(ang * 2) * (rx * (0.85 - 0.25 * p))
                if (root.motionKind === "halo_ring") return 38 + Math.cos(ang) * 28
                if (root.motionKind === "pulse") {
                    const a = frac * Math.PI * 2
                    const rad = 32 + 11 * Math.sin(root.phase * Math.PI * 2 + index * 0.7)
                    return 38 + Math.cos(a) * rad
                }
                if (root.motionKind === "rise" || root.motionKind === "fall") {
                    const side = (index % 2 === 0 ? -1 : 1) * (18 + jitter * 22)
                    return 38 + side + Math.sin(p * Math.PI * 2 + index) * 4.5
                }
                if (root.motionKind === "drift") {
                    const baseA = frac * Math.PI * 2
                    return 38 + Math.cos(baseA) * (30 + jitter * 12) + Math.sin(ang + index) * 6
                }
                // twinkle
                const ta = frac * Math.PI * 2 + 0.4
                return 38 + Math.cos(ta) * (31 + (index % 3) * 5)
            }
            readonly property real posY: {
                const cy = root.anchor.auraY
                const ry = root.anchor.auraRy
                if (root.motionKind === "orbit") return cy + Math.sin(ang) * ry * 0.72 - 3
                if (root.motionKind === "spiral") return 76 - p * 68
                if (root.motionKind === "halo_ring") return (46.14 - root.anchor.crown.y - 4) + Math.sin(ang) * 7.5
                if (root.motionKind === "pulse") {
                    const a = frac * Math.PI * 2
                    const rad = 28 + 10 * Math.sin(root.phase * Math.PI * 2 + index * 0.7)
                    return cy + Math.sin(a) * rad * 0.85
                }
                if (root.motionKind === "rise") return 78 - p * 70
                if (root.motionKind === "fall") return 6 + p * 72
                if (root.motionKind === "drift") {
                    const baseA = frac * Math.PI * 2
                    return cy + Math.sin(baseA) * 26 + Math.cos(ang * 1.5 + index) * 5
                }
                const ta = frac * Math.PI * 2 + 0.4
                return cy + Math.sin(ta) * (25 + (index % 2) * 5)
            }
            readonly property real depth: {
                if (root.motionKind === "orbit" || root.motionKind === "halo_ring") return Math.sin(ang)
                if (root.motionKind === "spiral") return Math.sin(ang * 2)
                return (index % 3 === 0) ? -0.45 : 0.45
            }
            readonly property bool belongsToLayer: root.isBack ? (depth < 0) : (depth >= 0)
            readonly property real motionAlpha: {
                if (root.motionKind === "rise" || root.motionKind === "fall" || root.motionKind === "spiral") {
                    return Math.sin(p * Math.PI)
                }
                if (root.motionKind === "twinkle") {
                    return 0.25 + 0.75 * Math.pow(0.5 + 0.5 * Math.sin(ang * 2 + index), 1.6)
                }
                return 0.58 + 0.42 * (depth * 0.5 + 0.5)
            }

            visible: root.activeVisual && belongsToLayer
            width: 11 * root.sizeScale; height: width
            x: visible ? (posX - width * 0.5) : 0
            y: visible ? (posY - height * 0.5) : 0
            opacity: visible ? (root.blend * motionAlpha) : 0
            scale: visible ? ((0.78 + 0.25 * (depth * 0.5 + 0.5)) * (root.motionKind === "twinkle" ? (0.65 + 0.45 * motionAlpha) : 1.0)) : 1
            rotation: visible
                ? ((root.particleKind === "petal" || root.particleKind === "sakura" || root.particleKind === "leaf" || root.particleKind === "maple" || root.particleKind === "confetti" || root.particleKind === "star" || root.particleKind === "snowflake")
                    ? (root.phase * 180 * (index % 2 === 0 ? 1 : -1) + index * 32)
                    : (root.particleKind === "note" ? Math.sin(ang) * 12 : 0))
                : 0

            // 1. Bubble
            Rectangle {
                visible: root.particleKind === "bubble"
                anchors.centerIn: parent
                width: parent.width * 0.78; height: width; radius: width * 0.5
                color: Qt.alpha(pItem.pCol, 0.36)
                border.width: 0.9; border.color: Qt.alpha("#ffffff", 0.78)
                Rectangle { x: parent.width * 0.2; y: parent.height * 0.2; width: parent.width * 0.28; height: width; radius: width * 0.5; color: Qt.alpha("#ffffff", 0.75) }
            }

            // 2. Firefly / 3. Ember / 4. Coin (glowing spheres)
            Rectangle {
                visible: root.particleKind === "firefly" || root.particleKind === "ember" || root.particleKind === "coin"
                anchors.centerIn: parent
                width: root.particleKind === "coin" ? parent.width * 0.78 : parent.width * 0.62
                height: width; radius: width * 0.5
                color: pItem.pCol
                border.width: root.particleKind === "coin" ? 0.9 : 0
                border.color: "#fef08a"
                Rectangle {
                    anchors.centerIn: parent
                    width: parent.width * (root.particleKind === "coin" ? 0.35 : 0.48)
                    height: root.particleKind === "coin" ? parent.height * 0.6 : width
                    radius: width * 0.5
                    color: root.particleKind === "coin" ? Qt.darker(pItem.pCol, 1.3) : "#ffffff"
                    opacity: 0.85
                }
            }

            // 5. Confetti
            Rectangle {
                visible: root.particleKind === "confetti"
                anchors.centerIn: parent
                width: parent.width * 0.72; height: parent.height * 0.42; radius: 1.2
                color: pItem.pCol
            }

            // 6..24 Vector Chibi Shapes (lazy per-kind Loader: 0 ShapePaths for non-vector kinds)
            Loader {
                id: vectorShapeLoader
                objectName: "wardrobeAuraVectorLoader"
                anchors.fill: parent
                active: root.isVectorParticle && root.activeVectorComponent !== null
                sourceComponent: active ? root.activeVectorComponent : null
                Binding {
                    target: vectorShapeLoader.item
                    property: "pCol"
                    value: pItem.pCol
                    when: vectorShapeLoader.item !== null
                }
            }
        }
    }
}
