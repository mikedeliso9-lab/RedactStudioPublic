import QtQuick
import QtQuick.Layouts
import "../theme"
import "../components"

// Home: "Cover faces before you share", two big choices (PICK PHOTOS, PICK VIDEO), a sample to try, and RECENT
// (saved copies only, never originals, with their neutral names). Projects show here in Advanced.
Item {
    id: home
    signal openRequested(string kind)

    // Files dragged anywhere onto Home
    DropArea {
        id: drop
        anchors.fill: parent
        keys: ["text/uri-list"]
        onDropped: (d) => { if (d.hasUrls) { studio.openUrls(d.urls); d.acceptProposedAction() } }
    }
    DropOverlay {
        anchors.fill: parent
        shown: drop.containsDrag
        title: qsTr("Drop to open")
        line: studio.advanced ? qsTr("One file opens to review. Several go to the export queue.")
                              : qsTr("Your photos and videos open so you can check each one.")
    }

    Flickable {
        id: scroll
        anchors.fill: parent
        contentHeight: column.height + 96
        boundsBehavior: Flickable.StopAtBounds
        clip: true

        Column {
            id: column
            x: Math.max(40, (scroll.width - width) / 2)
            y: 48
            width: Math.min(960, scroll.width - 80)
            spacing: 0

            Txt {
                text: studio.brand("tagline")
                color: Theme.text
                font.pixelSize: Math.max(Theme.px(26), Math.min(Theme.px(40), column.width / 18))   // fits narrow windows
                font.bold: true
                width: column.width
                wrapMode: Text.WordWrap
                elide: Text.ElideNone
                lineHeight: 1.05
                Accessible.role: Accessible.Heading
            }
            Item { width: 1; height: 12 }
            Txt {
                text: qsTr("Blur, pixelate or cover faces with a sticker before you post photos and videos. Location and other hidden data are removed too. Everything stays on this computer.")
                color: Theme.text2
                font.pixelSize: Theme.px(16)
                width: parent.width
                wrapMode: Text.WordWrap
                elide: Text.ElideNone
                lineHeight: 1.15
            }
            Item { width: 1; height: 32 }

            // Two big choices; one under the other when the window is narrow or the text is big
            GridLayout {
                width: parent.width
                columns: width >= Theme.px(260) * 2 + 20 ? 2 : 1
                columnSpacing: 20
                rowSpacing: 20
                HomeCard {
                    objectName: "pickPhotos"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    iconName: "photo"
                    title: qsTr("Pick photos")
                    detail: qsTr("One or many. JPG, PNG, HEIC, WEBP or BMP.")
                    keys: qsTr("Ctrl O")
                    onActivated: home.openRequested("photos")
                }
                HomeCard {
                    objectName: "pickVideo"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    iconName: "video"
                    title: qsTr("Pick a video")
                    detail: qsTr("MP4, MOV, MKV, AVI or M4V. Faces are followed as they move.")
                    onActivated: home.openRequested("videos")
                }
            }
            Item { width: 1; height: 12 }
            Txt {
                text: qsTr("You can also drop files anywhere on this window.")
                color: Theme.text3
                font.pixelSize: Theme.smallSize
                width: parent.width
                wrapMode: Text.WordWrap
                elide: Text.ElideNone
            }

            // Try a sample: a photo and a video with drawn faces, bundled with the app
            Item { width: 1; height: 24 }
            Flow {
                width: parent.width
                spacing: 12
                Txt { text: qsTr("New here? Try it on a sample:"); color: Theme.text2; height: 28; verticalAlignment: Text.AlignVCenter }
                QuietButton {
                    text: qsTr("Sample photo")
                    iconName: "photo"
                    compact: true
                    tip: qsTr("A photo with drawn faces and made-up location data")
                    onClicked: studio.openSample("photos")
                }
                QuietButton {
                    text: qsTr("Sample video")
                    iconName: "video"
                    compact: true
                    tip: qsTr("Ten seconds, two drawn people walking")
                    onClicked: studio.openSample("videos")
                }
            }

            // Projects (.redact, Advanced): their names only; opening one asks for its password
            Item { width: 1; height: 32; visible: studio.advanced && projects.recent.length > 0 }
            Flow {
                objectName: "recentProjects"
                visible: studio.advanced && projects.recent.length > 0
                width: parent.width
                spacing: 12
                Caps { text: qsTr("Projects"); color: Theme.text2; height: 28; verticalAlignment: Text.AlignVCenter }
                Repeater {
                    model: projects.recent
                    delegate: QuietButton {
                        required property var modelData
                        text: modelData.name
                        iconName: "layers"
                        compact: true
                        tip: qsTr("Open this project (it asks for its password)")
                        onClicked: projects.openRecent(modelData.index)
                    }
                }
            }

            Item { width: 1; height: 36 }
            Flow {
                width: parent.width
                spacing: 12
                Caps { text: qsTr("Recently saved"); color: Theme.text; height: 28; verticalAlignment: Text.AlignVCenter }
                Txt {
                    height: 28
                    verticalAlignment: Text.AlignVCenter
                    text: qsTr("Only the covered copies. Your originals never show here.")
                    font.pixelSize: Theme.smallSize
                    color: Theme.text3
                }
                QuietButton {
                    text: qsTr("Open folder")
                    iconName: "folder"
                    compact: true
                    onClicked: studio.openFolder("library")
                }
            }
            Item { width: 1; height: 12 }

            Flow {
                width: parent.width
                spacing: 12
                Repeater {
                    model: studio.recents
                    delegate: RecentTile {
                        required property var modelData
                        item: modelData
                    }
                }
                // While the saved copies are being found: four placeholder tiles
                Repeater {
                    model: studio.recentsLoading && studio.recents.length === 0 ? 4 : 0
                    delegate: Skeleton { width: 176; height: 156; radius: Theme.radiusPanel }
                }
            }
            Rectangle {
                visible: studio.recents.length === 0 && !studio.recentsLoading
                width: parent.width
                height: emptyCol.implicitHeight + 48
                radius: Theme.radiusCard
                color: "transparent"
                border.width: 1
                border.color: Theme.border
                Column {
                    id: emptyCol
                    anchors.centerIn: parent
                    width: parent.width - 48
                    spacing: 8
                    Icon { name: "layers"; size: 22; color: Theme.text3; anchors.horizontalCenter: parent.horizontalCenter }
                    Txt { text: qsTr("Photos and videos you save show up here."); color: Theme.text3; width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; elide: Text.ElideNone }
                }
            }
        }
    }

    // ---------- a big choice card that lifts on hover ----------
    component HomeCard: Item {
        id: card
        property string iconName
        property string title
        property string detail
        property string keys: ""
        signal activated()
        implicitHeight: Math.max(Theme.px(150), cardText.implicitHeight + 120)
        activeFocusOnTab: true
        Accessible.role: Accessible.Button
        Accessible.name: title
        Accessible.description: detail
        Accessible.onPressAction: activated()
        Keys.onReturnPressed: activated()
        Keys.onEnterPressed: activated()
        Keys.onSpacePressed: activated()
        readonly property bool hot: area.containsMouse

        Rectangle {
            id: face
            width: parent.width
            height: parent.height
            y: card.hot ? -Motion.lift : 0
            radius: Theme.radiusCard
            color: card.hot ? Theme.ac(0.08) : Theme.panel
            border.width: card.hot ? 2 : 1
            border.color: card.hot ? Theme.accent : Theme.border
            Behavior on y { NumberAnimation { duration: Motion.base; easing.type: Motion.ease } }
            Behavior on color { ColorAnimation { duration: Motion.base; easing.type: Motion.ease } }
            Rectangle {
                id: badge
                x: 24
                y: 24
                width: 52
                height: 52
                radius: 26
                color: Theme.accent
                Icon { anchors.centerIn: parent; name: card.iconName; size: 24; color: Theme.textOnAccent }
            }
            Column {
                id: cardText
                x: 24
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 20
                width: parent.width - 48
                spacing: 4
                Txt { text: card.title; font.pixelSize: Theme.px(20); font.bold: true; width: parent.width; wrapMode: Text.Wrap; elide: Text.ElideNone }
                Txt { text: card.detail; color: Theme.text2; font.pixelSize: Theme.smallSize; width: parent.width; wrapMode: Text.WordWrap; elide: Text.ElideNone }
            }
            Kbd { visible: card.keys.length > 0; keys: card.keys; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 20 }
            Icon {
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.margins: 20
                name: "chevronRight"
                size: 20
                color: card.hot ? Theme.accent : Theme.text3
            }
        }
        MouseArea {
            id: area
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: card.activated()
        }
        FocusRing { target: card; r: Theme.radiusCard; shown: card.activeFocus }
    }

    // ---------- one saved result ----------
    component RecentTile: Item {
        id: tile
        property var item
        width: 176
        height: 156
        activeFocusOnTab: true
        Accessible.role: Accessible.Button
        Accessible.name: item.name + (item.kind === "videos" ? qsTr(", video") : qsTr(", photo"))
        Keys.onReturnPressed: studio.openFile(item.path)
        Keys.onEnterPressed: studio.openFile(item.path)
        readonly property bool hot: tileArea.containsMouse

        Rectangle {
            width: parent.width
            height: parent.height
            y: tile.hot ? -Motion.lift : 0
            radius: Theme.radiusPanel
            color: tile.hot ? Theme.hover : Theme.panel
            border.width: 1
            border.color: tile.hot ? Theme.borderStrong : Theme.border
            Behavior on y { NumberAnimation { duration: Motion.base; easing.type: Motion.ease } }
            Behavior on color { ColorAnimation { duration: Motion.base } }
            Rectangle {
                x: 8; y: 8
                width: parent.width - 16
                height: 108
                radius: Theme.radius
                color: Theme.canvas
                clip: true
                Image {
                    anchors.fill: parent
                    source: tile.item.thumb
                    fillMode: Image.PreserveAspectCrop
                    cache: false
                    asynchronous: true
                    sourceSize.width: 320
                    sourceSize.height: 220
                }
                Rectangle {
                    visible: tile.item.kind === "videos"
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    anchors.margins: 8
                    width: 24; height: 24; radius: 12
                    color: Theme.shade(0.7)
                    Icon { anchors.centerIn: parent; name: "play"; size: 12; color: Theme.markShown }
                }
            }
            Txt {
                x: 12
                y: 124
                width: parent.width - 24
                text: tile.item.name
                numbers: true
                font.pixelSize: Theme.smallSize
                color: Theme.text2
            }
        }
        MouseArea {
            id: tileArea
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            acceptedButtons: Qt.LeftButton | Qt.RightButton
            onClicked: (m) => m.button === Qt.RightButton ? studio.showInFolder(tile.item.path) : studio.openFile(tile.item.path)
        }
        Tip { text: tile.item.name + "\n" + qsTr("Click to open. Right-click to show it in its folder."); shown: tile.hot }
        FocusRing { target: tile; r: Theme.radiusPanel; shown: tile.activeFocus }
    }
}
