import QtQuick
import QtQuick.Layouts
import "../theme"

// A panel: a title in bold caps (11 px, 1.8 px apart), optional tools on the right, then its content.
Rectangle {
    id: panel
    property string title: ""
    property alias tools: toolRow.data
    default property alias content: body.data
    property int padding: 12
    color: Theme.panel
    radius: Theme.radiusPanel
    border.width: 1
    border.color: Theme.border
    implicitHeight: head.height + body.implicitHeight + padding * 2 + 6
    Accessible.role: Accessible.Grouping
    Accessible.name: title

    Item {
        id: head
        x: panel.padding
        y: panel.padding - 2
        width: parent.width - panel.padding * 2
        height: 20
        Caps { text: panel.title; color: Theme.text2; anchors.verticalCenter: parent.verticalCenter }
        Row { id: toolRow; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; spacing: 4 }
    }
    Item {
        id: body
        x: panel.padding
        y: head.y + head.height + 8
        width: parent.width - panel.padding * 2
        height: parent.height - y - panel.padding
        implicitHeight: childrenRect.height
    }
}
