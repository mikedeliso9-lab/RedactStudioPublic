import QtQuick
import "../theme"
import "../components"

// The right side: PROPERTIES, and for videos also TRANSCRIPT and TEXT STYLE as tabs. Pictures show PROPERTIES only.
Rectangle {
    id: rightSide
    objectName: "rightPanel"
    color: Theme.chrome
    property int tab: 0
    property string tool: "select"   // (the workspace's tool: PROPERTIES shows CROP with the Crop tool)
    readonly property bool tabbed: workspace.isVideo
    readonly property int current: tabbed ? tab : 0
    readonly property alias transcript: transcriptPanel
    function show(name) { tab = ["properties", "transcript", "style"].indexOf(name) }
    Rectangle { anchors { left: parent.left; top: parent.top; bottom: parent.bottom } width: 1; color: Theme.border; z: 2 }

    Row {
        id: tabs
        visible: rightSide.tabbed
        x: 1
        width: parent.width - 1
        height: visible ? 36 : 0
        Accessible.role: Accessible.PageTabList
        Repeater {
            model: [qsTr("Properties"), qsTr("Transcript"), qsTr("Text style")]
            delegate: Item {
                id: tabItem
                required property string modelData
                required property int index
                readonly property bool on: rightSide.current === index
                width: tabs.width / 3
                height: 36
                activeFocusOnTab: true
                Accessible.role: Accessible.PageTab
                Accessible.name: modelData
                Accessible.selected: on
                Keys.onSpacePressed: rightSide.tab = index
                Keys.onReturnPressed: rightSide.tab = index
                Keys.onEnterPressed: rightSide.tab = index
                Keys.onLeftPressed: rightSide.tab = Math.max(0, rightSide.tab - 1)
                Keys.onRightPressed: rightSide.tab = Math.min(2, rightSide.tab + 1)
                Caps {
                    // a narrow panel: closer letters and, if still needed, a smaller size (never overlapping)
                    anchors.centerIn: parent
                    width: parent.width - 8
                    horizontalAlignment: Text.AlignHCenter
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: 9
                    font.letterSpacing: tabItem.width < 120 ? 0.6 : Theme.titleSpacing
                    text: tabItem.modelData
                    color: tabItem.on ? Theme.text : (tabArea.containsMouse ? Theme.text2 : Theme.text3)
                }
                Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: tabItem.on ? 2 : 1; color: tabItem.on ? Theme.accent : Theme.border }
                FocusRing { target: tabItem; shown: tabItem.activeFocus }
                MouseArea { id: tabArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: rightSide.tab = tabItem.index }
            }
        }
    }

    PropertiesPanel {
        anchors { left: parent.left; right: parent.right; top: tabs.bottom; bottom: parent.bottom }
        tool: rightSide.tool
        visible: rightSide.current === 0
        showTitle: !rightSide.tabbed
    }
    TranscriptPanel {
        id: transcriptPanel
        anchors { left: parent.left; leftMargin: 1; right: parent.right; top: tabs.bottom; bottom: parent.bottom }
        visible: rightSide.current === 1
    }
    TextStylePanel {
        anchors { left: parent.left; leftMargin: 1; right: parent.right; top: tabs.bottom; bottom: parent.bottom }
        visible: rightSide.current === 2
    }
}
