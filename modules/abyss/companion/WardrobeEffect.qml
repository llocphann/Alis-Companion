pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes
import "WardrobeAnchors.js" as Anchors
import "WardrobeCatalog.js" as Catalog

// Parametric burst effect renderer supporting all 12 burst types, shockwave rings,
// count, 3-color palettes, duration, and gravity. Plays cleanly once and ends at rest.
Item {
    id: root
    required property var body
    property string itemId: "none"
    property int triggerSeq: 0
    property string burstOverride: ""
    property var visualOverride: null
    property int tierRankOverride: 0
    property var paletteOverride: null
    property real originX: 38
    property real originY: 46

    property bool playing: false
    property real phase: 0
    property int _lastTriggerSeq: 0
    property bool _boostLevelUp: false

    readonly property bool effectsEnabled: (body?.effectsEnabled ?? true) && (body?.motionEnabled ?? true)
    readonly property var resolvedCatalogItem: {
        if (burstOverride !== "" && burstOverride !== "heart" && burstOverride !== "confetti" && burstOverride !== "levelup") {
            const byOv = Catalog.byId(burstOverride)
            if (byOv) return byOv
        }
        return Catalog.byId(itemId)
    }
    readonly property int tierRank: Math.max(1, tierRankOverride > 0 ? tierRankOverride : (resolvedCatalogItem ? (Catalog.tierRank(resolvedCatalogItem.tier) || 1) : 1))
    readonly property var resolvedVisual: {
        if (visualOverride) return visualOverride
        if (burstOverride !== "" && burstOverride !== "heart" && burstOverride !== "confetti" && burstOverride !== "levelup") {
            return Anchors.resolveCatalogVisual(Catalog, "effect", burstOverride)
        }
        const eq = Anchors.resolveCatalogVisual(Catalog, "effect", itemId)
        if (eq) return eq
        return Anchors.resolveCatalogVisual(Catalog, "effect", burstOverride || "hearts")
    }
    readonly property string burstKind: resolvedVisual ? String(resolvedVisual.burst || "hearts") : "hearts"
    readonly property bool hasRing: Boolean(resolvedVisual?.ring) || _boostLevelUp || tierRank >= 4
    readonly property int baseCount: Math.max(6, Math.min(24, Math.round(Number(resolvedVisual?.count ?? 12))))
    readonly property int tierBonusCount: tierRank >= 6 ? 6 : (tierRank >= 5 ? 4 : (tierRank >= 4 ? 2 : 0))
    readonly property int effectiveCount: !playing || !effectsEnabled ? 0
        : (body?.powerSaverActive ? Math.max(5, Math.round(baseCount * 0.6)) : Math.min(28, baseCount + tierBonusCount)) + (_boostLevelUp ? 4 : 0)
    readonly property var colors: Anchors.normalizeColors(paletteOverride ? paletteOverride : resolvedVisual?.colors, ["#fde047", "#38bdf8", "#fb7185"])
    readonly property int durationMs: Math.max(700, Math.min(1850, Math.round(Number(resolvedVisual?.duration ?? 1100)) + (_boostLevelUp ? 250 : 0) + (tierRank >= 6 ? 220 : (tierRank >= 5 ? 120 : 0))))
    readonly property real gravity: Math.max(-1.0, Math.min(1.0, Number(resolvedVisual?.gravity ?? 0.1)))

    visible: playing && effectsEnabled
    anchors.fill: parent

    function play(boostLevelUp): void {
        if (!effectsEnabled) {
            stop()
            return
        }
        _boostLevelUp = Boolean(boostLevelUp)
        phase = 0
        playing = true
        burstAnim.restart()
    }

    function stop(): void {
        burstAnim.stop()
        playing = false
        phase = 0
        _boostLevelUp = false
    }

    onTriggerSeqChanged: {
        if (triggerSeq > _lastTriggerSeq) {
            _lastTriggerSeq = triggerSeq
            play(burstOverride === "levelup")
        }
    }
    Component.onCompleted: {
        if (triggerSeq > 0 && effectsEnabled && (body?.rewardCelebrating === true)) {
            _lastTriggerSeq = triggerSeq
            play(burstOverride === "levelup")
        }
    }
    onEffectsEnabledChanged: if (!effectsEnabled) stop()

    NumberAnimation {
        id: burstAnim
        target: root
        property: "phase"
        from: 0
        to: 1
        duration: root.durationMs
        easing.type: Easing.OutQuad
        onFinished: {
            root.playing = false
            root.phase = 0
            root._boostLevelUp = false
        }
    }

    // Tier 3+ (Rare+) Ignition Core Flash Bloom & Tier 5+ (Legendary/Mythic) Rotating Starburst Crest
    Shape {
        id: tierFlashCore
        objectName: "wardrobeEffectTierCore"
        visible: root.playing && root.effectsEnabled && root.tierRank >= 3 && root.phase < 0.55
        readonly property real ft: Math.min(1, root.phase / 0.55)
        width: (root.tierRank >= 6 ? 54 : (root.tierRank >= 5 ? 44 : 28)) * (0.45 + 0.85 * ft)
        height: width
        x: root.originX - width * 0.5
        y: root.originY - height * 0.5
        rotation: root.tierRank >= 5 ? (ft * (root.tierRank >= 6 ? 180 : 90)) : 0
        opacity: Math.sin(ft * Math.PI) * (root.tierRank >= 6 ? 0.90 : 0.72)
        antialiasing: true
        preferredRendererType: Shape.CurveRenderer
        // Radiant core bloom
        ShapePath {
            strokeWidth: 0
            fillGradient: RadialGradient {
                centerX: tierFlashCore.width * 0.5; centerY: tierFlashCore.height * 0.5; centerRadius: tierFlashCore.width * 0.5
                focalX: centerX; focalY: centerY
                GradientStop { position: 0.0; color: Qt.alpha("#ffffff", 0.85) }
                GradientStop { position: 0.45; color: Qt.alpha(root.colors[0], 0.52) }
                GradientStop { position: 1.0; color: "transparent" }
            }
            startX: 0; startY: tierFlashCore.height * 0.5
            PathArc { x: tierFlashCore.width; y: tierFlashCore.height * 0.5; radiusX: tierFlashCore.width * 0.5; radiusY: tierFlashCore.height * 0.5 }
            PathArc { x: 0; y: tierFlashCore.height * 0.5; radiusX: tierFlashCore.width * 0.5; radiusY: tierFlashCore.height * 0.5 }
        }
        // Tier 5+ (Legendary/Mythic) 4-point radiant starburst cross
        ShapePath {
            strokeWidth: 0
            fillColor: root.tierRank >= 5 ? Qt.alpha(root.colors[2], 0.82) : "transparent"
            startX: tierFlashCore.width * 0.5; startY: 1
            PathLine { x: tierFlashCore.width * 0.57; y: tierFlashCore.height * 0.43 }
            PathLine { x: tierFlashCore.width - 1; y: tierFlashCore.height * 0.5 }
            PathLine { x: tierFlashCore.width * 0.57; y: tierFlashCore.height * 0.57 }
            PathLine { x: tierFlashCore.width * 0.5; y: tierFlashCore.height - 1 }
            PathLine { x: tierFlashCore.width * 0.43; y: tierFlashCore.height * 0.57 }
            PathLine { x: 1; y: tierFlashCore.height * 0.5 }
            PathLine { x: tierFlashCore.width * 0.43; y: tierFlashCore.height * 0.43 }
            PathLine { x: tierFlashCore.width * 0.5; y: 1 }
        }
    }

    // Expanding shockwave / ripple / rainbow / Mythic multi-wave rings
    Repeater {
        model: (root.playing && root.effectsEnabled && root.hasRing) ? (root.burstKind === "rainbow" ? 4 : (root.burstKind === "ripples" || root.tierRank >= 6) ? 3 : 2) : 0
        Shape {
            id: ringShape
            required property int index
            readonly property real delay: index * (root.burstKind === "rainbow" ? 0.06 : 0.14)
            readonly property real rt: Math.max(0, Math.min(1, (root.phase - delay) / Math.max(0.3, 1 - delay)))
            readonly property real rSize: root.burstKind === "rainbow"
                ? (30 + index * 12 + rt * 38)
                : (18 + rt * (root._boostLevelUp ? 68 : 56))
            visible: rt > 0.01 && rt < 0.99
            width: rSize
            height: root.burstKind === "ripples" ? rSize * 0.45 : (root.burstKind === "rainbow" ? rSize * 0.55 : rSize)
            x: root.originX - width * 0.5
            y: root.originY - height * 0.5 + (root.burstKind === "ripples" ? 12 : 0)
            opacity: Math.sin(rt * Math.PI) * 0.85
            antialiasing: true; preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: "transparent"
                strokeColor: root.burstKind === "rainbow"
                    ? ["#fb7185", "#fbbf24", "#34d399", "#38bdf8"][ringShape.index % 4]
                    : root.colors[ringShape.index % 3]
                strokeWidth: root.burstKind === "rainbow" ? 2.4 : 1.7
                capStyle: ShapePath.RoundCap
                startX: 2; startY: ringShape.height * (root.burstKind === "rainbow" ? 0.95 : 0.5)
                PathArc {
                    x: ringShape.width - 2
                    y: ringShape.height * (root.burstKind === "rainbow" ? 0.95 : 0.5)
                    radiusX: (ringShape.width - 4) * 0.5
                    radiusY: root.burstKind === "rainbow" ? (ringShape.height - 4) : (ringShape.height - 4) * 0.5
                }
            }
            ShapePath {
                fillColor: "transparent"
                strokeColor: root.burstKind === "rainbow" ? "transparent" : root.colors[ringShape.index % 3]
                strokeWidth: 1.7
                capStyle: ShapePath.RoundCap
                startX: ringShape.width - 2; startY: ringShape.height * 0.5
                PathArc {
                    x: 2
                    y: ringShape.height * 0.5
                    radiusX: (ringShape.width - 4) * 0.5
                    radiusY: (ringShape.height - 4) * 0.5
                }
            }
        }
    }

    // Burst particles
    Repeater {
        model: root.effectiveCount
        Item {
            id: bItem
            required property int index
            readonly property int n: Math.max(1, root.effectiveCount)
            readonly property real baseAngle: (index / n) * Math.PI * 2 + ((index % 3) - 1) * 0.22
            readonly property real speedFactor: 0.72 + ((index * 37) % 11) / 11.0 * 0.56
            readonly property real t: root.phase
            readonly property color pCol: root.colors[index % 3]
            readonly property real rad: (root._boostLevelUp ? 48 : 38) * speedFactor * Math.pow(t, 0.72)
            readonly property real gravDrop: root.gravity * 26 * t * t

            x: root.originX + Math.cos(baseAngle) * rad - width * 0.5
            y: root.originY + Math.sin(baseAngle) * rad * (root.burstKind === "hearts" ? 0.55 : 0.85) + gravDrop - (root.burstKind === "hearts" || root.burstKind === "bubbles" || root.burstKind === "snow" ? t * 14 : 0) - height * 0.5
            width: root.burstKind === "confetti" ? 8 : 11.5
            height: width
            opacity: t < 0.10 ? (t / 0.10) : Math.max(0, 1 - Math.pow((t - 0.10) / 0.90, 2.2))
            scale: 0.72 + Math.sin(t * Math.PI) * 0.62
            rotation: root.burstKind === "confetti" || root.burstKind === "petals" || root.burstKind === "snow" || root.burstKind === "stars"
                ? (t * 240 * (index % 2 === 0 ? 1 : -1) + index * 28)
                : (root.burstKind === "lightning" ? (baseAngle * 180 / Math.PI) : 0)

            // Bubbles / Fireworks sparks
            Rectangle {
                visible: root.burstKind === "bubbles" || root.burstKind === "fireworks"
                anchors.centerIn: parent
                width: root.burstKind === "fireworks" ? 6.5 : 7.5; height: width; radius: width * 0.5
                color: root.burstKind === "bubbles" ? Qt.alpha(bItem.pCol, 0.55) : bItem.pCol
                border.width: root.burstKind === "bubbles" ? 1.1 : 0.7; border.color: Qt.alpha("#ffffff", 0.85)
            }

            // Confetti
            Rectangle {
                visible: root.burstKind === "confetti"
                anchors.centerIn: parent
                width: 7.5; height: 4.2; radius: 1.1
                color: bItem.pCol
                border.width: 0.45; border.color: Qt.alpha("#ffffff", 0.65)
            }

            // Vector bursts (hearts, stars, sparkles, petals, snow, ripples droplets, notes, rainbow stars, lightning bolts)
            Shape {
                visible: !["bubbles", "fireworks", "confetti"].includes(root.burstKind)
                anchors.fill: parent
                antialiasing: true; preferredRendererType: Shape.CurveRenderer

                // Hearts
                ShapePath {
                    strokeWidth: 0.55; strokeColor: root.burstKind === "hearts" ? Qt.alpha("#ffffff", 0.7) : "transparent"
                    fillColor: root.burstKind === "hearts" ? bItem.pCol : "transparent"
                    startX: 5; startY: 8.8
                    PathCubic { x: 1; y: 3.4; control1X: 2; control1Y: 7; control2X: 1; control2Y: 5.1 }
                    PathCubic { x: 5; y: 3.0; control1X: 1; control1Y: 1.2; control2X: 4; control2Y: 1.1 }
                    PathCubic { x: 9; y: 3.4; control1X: 6; control1Y: 1.1; control2X: 9; control2Y: 1.2 }
                    PathCubic { x: 5; y: 8.8; control1X: 9; control1Y: 5.1; control2X: 8; control2Y: 7 }
                }

                // Stars / Rainbow stars
                ShapePath {
                    strokeWidth: 0.5; strokeColor: (root.burstKind === "stars" || root.burstKind === "rainbow") ? Qt.alpha("#ffffff", 0.7) : "transparent"
                    fillColor: (root.burstKind === "stars" || root.burstKind === "rainbow") ? bItem.pCol : "transparent"
                    startX: 5; startY: 0.6
                    PathLine { x: 6.3; y: 3.5 }
PathLine { x: 9.4; y: 4.0 }
PathLine { x: 7.1; y: 6.1 }
                    PathLine { x: 7.7; y: 9.1 }
PathLine { x: 5; y: 7.6 }
PathLine { x: 2.3; y: 9.1 }
                    PathLine { x: 2.9; y: 6.1 }
PathLine { x: 0.6; y: 4.0 }
PathLine { x: 3.7; y: 3.5 }
PathLine { x: 5; y: 0.6 }
                }

                // Sparkles
                ShapePath {
                    strokeWidth: 0
                    fillColor: root.burstKind === "sparkles" ? bItem.pCol : "transparent"
                    startX: 5; startY: 0.5
                    PathLine { x: 6.1; y: 3.9 }
PathLine { x: 9.5; y: 5 }
                    PathLine { x: 6.1; y: 6.1 }
PathLine { x: 5; y: 9.5 }
                    PathLine { x: 3.9; y: 6.1 }
PathLine { x: 0.5; y: 5 }
                    PathLine { x: 3.9; y: 3.9 }
PathLine { x: 5; y: 0.5 }
                }

                // Petals
                ShapePath {
                    strokeWidth: 0
                    fillColor: root.burstKind === "petals" ? bItem.pCol : "transparent"
                    startX: 5; startY: 9.0
                    PathCubic { x: 5; y: 1.2; control1X: 1.2; control1Y: 6.0; control2X: 1.6; control2Y: 1.8 }
                    PathCubic { x: 5; y: 9.0; control1X: 8.4; control1Y: 1.8; control2X: 8.8; control2Y: 6.0 }
                }

                // Snow
                ShapePath {
                    fillColor: "transparent"; strokeWidth: 1.1; capStyle: ShapePath.RoundCap
                    strokeColor: root.burstKind === "snow" ? bItem.pCol : "transparent"
                    startX: 5; startY: 1.2; PathLine { x: 5; y: 8.8 }
                    PathMove { x: 1.6; y: 3.1 }
PathLine { x: 8.4; y: 6.9 }
                    PathMove { x: 8.4; y: 3.1 }
PathLine { x: 1.6; y: 6.9 }
                }

                // Ripples water droplets
                ShapePath {
                    strokeWidth: 0
                    fillColor: root.burstKind === "ripples" ? bItem.pCol : "transparent"
                    startX: 5; startY: 1.5
                    PathCubic { x: 2.5; y: 6.5; control1X: 3.2; control1Y: 4.0; control2X: 2.5; control2Y: 5.2 }
                    PathCubic { x: 7.5; y: 6.5; control1X: 2.5; control1Y: 9.0; control2X: 7.5; control2Y: 9.0 }
                    PathCubic { x: 5; y: 1.5; control1X: 7.5; control1Y: 5.2; control2X: 6.8; control2Y: 4.0 }
                }

                // Notes
                ShapePath {
                    strokeWidth: 0
                    fillColor: root.burstKind === "notes" ? bItem.pCol : "transparent"
                    startX: 2.0; startY: 7.4
                    PathArc { x: 5.2; y: 7.4; radiusX: 1.6; radiusY: 1.3 }
                    PathArc { x: 2.0; y: 7.4; radiusX: 1.6; radiusY: 1.3 }
                }
                ShapePath {
                    fillColor: "transparent"; strokeWidth: 1.2; capStyle: ShapePath.RoundCap
                    strokeColor: root.burstKind === "notes" ? bItem.pCol : "transparent"
                    startX: 4.9; startY: 7.2; PathLine { x: 4.9; y: 1.8 }
PathQuad { x: 8.2; y: 3.2; controlX: 7.2; controlY: 1.8 }
                }

                // Lightning
                ShapePath {
                    fillColor: "transparent"; strokeWidth: 2.0; capStyle: ShapePath.RoundCap; joinStyle: ShapePath.RoundJoin
                    strokeColor: root.burstKind === "lightning" ? bItem.pCol : "transparent"
                    startX: 0.6; startY: 5.0; PathLine { x: 4.3; y: 2.3 }
PathLine { x: 5.7; y: 7.7 }
PathLine { x: 9.4; y: 5.0 }
                }
                ShapePath {
                    fillColor: "transparent"; strokeWidth: 0.9; capStyle: ShapePath.RoundCap; joinStyle: ShapePath.RoundJoin
                    strokeColor: root.burstKind === "lightning" ? Qt.alpha("#fffbeb", 0.9) : "transparent"
                    startX: 0.6; startY: 5.0; PathLine { x: 4.3; y: 2.3 }
PathLine { x: 5.7; y: 7.7 }
PathLine { x: 9.4; y: 5.0 }
                }
            }
        }
    }
}
