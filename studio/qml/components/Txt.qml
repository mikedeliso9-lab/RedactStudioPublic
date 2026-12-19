import QtQuick
import "../theme"

// Body text, in the app's typeface (Theme.font).
Text {
    property bool numbers: false        // tabular figures (numbers and timecodes)
    color: Theme.text
    font.family: Theme.font
    font.pixelSize: Theme.bodySize
    font.features: numbers ? Theme.tabular : ({})
    elide: Text.ElideRight
    verticalAlignment: Text.AlignVCenter
    Accessible.role: Accessible.StaticText
    Accessible.name: text
    // Shortened with "...": the whole text shows on hover (only made when needed)
    property bool fullOnHover: true     // false where something else already shows the whole text
    HoverHandler { id: hoverFull; enabled: parent.truncated && parent.fullOnHover }
    Loader {
        active: hoverFull.hovered && parent.truncated
        anchors.fill: parent
        sourceComponent: FullText { text: parent ? parent.parent.text : "" }
    }
}
