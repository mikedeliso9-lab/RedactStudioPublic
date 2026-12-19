import QtQuick
import QtQuick.Controls.Basic
import "../theme"

// A question before a change that can't be undone: a title, what will happen, CANCEL and the main action.
// Esc or CANCEL closes it with nothing changed.
Popup {
    id: confirm
    property string title
    property string text
    property string confirmText
    property string cancelText: qsTr("Cancel")
    signal accepted()
    signal cancelled()  // the second button (its words may be a real choice, e.g. "Discard")
    signal dismissed()  // closed with nothing chosen: Esc or a click outside (never the same as the second button)
    property bool answered: false  // a button was chosen
    parent: Overlay.overlay
    x: (parent.width - width) / 2
    y: (parent.height - height) / 2
    width: 420
    padding: 20
    modal: true
    focus: true
    onOpened: { answered = false; okButton.forceActiveFocus() }
    onClosed: { if (!answered) confirm.dismissed() }
    background: Rectangle { color: Theme.popup; radius: Theme.radiusPanel; border.width: 1; border.color: Theme.borderStrong }
    contentItem: Column {
        spacing: 16
        Caps { text: confirm.title }
        Txt { width: 380; text: confirm.text; wrapMode: Text.WordWrap; elide: Text.ElideNone; color: Theme.text2 }
        Row {
            spacing: 12
            PrimaryButton {
                id: okButton
                text: confirm.confirmText
                onClicked: { confirm.answered = true; confirm.close(); confirm.accepted() }
                Keys.onReturnPressed: clicked()
                Keys.onEnterPressed: clicked()
            }
            QuietButton { text: confirm.cancelText; onClicked: { confirm.answered = true; confirm.close(); confirm.cancelled() } }
        }
    }
}
