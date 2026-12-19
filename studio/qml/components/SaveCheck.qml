import QtQuick
import "../theme"

// Before SAVE (Simple mode): "Check every face is covered". The picture zooms to each redacted face in turn (videos:
// at the moment that face is biggest), drawn exactly as it will be saved. Small faces and faces the app is less sure
// of say "Look closely at this one." The last step says what is removed, then the person saves.
// The width is set by the screen that shows it (WorkspaceScreen).
Rectangle {
    id: check
    objectName: "saveCheck"
    property var items: []
    property int step: 0                // 0..items.length - 1: a face; items.length: the summary
    readonly property bool onSummary: step >= items.length
    readonly property var item: onSummary ? null : items[step]
    readonly property bool photo: !workspace.isVideo
    readonly property string stepSentence: onSummary ? qsTr("Ready to save.")
        : item && item.check ? qsTr("Face %1 of %2. %3. Look closely at this one.").arg(step + 1).arg(items.length).arg(item.why)
        : qsTr("Face %1 of %2.").arg(step + 1).arg(items.length)

    signal zoomTo(real x, real y, real w, real h)
    signal fitAsked()
    signal addAsked()
    signal finished()
    signal cancelled()

    // Opens the check. No faces: nothing to check, so the picture is saved at once.
    function begin() {
        items = workspace.checkItems()
        if (items.length === 0) { finished(); return }
        step = 0
        visible = true
        show()
    }
    function show() {
        if (onSummary) fitAsked()
        else {
            workspace.checkGo(step)                  // videos: moves to the face's frame
            zoomTo(item.x, item.y, item.w, item.h)
        }
        primary.forceActiveFocus(Qt.TabFocusReason)
    }
    function next() { if (step < items.length) { step++; show() } }
    function back() { if (step > 0) { step--; show() } }
    function close() { visible = false; fitAsked() }     // back to the whole picture
    function cancel() { close(); cancelled() }
    function save() { close(); finished() }
    function addCover() { close(); addAsked() }

    visible: false
    height: col.implicitHeight + 40
    radius: Theme.radiusCard
    color: Theme.popup
    border.width: 1
    border.color: Theme.border
    Accessible.role: Accessible.Dialog
    Accessible.name: stepSentence
    Keys.onRightPressed: next()
    Keys.onLeftPressed: back()
    Keys.onEscapePressed: cancel()
    onVisibleChanged: if (visible) fadeIn.restart()
    NumberAnimation { id: fadeIn; target: check; property: "opacity"; from: 0; to: 1; duration: Motion.base; easing.type: Motion.ease }

    Column {
        id: col
        x: 20
        y: 20
        width: parent.width - 40
        spacing: 12

        Txt {
            width: parent.width
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            font.pixelSize: Theme.px(16)
            font.bold: true
            Accessible.role: Accessible.Heading
            text: check.onSummary ? qsTr("Ready to save") : qsTr("Check every face is covered")
        }

        // ---------- one face ----------
        Txt {
            visible: !check.onSummary
            numbers: true
            color: Theme.text3
            font.pixelSize: Theme.smallSize
            text: qsTr("Face %1 of %2").arg(check.step + 1).arg(check.items.length)
        }
        Txt {
            visible: !check.onSummary && workspace.isVideo
            width: parent.width
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            text: check.item ? check.item.label : ""
        }
        Txt {
            visible: !check.onSummary
            width: parent.width
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            color: Theme.text2
            text: qsTr("This face is redacted. Check that nobody can recognise it.")
        }
        Rectangle {
            visible: check.item !== null && check.item.check === true
            width: parent.width
            height: checkCol.implicitHeight + 16
            radius: Theme.radius
            color: Theme.ac(0.14)
            border.width: 1
            border.color: Theme.accent
            Column {
                id: checkCol
                x: 12
                y: 8
                width: parent.width - 24
                spacing: 4
                Row {
                    width: parent.width
                    spacing: 8
                    Icon { name: "info"; size: 16; color: Theme.accent }
                    Txt {
                        width: parent.width - 24
                        wrapMode: Text.WordWrap
                        elide: Text.ElideNone
                        font.bold: true
                        text: check.item ? check.item.why : ""
                    }
                }
                Txt {
                    width: parent.width
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                    color: Theme.text2
                    text: qsTr("Look closely at this one.")
                }
            }
        }

        // ---------- the summary ----------
        Column {
            visible: check.onSummary
            width: parent.width
            spacing: 8
            Repeater {
                model: [
                    check.items.length === 1 ? qsTr("You checked 1 face.") : qsTr("You checked %1 faces.").arg(check.items.length),
                    qsTr("Location and hidden data are removed."),
                    qsTr("Saved on this computer. Nothing is uploaded.")
                ]
                delegate: Row {
                    required property string modelData
                    required property int index
                    width: col.width
                    spacing: 8
                    Icon { name: "check"; size: 16; color: Theme.accent; anchors.verticalCenter: parent.verticalCenter }
                    Txt { text: modelData; width: parent.width - 24; wrapMode: Text.WordWrap; elide: Text.ElideNone }
                }
            }
        }

        // ---------- buttons ----------
        Flow {
            width: parent.width
            spacing: 8
            QuietButton {
                objectName: "saveCheckCancel"
                text: qsTr("Cancel")
                onClicked: check.cancel()
                Keys.onReturnPressed: click()
                Keys.onEnterPressed: click()
            }
            QuietButton {
                objectName: "saveCheckMissed"
                visible: check.photo
                text: qsTr("Missed one? Add a cover")
                iconName: "plus"
                onClicked: check.addCover()
                Keys.onReturnPressed: click()
                Keys.onEnterPressed: click()
            }
            QuietButton {
                objectName: "saveCheckBack"
                visible: check.step > 0
                text: qsTr("Back")
                onClicked: check.back()
                Keys.onReturnPressed: click()
                Keys.onEnterPressed: click()
            }
            PrimaryButton {
                id: primary
                objectName: "saveCheckNext"
                text: check.onSummary ? qsTr("Save")
                    : check.step === check.items.length - 1 ? qsTr("Looks good") : qsTr("Next face")
                onClicked: check.onSummary ? check.save() : check.next()
                Keys.onReturnPressed: click()
                Keys.onEnterPressed: click()
            }
        }
    }
}
