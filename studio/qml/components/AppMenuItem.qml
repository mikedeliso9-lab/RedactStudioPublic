import QtQuick
import QtQuick.Controls.Basic
import "../theme"

// One row of an AppMenu: 30 px high, the text on the left. A checkable row that is checked shows a tick on the right.
MenuItem {
    id: row
    implicitHeight: 30
    leftPadding: 8
    rightPadding: checkable ? 32 : 8
    implicitWidth: Math.ceil(rowFont.advanceWidth(row.text)) + leftPadding + rightPadding
    FontMetrics { id: rowFont; font.family: Theme.font; font.pixelSize: Theme.bodySize }

    background: Rectangle {
        radius: Theme.radius
        color: !row.enabled ? "transparent" : row.down ? Theme.pressed : row.highlighted ? Theme.hover : "transparent"
    }
    contentItem: Item {
        Txt {
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: row.text
            elide: Text.ElideNone
            font.pixelSize: Theme.bodySize
            color: row.enabled ? Theme.text : Theme.textDisabled
        }
        Icon {
            visible: row.checkable && row.checked
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            name: "check"
            size: 16
            color: Theme.accent
        }
    }
}
