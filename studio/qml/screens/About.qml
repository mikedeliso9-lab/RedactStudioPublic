import QtQuick
import "../theme"
import "../components"

// ABOUT: the name, the version, what the app does and how it keeps things private, that it is open source (its
// licence and project page, from studio/brand.py) and the notices of the parts it is built with.
Item {
    Flickable {
        id: scroll
        anchors.fill: parent
        contentHeight: col.height + 96
        boundsBehavior: Flickable.StopAtBounds
        clip: true
        Column {
            id: col
            x: 56
            y: 44
            width: Math.min(660, scroll.width - 112)
            spacing: 20

            Row {
                spacing: 16
                Image {
                    source: studio.logoUrl()
                    width: 56
                    height: 56
                    fillMode: Image.PreserveAspectFit
                    sourceSize.height: 112
                    mipmap: true
                    anchors.verticalCenter: parent.verticalCenter
                    Accessible.ignored: true
                }
                Column {
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 2
                    Txt { text: studio.brand("name"); font.pixelSize: Theme.px(30); font.bold: true; Accessible.role: Accessible.Heading }
                    Txt { text: qsTr("Version %1").arg(studio.version()); numbers: true; color: Theme.text3; font.pixelSize: Theme.smallSize }
                }
            }
            Txt { text: studio.brand("tagline"); color: Theme.text2; font.pixelSize: Theme.px(16); width: parent.width; wrapMode: Text.WordWrap; elide: Text.ElideNone }

            Repeater {
                model: [
                    [qsTr("What it does"), qsTr("RedactStudio finds the faces in your photos and videos and covers them: with a blur, pixels, a solid shape or a sticker. You choose which faces stay visible. Then it saves a covered copy for you to share.")],
                    [qsTr("Private by design"), qsTr("Everything happens on this computer. Nothing is uploaded, and the app never connects to the internet. Every saved copy has its hidden data removed: location, camera, device, date and time. Your original files are never changed.")],
                    [qsTr("Always check"), qsTr("Detection can miss faces that are very small, turned away or partly hidden, so always check before you share.")],
                    [qsTr("Open source"), studio.brand("licence").length ? qsTr("RedactStudio is open source, under the %1.").arg(studio.brand("licence"))
                                                                         : qsTr("RedactStudio is open source.")]
                ]
                delegate: Column {
                    required property var modelData
                    width: col.width
                    spacing: 8
                    Caps { text: modelData[0]; color: Theme.text }
                    Txt { width: parent.width; text: modelData[1]; wrapMode: Text.WordWrap; elide: Text.ElideNone; lineHeight: 1.2; color: Theme.text2 }
                }
            }
            Column {
                width: parent.width
                spacing: 4
                Txt { text: qsTr("Project page (type it into your browser):"); font.pixelSize: Theme.smallSize; color: Theme.text3 }
                TextEdit {
                    objectName: "projectPage"
                    text: studio.brand("projectPage")
                    readOnly: true
                    selectByMouse: true
                    color: Theme.text
                    selectionColor: Theme.accent
                    selectedTextColor: Theme.textOnAccent
                    font.family: Theme.font
                    font.pixelSize: Theme.bodySize
                    width: parent.width
                    wrapMode: TextEdit.WrapAnywhere
                    height: Math.max(24, contentHeight)
                    verticalAlignment: TextEdit.AlignVCenter
                    Accessible.role: Accessible.StaticText
                    Accessible.name: qsTr("Project page: %1").arg(text)
                }
            }
            Flow {
                width: parent.width
                spacing: 12
                QuietButton { text: qsTr("Third-party notices"); iconName: "file"; onClicked: studio.go("licences") }
                QuietButton { text: qsTr("Privacy"); iconName: "shield"; onClicked: studio.go("privacy") }
                QuietButton { text: qsTr("Open the RedactStudio folder"); iconName: "folder"; onClicked: studio.openFolder("library") }
            }
            Txt {
                width: parent.width
                wrapMode: Text.WordWrap
                elide: Text.ElideNone
                text: studio.brand("copyright") + "  ·  " + qsTr("The lettering is Nunito (SIL Open Font License). Stickers from Noto Emoji (Apache License 2.0).")
                font.pixelSize: Theme.smallSize
                color: Theme.text3
            }
        }
    }
}
