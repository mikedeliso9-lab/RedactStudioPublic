import QtQuick
import QtQuick.Templates as T
import "../theme"

// A small tooltip: the action's name and its shortcut. Appears after a short wait.
T.ToolTip {
    id: tip
    property bool shown: false
    property string keys: ""
    visible: shown && text.length > 0
    delay: 450
    timeout: 6000
    y: parent ? parent.height + 6 : 0
    x: parent ? (parent.width - implicitWidth) / 2 : 0
    padding: 8
    leftPadding: 12
    rightPadding: 12
    implicitWidth: row.implicitWidth + leftPadding + rightPadding
    implicitHeight: row.implicitHeight + topPadding + bottomPadding
    contentItem: Row {
        id: row
        spacing: 12
        Txt { text: tip.text; font.pixelSize: Theme.smallSize; color: Theme.text }
        Txt {
            visible: tip.keys.length > 0
            // (the crash window has no `studio` object: it shows the keys as they are)
            text: (typeof studio !== "undefined" && studio) ? studio.keyWords(tip.keys) : tip.keys
            numbers: true
            font.pixelSize: Theme.smallSize
            color: Theme.text3
        }
    }
    background: Rectangle {
        color: Theme.popup          // a solid colour so text stays readable over pictures
        radius: Theme.radius
        border.width: 1
        border.color: Theme.borderStrong
    }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Motion.fast; easing.type: Motion.ease } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Motion.fast; easing.type: Motion.ease } }
}
