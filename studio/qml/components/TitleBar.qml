import QtQuick
import QtQuick.Window
import "../theme"

// The window's own title bar. Home and the other screens: logo + REDACTSTUDIO. Workspace: also the File / Edit /
// View / Help menus, "Search commands  Ctrl K" in the middle and EXPORT on the right. Drag it to move the window
// (Windows snapping works); double-click to maximize. macOS: the menus are in the menu bar (MacMenuBar.qml).
Rectangle {
    id: bar
    property bool workspaceMode: false
    signal paletteRequested()
    signal command(string id)
    height: Theme.titleBarHeight
    color: Theme.chrome

    Rectangle { anchors { left: parent.left; right: parent.right; bottom: parent.bottom } height: 1; color: Theme.border }

    // Moving the window
    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton
        onPressed: Window.window.startSystemMove()
        onDoubleClicked: Window.window.toggleMaximized()
    }

    // Logo and name: goes Home
    Item {
        id: brandMark
        x: 14
        height: parent.height
        width: brandRow.implicitWidth + 12
        Rectangle {
            anchors.fill: parent
            anchors.topMargin: 8
            anchors.bottomMargin: 8
            radius: Theme.radius
            color: brandArea.containsMouse ? Theme.hover : "transparent"
            Behavior on color { ColorAnimation { duration: Motion.fast } }
        }
        Row {
            id: brandRow
            x: 6
            anchors.verticalCenter: parent.verticalCenter
            spacing: 12
            Image {
                source: studio.logoUrl()
                width: 24
                height: 24
                fillMode: Image.PreserveAspectFit
                sourceSize.height: 48
                smooth: true
                mipmap: true
                anchors.verticalCenter: parent.verticalCenter
            }
            Caps {
                text: studio.brand("name")
                font.pixelSize: Theme.px(15)
                anchors.verticalCenter: parent.verticalCenter
            }
        }
        MouseArea {
            id: brandArea
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: studio.go("home")
        }
        activeFocusOnTab: true
        Keys.onReturnPressed: studio.go("home")
        Keys.onEnterPressed: studio.go("home")
        Keys.onSpacePressed: studio.go("home")
        FocusRing { target: brandMark; shown: brandMark.activeFocus }
        Accessible.role: Accessible.Button
        Accessible.name: qsTr("RedactStudio, go to Home")
    }

    // Menus (workspace)
    Row {
        id: menus
        visible: bar.workspaceMode && !studio.nativeMenus()
        width: visible ? implicitWidth : 0   // (hidden: no room taken, so the search bar can sit in the middle)
        anchors.left: brandMark.right
        anchors.leftMargin: 12
        anchors.verticalCenter: parent.verticalCenter
        spacing: 2
        Repeater {
            model: studio.menuNames()
            delegate: MenuButton {
                required property string modelData
                menuName: modelData
                onCommand: (id) => bar.command(id)
            }
        }
    }

    // The search box sits in the middle when it fits between the menus and EXPORT (bigger text makes the menus wider)
    readonly property bool roomy: (bar.width - search.width) / 2 >= menus.x + menus.width + 12
                                  && (bar.width + search.width) / 2 <= actions.x - 12
    // Search commands (Ctrl K); a search button when the window is narrow
    IconButton {
        visible: bar.workspaceMode && !bar.roomy && studio.advanced   // (Simple mode: no command search, see Main.qml)
        anchors.left: menus.right
        anchors.leftMargin: 8
        anchors.verticalCenter: parent.verticalCenter
        iconName: "search"
        tip: qsTr("Search commands")
        keys: qsTr("Ctrl K")
        onClicked: bar.paletteRequested()
    }
    Rectangle {
        id: search
        visible: bar.workspaceMode && bar.roomy && studio.advanced
        width: Math.min(420, bar.width * 0.3)
        height: 28
        anchors.centerIn: parent
        radius: Theme.radius
        color: searchArea.containsMouse ? Theme.hover : Theme.field
        border.width: 1
        border.color: searchArea.containsMouse ? Theme.borderStrong : Theme.border
        Behavior on color { ColorAnimation { duration: Motion.fast } }
        Row {
            anchors.left: parent.left
            anchors.leftMargin: 12
            anchors.verticalCenter: parent.verticalCenter
            spacing: 8
            Icon { name: "search"; size: 16; color: Theme.text3; anchors.verticalCenter: parent.verticalCenter }
            Txt { text: qsTr("Search commands"); font.pixelSize: Theme.smallSize; color: Theme.text3; anchors.verticalCenter: parent.verticalCenter }
        }
        Kbd { keys: qsTr("Ctrl K"); anchors.right: parent.right; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter }
        MouseArea {
            id: searchArea
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: bar.paletteRequested()
        }
        activeFocusOnTab: true
        Keys.onReturnPressed: bar.paletteRequested()
        Keys.onEnterPressed: bar.paletteRequested()
        Keys.onSpacePressed: bar.paletteRequested()
        FocusRing { target: search; shown: search.activeFocus }
        Accessible.role: Accessible.Button
        Accessible.name: studio.keyWords(qsTr("Search commands, Control K"))
        Accessible.onPressAction: bar.paletteRequested()
    }

    Row {
        id: actions
        anchors.right: windowButtons.left
        anchors.rightMargin: 12
        anchors.verticalCenter: parent.verticalCenter
        spacing: 12
        PrimaryButton {
            visible: bar.workspaceMode && studio.advanced   // (simple mode: Save is in the review panel)
            text: qsTr("Export")
            iconName: "drop"
            enabled: workspace.hasDoc === true
            onClicked: bar.command("export")
        }
    }

    // Minimize, maximize / restore, close
    Row {
        id: windowButtons
        anchors.right: parent.right
        anchors.top: parent.top
        height: parent.height
        WindowButton { iconName: "minimize"; tip: qsTr("Minimize"); onClicked: Window.window.showMinimized() }
        WindowButton {
            iconName: Window.window && Window.window.visibility === Window.Maximized ? "restore" : "maximize"
            tip: Window.window && Window.window.visibility === Window.Maximized ? qsTr("Restore") : qsTr("Maximize")
            onClicked: Window.window.toggleMaximized()
        }
        WindowButton { iconName: "close"; tip: qsTr("Close"); danger: true; onClicked: Window.window.close() }
    }

    component WindowButton: IconButton {
        id: windowButton
        property bool danger: false
        box: 0
        width: 46
        height: bar.height
        iconSize: 16
        // On the red of Close the icon turns white (it stayed dark on red before)
        tint: danger && (hovered || down) ? Theme.textOnDanger : Theme.text
        background: Rectangle {
            color: parent.down ? (parent.danger ? Theme.danger : Theme.pressed)
                 : parent.hovered ? (parent.danger ? Theme.danger : Theme.hover) : "transparent"
            Behavior on color { ColorAnimation { duration: Motion.fast } }
            FocusRing { target: windowButton }   // keyboard focus, as on every other control
        }
    }
}
