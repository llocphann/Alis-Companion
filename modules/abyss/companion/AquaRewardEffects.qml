pragma ComponentBehavior: Bound
import QtQuick

// Compatibility adapter delegating legacy AquaRewardEffects callers to the
// parametric WardrobeAccessory, WardrobeAura, WardrobeEffect, and turn overlays.
// Legacy ids (star_clip, headband, sunglasses, grad_cap, bubble_crown,
// captain_hat, bubbles, biolum, starlight, aurora) resolve via WardrobeCatalog.
Item {
    id: root
    required property var body
    property string renderLayer: "all"
    property string character: "aqua"
    property string accessory: "none"
    property string aura: "none"
    property int celebrationSeq: 0
    property string celebrationKind: ""
    property int trickSeq: 0
    property string trickKind: ""
    property real trickProgress: 0

    anchors.fill: parent
    z: 8

    readonly property bool showBack: renderLayer !== "front"
    readonly property bool showFront: renderLayer !== "back"

    Loader {
        anchors.fill: parent
        active: root.showBack && root.aura !== "none" && (root.body?.effectsEnabled ?? true)
        sourceComponent: WardrobeAura {
            body: root.body
            itemId: root.aura
            renderLayer: "back"
        }
    }

    Loader {
        anchors.fill: parent
        active: root.showFront && root.aura !== "none" && (root.body?.effectsEnabled ?? true)
        sourceComponent: WardrobeAura {
            body: root.body
            itemId: root.aura
            renderLayer: "front"
        }
    }

    Loader {
        anchors.fill: parent
        active: root.showFront && root.accessory !== "none"
        sourceComponent: WardrobeAccessory {
            body: root.body
            itemId: root.accessory
            renderLayer: "head"
        }
    }

    Loader {
        anchors.fill: parent
        active: root.showFront && root.accessory !== "none"
        sourceComponent: WardrobeAccessory {
            body: root.body
            itemId: root.accessory
            renderLayer: "face"
        }
    }

    Loader {
        anchors.fill: parent
        active: root.showFront && (root.celebrationSeq > 0 || (root.body?.rewardCelebrating ?? false)) && (root.body?.effectsEnabled ?? true)
        sourceComponent: WardrobeEffect {
            body: root.body
            itemId: "none"
            burstOverride: root.celebrationKind || "confetti"
            triggerSeq: root.celebrationSeq
        }
    }

    readonly property string trickClip: root.trickKind === "sonar_flip" ? "leap"
        : root.trickKind === "rainbow_spout" ? "breach"
        : root.trickKind === "constellation_glide" ? "glide"
        : root.trickKind === "chomp_spin" ? "stalk"
        : root.trickKind === "tentacle_drum" ? "sink"
        : "pulled"
    Loader {
        anchors.fill: parent
        active: root.showFront && (root.body?.effectsEnabled ?? true) && root.trickProgress > 0.01 && root.trickProgress < 0.99
        sourceComponent: CompanionTurnEffects {
            body: root.body
            turnClip: root.trickClip
            progress: root.trickProgress
        }
    }
}
