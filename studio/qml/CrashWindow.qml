import QtQuick
import QtQuick.Window
import "theme"
import "components"

// "Something went wrong": calm, in the app's style, its own window (it works even if the main window could not be built).
// Nothing is sent and nothing is saved: COPY DETAILS puts the (cleaned) details on the clipboard, that is all.
Window {
    id: box
    width: 560
    height: 400
    minimumWidth: 420
    minimumHeight: 300
    visible: true
    color: Theme.window
    title: qsTr("RedactStudio")
    flags: Qt.Dialog | Qt.WindowTitleHint | Qt.WindowCloseButtonHint
    property bool copied: false

    // This window has its own engine (no `studio` object): the look comes from crash.look(), the same values Main.qml
    // sets. A missing value keeps the Theme default.
    Component.onCompleted: {
        var values = crash.look()
        if (values.font !== undefined) Theme.font = values.font
        if (values.textScale !== undefined) Theme.textScale = values.textScale
        if (values.animations !== undefined) Motion.enabled = values.animations
        if (values.sys !== undefined) Theme.sys = values.sys
        if (values.highContrast !== undefined) Theme.highContrast = values.highContrast
        if (values.dark !== undefined) Theme.dark = values.dark
    }

    Column {
        x: 28
        y: 26
        width: parent.width - 56
        spacing: 12
        Row {
            spacing: 12
            Icon { name: "warning"; size: 22; color: Theme.danger; anchors.verticalCenter: parent.verticalCenter }
            Caps { text: qsTr("Something went wrong"); font.pixelSize: Theme.px(15); anchors.verticalCenter: parent.verticalCenter }
        }
        Txt {
            width: parent.width
            text: qsTr("Your original files are safe: RedactStudio never changes them. If you were saving, that file was not finished. You can close this and try again.")
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            lineHeight: 1.2
        }
        Txt {
            width: parent.width
            text: qsTr("Nothing has been sent anywhere. If you want to report this, COPY DETAILS puts a description on the clipboard, with the names of your files, folders and your user name taken out.")
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            font.pixelSize: Theme.smallSize
            color: Theme.text2
        }
        Rectangle {
            width: parent.width
            height: Math.max(80, box.height - 290)
            radius: Theme.radius
            color: Theme.panel
            border.width: 1
            border.color: Theme.border
            clip: true
            Flickable {
                anchors.fill: parent
                anchors.margins: 12
                contentHeight: detailsText.implicitHeight
                boundsBehavior: Flickable.StopAtBounds
                Txt {
                    id: detailsText
                    width: parent.width
                    text: crash.detailsText
                    wrapMode: Text.WrapAnywhere
                    elide: Text.ElideNone
                    textFormat: Text.PlainText
                    font.pixelSize: Theme.tinySize
                    color: Theme.text3
                    Accessible.name: qsTr("Details")
                }
            }
        }
    }
    Row {
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: 20
        spacing: 12
        QuietButton {
            text: box.copied ? qsTr("Copied") : qsTr("Copy details")
            iconName: box.copied ? "check" : "file"
            onClicked: { crash.copy(); box.copied = true }
        }
        PrimaryButton { text: qsTr("Close"); onClicked: { box.copied = false; crash.close() } }
    }
}
