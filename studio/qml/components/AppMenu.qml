import QtQuick
import QtQuick.Controls.Basic
import "../theme"

// The one popup menu look of the app (the title-bar menus look the same): a solid panel, fade and scale in.
// Its width fits the longest item, at least 200 px, and never more than the window minus 16 px.
Menu {
    id: appMenu
    padding: 8
    // The window's width (the overlay covers the whole window); the menu never runs past it
    readonly property real maxWidth: Overlay.overlay ? Overlay.overlay.width - 16 : 9999
    implicitWidth: Math.max(200, implicitContentWidth + leftPadding + rightPadding)
    width: Math.min(implicitWidth, maxWidth)
    enter: Transition {
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Motion.fast; easing.type: Motion.ease }
        NumberAnimation { property: "scale"; from: 0.98; to: 1; duration: Motion.fast; easing.type: Motion.ease }
    }
    exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: Motion.fast; easing.type: Motion.ease } }
    background: Rectangle {
        color: Theme.popup           // a solid colour: menus open over pictures
        radius: Theme.radiusPanel
        border.width: 1
        border.color: Theme.borderStrong
    }
}
