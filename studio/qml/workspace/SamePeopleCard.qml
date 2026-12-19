import QtQuick
import "../theme"
import "../components"

// SAME PERSON? (FACES, videos): people the app thinks are one person seen again (lost and found, scene cuts;
// engine/identity.py, worked out on this computer). The first person's face, then the faces that may be the same
// person, each checked; click a face to uncheck it, or its label to go to it. MERGE CHECKED merges the checked ones
// and keeps the unchecked ones apart; NONE OF THESE keeps them all apart. One History step either way. The biggest
// group first; the next one shows when this one is answered. Never two people on screen at the same time.
// Keyboard: Tab reaches each face and each label; Space or Enter unchecks a face or goes to a label.
Rectangle {
    id: card
    objectName: "samePeopleCard"
    readonly property var group: workspace.isVideo && workspace.samePeople.length > 0 ? workspace.samePeople[0] : null
    property var unchecked: ({})  // face id -> true
    onGroupChanged: unchecked = ({})
    readonly property int checkedCount: group ? group.others.filter(o => !unchecked[o.id]).length : 0
    visible: group !== null
    width: parent.width
    height: visible ? body.height + 24 : 0
    radius: Theme.radius
    color: Theme.panel
    border.width: 1
    border.color: Theme.borderStrong
    Accessible.role: Accessible.Grouping
    Accessible.name: group ? qsTr("Same person? %1 may also be %2 other people").arg(group.label).arg(group.others.length) : ""

    component Face: Column {
        id: face
        property var person
        property bool isFirst: false
        readonly property bool checked: isFirst || !card.unchecked[person.id]
        // Unchecks or checks this face (the first person's face never changes)
        function toggle() {
            if (face.isFirst) return
            const u = Object.assign({}, card.unchecked)
            if (u[face.person.id]) delete u[face.person.id]; else u[face.person.id] = true
            card.unchecked = u
        }
        spacing: 4
        Item {
            width: 56
            height: 56
            Rectangle {
                id: thumb
                anchors.fill: parent
                radius: Theme.radius
                color: Theme.chrome
                border.width: face.checked && !face.isFirst ? 2 : 1
                border.color: face.isFirst ? Theme.borderStrong : face.checked ? Theme.ink : Theme.border
                opacity: face.checked ? 1 : 0.45
                clip: true
                Image {
                    anchors.fill: parent
                    anchors.margins: 2
                    source: face.person.thumb
                    visible: face.person.thumb !== ""
                    fillMode: Image.PreserveAspectCrop
                    cache: false
                    asynchronous: true
                }
                Rectangle {  // the check
                    visible: !face.isFirst && face.checked
                    anchors { right: parent.right; bottom: parent.bottom; margins: 3 }
                    width: 16; height: 16; radius: 8
                    color: Theme.ink
                    Icon { anchors.centerIn: parent; name: "check"; size: 12; color: Theme.base }
                }
                MouseArea {
                    anchors.fill: parent
                    enabled: !face.isFirst
                    cursorShape: face.isFirst ? Qt.ArrowCursor : Qt.PointingHandCursor
                    onClicked: face.toggle()
                }
                activeFocusOnTab: !face.isFirst
                Keys.onSpacePressed: face.toggle()
                Keys.onReturnPressed: face.toggle()
                Keys.onEnterPressed: face.toggle()
                Accessible.role: face.isFirst ? Accessible.Graphic : Accessible.CheckBox
                Accessible.checkable: !face.isFirst
                Accessible.checked: face.checked
                Accessible.name: face.person.label + (face.isFirst ? "" : qsTr(", %1% alike").arg(face.person.alike))
            }
            // The focus ring sits outside the thumbnail (which clips its picture), so it is drawn beside it
            FocusRing { target: thumb; anchors.fill: thumb; shown: thumb.activeFocus }
        }
        Item {
            width: 56
            height: labelText.implicitHeight
            Txt {
                id: labelText
                text: face.person.label
                width: 56
                font.pixelSize: Theme.tinySize
                color: Theme.text2
                activeFocusOnTab: true
                Keys.onSpacePressed: workspace.seek(face.person.first, false)
                Keys.onReturnPressed: workspace.seek(face.person.first, false)
                Keys.onEnterPressed: workspace.seek(face.person.first, false)
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: workspace.seek(face.person.first, false)
                }
                Accessible.role: Accessible.Button
                Accessible.name: qsTr("Go to %1").arg(face.person.label)
            }
            FocusRing { target: labelText; anchors.fill: labelText; shown: labelText.activeFocus }
        }
    }

    Column {
        id: body
        x: 12
        y: 12
        width: parent.width - 24
        spacing: 12
        Txt { text: qsTr("Same person?"); font.pixelSize: Theme.smallSize; width: parent.width }
        Txt {
            width: parent.width
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            text: card.group ? qsTr("These may also be %1. Click a face that is someone else to uncheck it.").arg(card.group.label) : ""
            font.pixelSize: Theme.tinySize
            color: Theme.text3
        }
        Row {
            spacing: 12
            Face { person: card.group ? card.group : { id: "", thumb: "", label: "", first: 0 }; isFirst: true }
            Rectangle { width: 1; height: 56; color: Theme.border }
        }
        Flow {
            width: parent.width
            spacing: 8
            Repeater {
                model: card.group ? card.group.others : []
                delegate: Face {
                    required property var modelData
                    person: modelData
                }
            }
        }
        Flow {
            width: parent.width
            spacing: 8
            QuietButton {
                text: card.group && card.checkedCount === card.group.others.length ? qsTr("Merge all") : qsTr("Merge checked")
                compact: true
                enabled: card.checkedCount > 0
                onClicked: workspace.mergeGroup(card.group.id,
                    card.group.others.filter(o => !card.unchecked[o.id]).map(o => o.id),
                    card.group.others.filter(o => card.unchecked[o.id]).map(o => o.id))
            }
            QuietButton {
                text: qsTr("None of these")
                compact: true
                onClicked: workspace.mergeGroup(card.group.id, [], card.group.others.map(o => o.id))
            }
        }
        Txt {
            visible: workspace.samePeople.length > 1
            text: qsTr("%1 more to check").arg(workspace.samePeople.length - 1)
            numbers: true
            font.pixelSize: Theme.tinySize
            color: Theme.text3
        }
    }
}
