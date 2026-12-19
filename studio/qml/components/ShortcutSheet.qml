import QtQuick
import QtQuick.Controls.Basic
import "../theme"

// Ctrl + /: every keyboard shortcut, grouped (from the same list as the menus and Ctrl K), plus mouse and keys.
Popup {
    id: sheet
    property var commands: []
    // Simple mode: the advanced commands, groups and rows (marked advanced: true) are left out
    readonly property var groups: {
        const out = []
        for (const menu of ["File", "Edit", "View", "Go", "Help"]) {
            const rows = commands.filter(c => c.menu === menu && c.keys.length > 0 && (studio.advanced || !c.advanced))
            if (rows.length) out.push({ title: menuTitle(menu), rows: rows })
        }
        out.push({ title: qsTr("Mouse and keyboard"), rows: [
            { label: qsTr("Zoom in and out around the pointer"), keys: qsTr("Wheel") },
            { label: qsTr("Move a zoomed picture"), keys: qsTr("Drag an empty part") },
            { label: qsTr("Move it from anywhere on it"), keys: qsTr("Space + drag") },
            { label: qsTr("Move it with the middle button"), keys: qsTr("Middle button + drag") },
            { label: qsTr("Move it sideways"), keys: qsTr("Shift + wheel") },
            { label: qsTr("Move it (Shift: bigger steps)"), keys: qsTr("Alt ← → ↑ ↓") },
            { label: qsTr("Zoom in / out (picture clicked)"), keys: "+ −" },
            { label: qsTr("Fit / actual size (picture clicked)"), keys: "0 1" },
            { label: qsTr("Fit"), keys: qsTr("Double-click an empty part") },
            { label: qsTr("Trackpad: move / zoom"), keys: qsTr("Two fingers / pinch") },
            { label: qsTr("Timeline: move through the video"), keys: qsTr("Shift + wheel"), advanced: true },
            { label: qsTr("Timeline: zoom"), keys: qsTr("Ctrl + wheel"), advanced: true },
            { label: qsTr("Hold to reveal the original (3 s at most)"), keys: "H" },
            { label: qsTr("Move between controls"), keys: qsTr("Tab") },
            { label: qsTr("Back through the controls"), keys: qsTr("Shift Tab") },
            { label: qsTr("Press the control in focus"), keys: qsTr("Enter") },
            { label: qsTr("Change a number by one step"), keys: "↑ ↓" },
            { label: qsTr("Close a panel or this list"), keys: qsTr("Esc") },
            { label: qsTr("Analyze the video (ANALYZE screen)"), keys: qsTr("Enter") } ] })
        out.push({ title: qsTr("Caption box"), advanced: true, rows: [
            { label: qsTr("Move the box 1 pixel (Shift: 10)"), keys: "← → ↑ ↓" },
            { label: qsTr("Change the size of the box"), keys: qsTr("Alt ← → ↑ ↓") },
            { label: qsTr("Make the text grow with the box"), keys: qsTr("Alt + drag a square") },
            { label: qsTr("Turn in steps of 15 degrees"), keys: qsTr("Shift + drag the round handle") },
            { label: qsTr("Move without snapping"), keys: qsTr("Ctrl + drag") },
            { label: qsTr("Straight again"), keys: qsTr("Double-click the round handle") },
            { label: qsTr("Let the box go"), keys: qsTr("Esc") } ] })
        out.push({ title: qsTr("Areas"), advanced: true, rows: [
            { label: qsTr("Draw a circle or a square"), keys: qsTr("Shift + drag") },
            { label: qsTr("Go to the next area or face"), keys: qsTr("Tab") },
            { label: qsTr("Move the area 1 pixel (Shift: 10)"), keys: "← → ↑ ↓" },
            { label: qsTr("Change its size"), keys: qsTr("Alt ← → ↑ ↓") },
            { label: qsTr("Turn it 1 degree (Shift: 15)"), keys: qsTr("Ctrl ← → ↑ ↓") },
            { label: qsTr("Keep the proportions while resizing"), keys: qsTr("Shift + drag a square") },
            { label: qsTr("Resize from the centre"), keys: qsTr("Alt + drag a square") },
            { label: qsTr("Oval / Rectangle"), keys: "O  R" },
            { label: qsTr("Duplicate the area"), keys: qsTr("Ctrl D") },
            { label: qsTr("Delete the area"), keys: qsTr("Delete") },
            { label: qsTr("Split the video (or the selected area) at the playhead"), keys: "S" },
            { label: qsTr("Remove the marked or selected part of the video"), keys: qsTr("Shift Delete") },
            { label: qsTr("Move without snapping"), keys: qsTr("Ctrl + drag") },
            { label: qsTr("Let the area go"), keys: qsTr("Esc") } ] })
        return studio.advanced ? out : out.filter(g => !g.advanced).map(g => ({ title: g.title, rows: g.rows.filter(r => !r.advanced) }))
    }
    // The translated menu name (the commands carry it); the key itself is never shown
    function menuTitle(key) { const c = commands.find(x => x.menu === key); return c ? c.menuName : key }
    function toggle() { opened ? close() : open() }

    parent: Overlay.overlay
    modal: true
    focus: true
    width: Math.min(860, parent ? parent.width - 80 : 860)
    height: Math.min(640, parent ? parent.height - 80 : 640)
    x: parent ? (parent.width - width) / 2 : 0
    y: parent ? (parent.height - height) / 2 : 0
    padding: 0
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    Overlay.modal: Rectangle { color: Theme.scrim }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Motion.base; easing.type: Motion.ease } }
    exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: Motion.fast } }
    background: Rectangle { color: Theme.popup; radius: Theme.radiusCard; border.width: 1; border.color: Theme.borderStrong }

    contentItem: Item {
        Accessible.role: Accessible.Dialog
        Accessible.name: qsTr("Keyboard shortcuts")
        Item {
            id: head
            width: parent.width
            height: 58
            Caps { x: 24; anchors.verticalCenter: parent.verticalCenter; text: qsTr("Keyboard shortcuts"); font.pixelSize: Theme.px(13) }
            IconButton { anchors.right: parent.right; anchors.rightMargin: 12; anchors.verticalCenter: parent.verticalCenter; iconName: "close"; tip: qsTr("Close"); keys: qsTr("Esc"); onClicked: sheet.close() }
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.border }
        }
        Flickable {
            anchors { top: head.bottom; left: parent.left; right: parent.right; bottom: parent.bottom; margins: 20 }
            contentHeight: sheetFlow.height
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            Flow {
                id: sheetFlow
                width: parent.width
                spacing: 24
                Repeater {
                    model: sheet.groups
                    delegate: Column {
                        required property var modelData
                        width: sheetFlow.width < 640 ? sheetFlow.width : (sheetFlow.width - 24) / 2   // one column when narrow
                        spacing: 8
                        Caps { text: modelData.title; color: Theme.text2; bottomPadding: 4 }
                        Repeater {
                            model: modelData.rows
                            delegate: Item {
                                required property var modelData
                                width: parent.width
                                height: Math.max(24, rowLabel.implicitHeight + 4, keysChip.height)   // the words wrap
                                Txt { id: rowLabel; text: modelData.label; font.pixelSize: Theme.smallSize; width: parent.width - keysChip.width - 10; wrapMode: Text.Wrap; elide: Text.ElideNone; anchors.verticalCenter: parent.verticalCenter }
                                Kbd { id: keysChip; keys: modelData.keys; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter }
                                Accessible.role: Accessible.StaticText
                                Accessible.name: qsTr("%1: %2").arg(modelData.label).arg(studio.keyWords(modelData.keys))
                            }
                        }
                    }
                }
            }
        }
    }
}
