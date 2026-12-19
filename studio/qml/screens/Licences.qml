import QtQuick
import "../theme"
import "../components"

// About > LICENCES: every bundled component, its licence and the full licence texts (THIRD-PARTY-NOTICES.txt).
Item {
    id: page
    property var paragraphs: []
    property bool loaded: false
    onVisibleChanged: if (visible && !loaded) { paragraphs = studio.notices(); loaded = true }

    Item {
        id: head
        anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: 56; rightMargin: 56; topMargin: 44 }
        height: headCol.implicitHeight   // grows with bigger text and a narrow window (the words wrap)
        Column {
            id: headCol
            width: parent.width
            spacing: 8
            QuietButton { text: qsTr("Back to About"); iconName: "chevronLeft"; compact: true; onClicked: studio.go("about") }
            Caps { text: qsTr("Licences"); font.pixelSize: Theme.px(24) }
            Txt {
                text: qsTr("RedactStudio is built with the open-source parts below. Each keeps its own licence; the full texts follow the list.")
                width: parent.width
                wrapMode: Text.Wrap
                elide: Text.ElideNone
                color: Theme.text2
                font.pixelSize: Theme.smallSize
            }
        }
    }
    ListView {
        id: list
        anchors { left: parent.left; right: parent.right; top: head.bottom; bottom: parent.bottom; leftMargin: 56; rightMargin: 40; topMargin: 16; bottomMargin: 24 }
        clip: true
        model: page.paragraphs
        spacing: 12
        boundsBehavior: Flickable.StopAtBounds
        cacheBuffer: 2000
        reuseItems: true
        activeFocusOnTab: true
        Keys.onDownPressed: flick(0, -800)
        Keys.onUpPressed: flick(0, 800)
        Accessible.role: Accessible.Document
        Accessible.name: qsTr("Licences")
        delegate: Txt {
            required property string modelData
            width: list.width - 16
            text: modelData
            wrapMode: Text.WrapAnywhere
            elide: Text.ElideNone
            textFormat: Text.PlainText
            font.pixelSize: Theme.smallSize
            color: modelData.startsWith("-----") || /^\d+\. /.test(modelData) ? Theme.text : Theme.text2
            lineHeight: 1.15
        }
    }
    // Outside the list (the list clips what it draws), so the ring shows at its edge
    FocusRing { target: list; anchors.fill: list; shown: list.activeFocus }
}
