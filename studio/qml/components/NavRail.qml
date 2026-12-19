import QtQuick
import "../theme"

// The left navigation: Home, Export queue, Guide, Settings, and a quiet privacy line at the bottom.
Rectangle {
    id: rail
    color: Theme.chrome
    Rectangle { anchors { right: parent.right; top: parent.top; bottom: parent.bottom } width: 1; color: Theme.border }
    Accessible.role: Accessible.List
    Accessible.name: qsTr("Navigation")

    Column {
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 12; topMargin: 16 }
        spacing: 2
        NavItem { iconName: "home"; label: qsTr("Home"); screen: "home" }
        NavItem {
            iconName: "queue"; label: qsTr("Export queue"); screen: "queue"
            badge: exportQueue.pending > 0 ? exportQueue.pending : 0
        }
        NavItem { iconName: "guide"; label: qsTr("Guide"); screen: "guide" }
        NavItem { iconName: "settings"; label: qsTr("Settings"); screen: "settings" }
        NavItem { iconName: "shield"; label: qsTr("Privacy"); screen: "privacy" }
        Item { width: 1; height: 8 }
        NavItem {
            iconName: "layers"; label: qsTr("Workspace"); screen: "workspace"
            visible: workspace.hasDoc === true
        }
    }

    Column {
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 16; bottomMargin: 20 }
        spacing: 12
        Icon { name: "shield"; size: 20; color: Theme.text3 }
        Txt {
            width: parent.width
            text: qsTr("Everything stays on this computer. Nothing is uploaded.")
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            font.pixelSize: Theme.smallSize
            lineHeight: 1.25
            color: Theme.text3
        }
    }

    component NavItem: Item {
        id: navItem
        property string iconName
        property string label
        property string screen
        property int badge: 0
        readonly property bool current: studio.screen === screen
        width: parent.width
        height: 36
        activeFocusOnTab: true
        Accessible.role: Accessible.Button
        Accessible.name: label
        Accessible.onPressAction: studio.go(screen)
        Keys.onReturnPressed: studio.go(screen)
        Keys.onEnterPressed: studio.go(screen)
        Keys.onSpacePressed: studio.go(screen)

        Rectangle {
            anchors.fill: parent
            radius: Theme.radius
            color: navItem.current ? Theme.selected : area.pressed ? Theme.pressed : area.containsMouse ? Theme.hover : "transparent"
            Behavior on color { ColorAnimation { duration: Motion.fast } }
        }
        Rectangle {          // the red mark on the current screen
            width: 3
            height: navItem.current ? 16 : 0
            radius: 1.5
            color: Theme.accent
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            Behavior on height { NumberAnimation { duration: Motion.base; easing.type: Motion.ease } }
        }
        Row {
            anchors.left: parent.left
            anchors.leftMargin: 12
            anchors.verticalCenter: parent.verticalCenter
            spacing: 12
            Icon { name: navItem.iconName; size: 20; color: navItem.current ? Theme.text : Theme.text2; anchors.verticalCenter: parent.verticalCenter }
            Txt { text: navItem.label; color: navItem.current ? Theme.text : Theme.text2; anchors.verticalCenter: parent.verticalCenter }
        }
        Rectangle {
            visible: navItem.badge > 0
            anchors.right: parent.right
            anchors.rightMargin: 12
            anchors.verticalCenter: parent.verticalCenter
            height: 18
            width: Math.max(18, badgeText.implicitWidth + 10)
            radius: 9
            color: Theme.accent
            Txt { id: badgeText; anchors.centerIn: parent; text: navItem.badge; numbers: true; font.pixelSize: Theme.px(11); font.bold: true; color: Theme.textOnAccent }
        }
        MouseArea { id: area; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: studio.go(navItem.screen) }
        FocusRing { target: navItem; shown: navItem.activeFocus }
    }
}
