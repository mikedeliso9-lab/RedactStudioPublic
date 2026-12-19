import QtQuick
import QtQuick.Templates as T
import "../theme"

// The whole text of a Txt / Caps that is shortened with "...", shown on hover (they load it only when needed).
// Built from plain Text, not Txt: Txt uses this.
T.ToolTip {
    id: tip
    visible: text.length > 0
    delay: 450
    timeout: 8000
    y: parent ? parent.height + 6 : 0
    x: parent ? Math.min(0, parent.width - implicitWidth) : 0
    margins: 8                          // kept inside the window
    padding: 8
    leftPadding: 12
    rightPadding: 12
    implicitWidth: Math.min(full.implicitWidth, 480) + leftPadding + rightPadding
    implicitHeight: full.implicitHeight + topPadding + bottomPadding
    contentItem: Text {
        id: full
        text: tip.text
        width: Math.min(implicitWidth, 480)
        wrapMode: Text.Wrap
        color: Theme.text
        font.family: Theme.font
        font.pixelSize: Theme.smallSize
    }
    background: Rectangle { color: Theme.popup; radius: Theme.radius; border.width: 1; border.color: Theme.borderStrong }
}
