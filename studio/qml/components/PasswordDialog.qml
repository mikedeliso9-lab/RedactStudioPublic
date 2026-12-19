import QtQuick
import QtQuick.Controls.Basic
import "../theme"

// The password of a project. mode "new": the password twice, with the warning that it can't be recovered;
// "open" / "restore": once. message: why it is asked again (a calm sentence) or "". Esc or CANCEL: nothing happens.
Popup {
    id: dialog
    objectName: "passwordDialog"
    property string mode: "open"
    property string name
    property string message
    readonly property bool making: mode === "new"
    readonly property bool matches: !making || first.text === second.text
    readonly property bool usable: first.text.length >= (making ? 8 : 1) && matches
    property bool answered: false
    signal accepted(string password)
    signal cancelled()

    function ask(m, n, msg) {
        mode = m
        name = n
        message = msg
        first.text = ""
        second.text = ""
        answered = false
        open()
    }
    function finish() {
        if (!usable) return
        const password = first.text
        first.text = ""
        second.text = ""
        answered = true
        close()
        accepted(password)
    }

    parent: Overlay.overlay
    x: (parent.width - width) / 2
    y: (parent.height - height) / 2
    width: 440
    padding: 20
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape
    onOpened: first.forceActiveFocus()
    onClosed: { first.text = ""; second.text = ""; if (!answered) cancelled() }   // CANCEL and Esc
    background: Rectangle { color: Theme.popup; radius: Theme.radiusPanel; border.width: 1; border.color: Theme.borderStrong }
    contentItem: Column {
        spacing: 16
        Caps {
            text: dialog.making ? qsTr("Protect the project with a password")
                  : dialog.mode === "restore" ? qsTr("Restore a saved project") : qsTr("Open the project")
        }
        Txt {
            width: 400
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            color: Theme.text2
            text: dialog.making
                  ? qsTr("The project is encrypted with this password. Nobody can open it without the password, and RedactStudio does not keep it. If you forget it, the project is lost.")
                  : dialog.mode === "restore"
                    ? qsTr("Your last work on a saved project can be restored. Type the password of that project.")
                    : qsTr("Type the password of %1.").arg(dialog.name)
        }
        Field { id: first; label: qsTr("Password"); onSubmitted: dialog.making ? second.forceActiveFocus() : dialog.finish() }
        Field { id: second; visible: dialog.making; label: qsTr("Type it again"); onSubmitted: dialog.finish() }
        Txt {
            width: 400
            visible: text.length > 0
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            color: Theme.text
            text: dialog.message.length ? dialog.message
                  : dialog.making && first.text.length > 0 && first.text.length < 8 ? qsTr("Use at least 8 characters.")
                  : dialog.making && second.text.length > 0 && !dialog.matches ? qsTr("The two passwords are not the same.")
                  : ""
        }
        Row {
            spacing: 12
            PrimaryButton {
                text: dialog.making ? qsTr("Save project") : dialog.mode === "restore" ? qsTr("Restore") : qsTr("Open")
                enabled: dialog.usable
                onClicked: dialog.finish()
            }
            QuietButton { text: qsTr("Cancel"); onClicked: dialog.close() }
        }
    }

    component Field: Rectangle {
        property alias text: input.text
        property string label
        signal submitted()
        function forceActiveFocus() { input.forceActiveFocus() }
        width: 400
        height: 32
        radius: Theme.radius
        color: Theme.field
        border.width: 1
        border.color: input.activeFocus ? Theme.borderStrong : Theme.border
        TextInput {
            id: input
            anchors.fill: parent
            anchors.leftMargin: 12
            anchors.rightMargin: 12
            verticalAlignment: Text.AlignVCenter
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.bodySize
            selectionColor: Theme.accent
            selectedTextColor: Theme.textOnAccent
            echoMode: TextInput.Password
            passwordMaskDelay: 0
            maximumLength: 256
            onAccepted: parent.submitted()
            Accessible.role: Accessible.EditableText
            Accessible.name: parent.label
            Accessible.passwordEdit: true
            Txt { visible: input.text.length === 0; text: parent.parent.label; color: Theme.textDisabled; anchors.verticalCenter: parent.verticalCenter }
        }
    }
}
