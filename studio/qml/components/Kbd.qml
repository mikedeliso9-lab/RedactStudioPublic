import QtQuick
import "../theme"

// A shortcut shown as small key caps: "Ctrl K" -> [Ctrl] [K] (macOS: [⌘] [K]).
Row {
    property string keys: ""
    spacing: 3
    Repeater {
        model: keys.length ? ((typeof studio !== "undefined" && studio) ? studio.keyWords(keys) : keys).split(" ") : []  // (no `studio` in the crash window)
        delegate: Rectangle {
            required property string modelData
            height: 18
            width: Math.max(18, cap.implicitWidth + 10)
            radius: Theme.radius - 2
            color: Theme.field
            border.width: 1
            border.color: Theme.border
            Txt {
                id: cap
                anchors.centerIn: parent
                text: modelData
                numbers: true
                font.pixelSize: Theme.px(10)
                color: Theme.text2
            }
        }
    }
}
