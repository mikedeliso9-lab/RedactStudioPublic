import QtQuick
import "../theme"
import "../components"

// The left tool strip: Select, Add area, Crop, Hand, Zoom; Hold to reveal (the eye); Settings at the bottom.
Rectangle {
    id: strip
    property string tool: "select"
    signal toolPicked(string tool)
    color: Theme.chrome
    Rectangle { anchors { right: parent.right; top: parent.top; bottom: parent.bottom } width: 1; color: Theme.border }
    Accessible.role: Accessible.ToolBar
    Accessible.name: qsTr("Tools")

    Column {
        anchors.horizontalCenter: parent.horizontalCenter
        y: 10
        spacing: 4
        Tool { name: "select"; iconName: "select"; tip: qsTr("Select: click a face to redact or show it"); keys: "V" }
        Tool { name: "area"; iconName: "area"; tip: qsTr("Add area: drag on a photo to redact it"); keys: "R"; enabled: !workspace.isVideo }
        Tool { name: "crop"; iconName: "crop"; tip: qsTr("Crop: drag the box; its shape in PROPERTIES"); keys: "X" }
        Tool { name: "hand"; iconName: "hand"; tip: qsTr("Hand: drag to move the picture"); keys: "G" }
        Tool { name: "zoom"; iconName: "zoom"; tip: qsTr("Zoom: click to zoom in, Alt-click to zoom out"); keys: "Z" }
        Rectangle { width: 24; height: 1; color: Theme.border; anchors.horizontalCenter: parent.horizontalCenter }
        // Hold to reveal: shows the original while held, 3 seconds at most
        IconButton {
            id: reveal
            iconName: "eye"
            tip: workspace.revealLocked ? qsTr("Let go, then hold again") : qsTr("Hold to reveal the original (3 s at most)")
            keys: "H"
            enabled: workspace.hasDoc
            checked: workspace.revealing
            activeFill: Theme.ink
            onPressed: workspace.revealStart()
            onReleased: workspace.revealEnd()
            onCanceled: workspace.revealEnd()
            // Never left on: let go anywhere (also dragged off the button), hidden or switched off while held
            onPressedChanged: if (!pressed) workspace.stop_reveal()
            onVisibleChanged: if (!visible) workspace.stop_reveal()
            onEnabledChanged: if (!enabled) workspace.stop_reveal()
        }
    }
    IconButton {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 12
        iconName: "settings"
        tip: qsTr("Settings")
        keys: qsTr("Ctrl ,")
        onClicked: studio.go("settings")
    }

    component Tool: IconButton {
        property string name
        checked: strip.tool === name
        onClicked: strip.toolPicked(name)
        Accessible.checkable: true
        Accessible.checked: checked
    }
}
