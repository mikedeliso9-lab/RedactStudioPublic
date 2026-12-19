import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Shapes
import "../theme"
import "../components"

// MEDIA: the open files (each shown as it will be saved, never the original).
Panel {
    id: panel
    title: qsTr("Media")
    signal openRequested()
    tools: [
        IconButton { iconName: "plus"; tip: qsTr("Open files"); keys: qsTr("Ctrl O"); box: 24; iconSize: 16; onClicked: panel.openRequested() }
    ]

    ListView {
        id: list
        width: parent.width
        height: parent.height
        implicitHeight: Math.min(contentHeight, 220)
        clip: true
        spacing: 4
        model: workspace.docs
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: AppScrollBar {}
        Accessible.role: Accessible.List
        Accessible.name: qsTr("Open files")
        delegate: Item {
            id: row
            required property var modelData
            width: ListView.view.width - 16   // room for the scroll bar
            height: Math.max(48, rowText.implicitHeight + 12)
            activeFocusOnTab: true
            Keys.onReturnPressed: workspace.select(modelData.id)
            Keys.onEnterPressed: workspace.select(modelData.id)
            Accessible.role: Accessible.ListItem
            Accessible.name: modelData.name
            Accessible.selected: modelData.current
            Rectangle {
                anchors.fill: parent
                radius: Theme.radius
                color: row.modelData.current ? Theme.selected : area.containsMouse ? Theme.hover : "transparent"
                Behavior on color { ColorAnimation { duration: Motion.fast } }
            }
            Rectangle {
                id: thumb
                x: 6
                anchors.verticalCenter: parent.verticalCenter
                width: 52
                height: 36
                radius: Theme.radius - 2
                color: Theme.base
                clip: true
                Image { id: mediaThumb; anchors.fill: parent; source: row.modelData.thumb; fillMode: Image.PreserveAspectCrop; cache: false; retainWhileLoading: true }
                // Until the redacted thumbnail is ready (it is made from the hidden picture, never the original)
                Skeleton { anchors.fill: parent; radius: 0; visible: row.modelData.thumb === "" || mediaThumb.status === Image.Loading }
                Icon {
                    visible: false
                    anchors.centerIn: parent
                    name: row.modelData.kind === "videos" ? "video" : "photo"
                    size: 16
                    color: Theme.text3
                }
                // Being analyzed (or waiting for it): a progress ring over the picture
                Item {
                    visible: row.modelData.analyzing === true
                    anchors.fill: parent
                    Rectangle { anchors.fill: parent; color: Qt.rgba(0, 0, 0, 0.55) }
                    Shape {
                        anchors.centerIn: parent
                        width: 22
                        height: 22
                        ShapePath {
                            strokeColor: Theme.track
                            strokeWidth: 2
                            fillColor: "transparent"
                            PathAngleArc { centerX: 11; centerY: 11; radiusX: 9; radiusY: 9; startAngle: 0; sweepAngle: 360 }
                        }
                        ShapePath {
                            strokeColor: Theme.accent
                            strokeWidth: 2
                            fillColor: "transparent"
                            capStyle: ShapePath.RoundCap
                            PathAngleArc { centerX: 11; centerY: 11; radiusX: 9; radiusY: 9; startAngle: -90; sweepAngle: 360 * (row.modelData.analysisProgress || 0) }
                        }
                    }
                }
            }
            Column {
                id: rowText
                anchors.left: thumb.right
                anchors.leftMargin: 12
                anchors.right: closeBtn.left
                anchors.verticalCenter: parent.verticalCenter
                spacing: 2
                Txt { id: nameText; width: parent.width; text: row.modelData.name; fullOnHover: false; font.pixelSize: Theme.smallSize; color: row.modelData.current ? Theme.text : Theme.text2 }
                Txt {
                    width: parent.width
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                    numbers: true
                    font.pixelSize: Theme.tinySize
                    color: Theme.text3
                    text: row.modelData.kind !== "videos" ? qsTr("Photo")
                        : row.modelData.analyzing ? qsTr("Video  ·  analyzing %1%").arg(Math.floor((row.modelData.analysisProgress || 0) * 100))
                        : row.modelData.needsAnalysis ? qsTr("Video  ·  not analyzed yet")
                        : (row.modelData.proxyProgress >= 0 && row.modelData.proxyProgress < 1) ? qsTr("Video  ·  making a proxy %1%").arg(Math.floor(row.modelData.proxyProgress * 100))
                        : qsTr("Video")
                }
            }
            MouseArea { id: area; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: workspace.select(row.modelData.id) }
            FullText { text: nameText.truncated && area.containsMouse ? row.modelData.name : "" }
            IconButton {
                id: closeBtn
                visible: row.modelData.current && (area.containsMouse || hovered)
                anchors.right: parent.right
                anchors.rightMargin: 4
                anchors.verticalCenter: parent.verticalCenter
                iconName: "close"
                tip: qsTr("Close")
                keys: qsTr("Ctrl W")
                box: 24
                iconSize: 12
                onClicked: workspace.closeCurrent()
            }
            FocusRing { target: row; shown: row.activeFocus }
        }
    }
}
