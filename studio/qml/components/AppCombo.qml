import QtQuick
import QtQuick.Controls.Basic
import "../theme"

// A drop-down list in the app's style (a field, ink text, a chevron; the list opens below).
ComboBox {
    id: control
    implicitHeight: 28
    font.family: Theme.font
    font.pixelSize: Theme.smallSize
    hoverEnabled: true

    background: Rectangle {
        radius: Theme.radius
        color: control.hovered ? Theme.hover : Theme.field
        border.width: 1
        border.color: control.activeFocus || control.popup.visible ? Theme.borderStrong : Theme.border
        FocusRing { target: control; shown: control.visualFocus }
    }
    contentItem: Txt {
        leftPadding: 8
        rightPadding: 28
        text: control.displayText
        font.pixelSize: Theme.smallSize
        color: Theme.text
        verticalAlignment: Text.AlignVCenter
    }
    indicator: Icon {
        name: "chevronDown"
        size: 16
        x: control.width - width - 8
        anchors.verticalCenter: parent.verticalCenter
    }
    delegate: ItemDelegate {
        id: choice
        required property var model
        required property int index
        width: control.width - 8
        height: 28
        highlighted: control.highlightedIndex === index
        contentItem: Txt {
            text: choice.model[control.textRole]
            font.pixelSize: Theme.smallSize
            color: control.currentIndex === choice.index ? Theme.text : Theme.text2
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle { radius: Theme.radius - 2; color: choice.highlighted ? Theme.hover : "transparent" }
    }
    popup: Popup {
        y: control.height + 4
        width: control.width
        implicitHeight: Math.min(contentItem.implicitHeight + 8, 320)
        padding: 4
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: control.popup.visible ? control.delegateModel : null
            currentIndex: control.highlightedIndex
            boundsBehavior: Flickable.StopAtBounds
        }
        background: Rectangle { color: Theme.popup; radius: Theme.radiusPanel; border.width: 1; border.color: Theme.borderStrong }
    }
}
