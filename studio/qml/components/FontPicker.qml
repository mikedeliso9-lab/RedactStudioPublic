import QtQuick
import QtQuick.Controls.Basic
import "../theme"

// The font picker: a searchable list, every font name shown in its own font with a live sample of the caption
// text; categories, Favorites and Recent; the fonts installed on this computer only when asked (listed locally).
Item {
    id: root
    property string family: "Nunito"
    property string sample: qsTr("Your caption looks like this")
    signal picked(string family)
    function openPopup() { pickerPopup.open() }
    implicitHeight: 28
    implicitWidth: 240
    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: qsTr("Font, ") + family
    Keys.onReturnPressed: pickerPopup.open()
    Keys.onEnterPressed: pickerPopup.open()
    Keys.onSpacePressed: pickerPopup.open()

    property var favorites: studio.pref("font_favorites") || []
    property var recent: studio.pref("font_recent") || []
    function choose(f) {
        recent = [f].concat(recent.filter(x => x !== f)).slice(0, 6)
        studio.setPref("font_recent", recent)
        root.picked(f)
    }
    function toggleFavorite(f) {
        favorites = favorites.indexOf(f) >= 0 ? favorites.filter(x => x !== f) : favorites.concat([f])
        studio.setPref("font_favorites", favorites)
    }

    Rectangle {
        id: button
        anchors.fill: parent
        radius: Theme.radius
        color: area.containsMouse ? Theme.hover : Theme.field
        border.width: 1
        border.color: root.activeFocus ? Theme.borderStrong : Theme.border
        Text {
            anchors { left: parent.left; right: chev.left; verticalCenter: parent.verticalCenter; leftMargin: 8; rightMargin: 8 }
            text: root.family
            font.family: root.family
            font.pixelSize: Theme.px(15)
            color: Theme.text
            elide: Text.ElideRight
        }
        Icon { id: chev; name: "chevronDown"; size: 16; anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } }
        MouseArea { id: area; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: pickerPopup.open() }
    }
    FocusRing { target: button; shown: root.activeFocus }

    Popup {
        id: pickerPopup
        parent: Overlay.overlay
        width: 360
        height: Math.min(560, (parent ? parent.height : 700) - 40)
        x: Math.max(8, Math.min((parent ? parent.width : 800) - width - 8, root.mapToItem(null, 0, 0).x - width + root.width))
        y: Math.max(8, Math.min((parent ? parent.height : 600) - height - 8, root.mapToItem(null, 0, 0).y + root.height + 4))
        padding: 12
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        property string category: "All"
        property bool installed: false
        property var all: styleStudio.fonts(installed)
        onOpened: { search.text = ""; search.forceActiveFocus() }
        background: Rectangle { color: Theme.popup; radius: Theme.radiusPanel; border.width: 1; border.color: Theme.borderStrong }
        contentItem: Column {
            spacing: 8
            TextField {
                id: search
                width: 336
                height: 32
                placeholderText: qsTr("Search fonts")
                color: Theme.text
                placeholderTextColor: Theme.text3
                font.family: Theme.font
                font.pixelSize: Theme.bodySize
                background: Rectangle { color: Theme.field; radius: Theme.radius; border.width: 1; border.color: search.activeFocus ? Theme.borderStrong : Theme.border }
                Accessible.name: qsTr("Search fonts")
                Keys.onDownPressed: list.forceActiveFocus()
            }
            Flow {
                id: chips
                width: 336
                spacing: 4
                Repeater {
                    model: ["All", "Favorites", "Recent", "Sans", "Serif", "Display", "Mono", "Handwritten"].concat(pickerPopup.installed ? ["Installed"] : [])
                    delegate: Rectangle {
                        required property string modelData
                        width: chip.implicitWidth + 16
                        height: 24
                        radius: 12
                        color: pickerPopup.category === modelData ? Theme.ink : (chipArea.containsMouse ? Theme.hover : Theme.field)
                        activeFocusOnTab: true
                        Accessible.role: Accessible.Button
                        Accessible.name: modelData
                        Keys.onSpacePressed: pickerPopup.category = modelData
                        FocusRing { target: parent; shown: parent.activeFocus; r: 12 }
                        Txt { id: chip; anchors.centerIn: parent; text: qsTr(parent.modelData); font.pixelSize: Theme.tinySize; color: pickerPopup.category === parent.modelData ? Theme.base : Theme.text2 }
                        MouseArea { id: chipArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: pickerPopup.category = parent.modelData }
                    }
                }
            }
            ListView {
                id: list
                objectName: "fontList"
                width: 336
                height: pickerPopup.availableHeight - search.height - chips.height - installedSwitch.height - 3 * 8
                clip: true
                spacing: 4
                activeFocusOnTab: true
                keyNavigationEnabled: true
                highlightFollowsCurrentItem: true
                model: pickerPopup.all.filter(f => {
                    const q = search.text.toLowerCase()
                    if (q && f.family.toLowerCase().indexOf(q) < 0) return false
                    if (pickerPopup.category === "All") return true
                    if (pickerPopup.category === "Favorites") return root.favorites.indexOf(f.family) >= 0
                    if (pickerPopup.category === "Recent") return root.recent.indexOf(f.family) >= 0
                    return f.category === pickerPopup.category
                })
                Keys.onReturnPressed: if (currentItem) { root.choose(currentItem.family); pickerPopup.close() }
                Keys.onEnterPressed: if (currentItem) { root.choose(currentItem.family); pickerPopup.close() }
                delegate: Rectangle {
                    id: row
                    required property var modelData
                    required property int index
                    readonly property string family: modelData.family
                    width: list.width
                    height: sampleText.y + sampleText.height + 8      // grows with the text size
                    radius: Theme.radius
                    color: ListView.isCurrentItem && list.activeFocus ? Theme.selected : rowArea.containsMouse ? Theme.hover
                         : root.family === modelData.family ? Theme.selected : "transparent"
                    Accessible.role: Accessible.ListItem
                    Accessible.name: modelData.family
                    Text {
                        id: familyText
                        x: 10; y: 6
                        width: parent.width - 52
                        text: row.modelData.family
                        font.family: row.modelData.family
                        font.pixelSize: Theme.px(16)
                        color: Theme.text
                        elide: Text.ElideRight
                    }
                    Text {
                        id: sampleText
                        x: 10
                        y: familyText.y + familyText.height + 4
                        width: parent.width - 52
                        text: root.sample
                        font.family: row.modelData.family
                        font.pixelSize: Theme.px(13)
                        color: Theme.text2
                        elide: Text.ElideRight
                    }
                    MouseArea { id: rowArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: { root.choose(row.modelData.family); pickerPopup.close() } }
                    // the sample (your caption in this font) is one line: the whole of it on hover
                    FullText { text: sampleText.truncated && rowArea.containsMouse ? root.sample : "" }
                    IconButton {  // favourite: shown for favourites, and on the row under the pointer
                        visible: checked || rowArea.containsMouse || hovered || row.ListView.isCurrentItem
                        anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter }
                        iconName: "check"
                        checkable: true
                        checked: root.favorites.indexOf(row.modelData.family) >= 0
                        tip: checked ? qsTr("Remove from Favorites") : qsTr("Add to Favorites")
                        box: 24
                        iconSize: 16
                        onClicked: root.toggleFavorite(row.modelData.family)
                    }
                }
            }
            AppSwitch {
                width: parent.width
                id: installedSwitch
                text: qsTr("Fonts installed on this computer")
                checked: pickerPopup.installed
                onToggled: { pickerPopup.installed = checked; if (checked) pickerPopup.category = "Installed" }
            }
        }
    }
}
