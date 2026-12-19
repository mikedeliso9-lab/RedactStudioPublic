import QtQuick
import "../theme"
import "../components"

// PROPERTIES > CROP (with the Crop tool, or when a crop is set): the box's shape (Free, 16:9, 9:16, 1:1, 4:5), the
// saved size, and RESET (the whole picture). Videos: "Reframe automatically" (engine/reframe.py).
Column {
    id: sec
    property bool toolOn: false
    readonly property var c: workspace.crop
    visible: workspace.hasDoc && (toolOn || c.set === true)
    spacing: 12
    Caps { text: qsTr("Crop"); color: Theme.text2; width: parent.width; wrapMode: Text.Wrap }
    Segmented {
        objectName: "cropAspect"
        width: parent.width
        name: qsTr("Crop shape")
        options: [qsTr("Free"), qsTr("16:9"), qsTr("9:16"), qsTr("1:1"), qsTr("4:5")]
        values: ["free", "16:9", "9:16", "1:1", "4:5"]
        value: sec.c.aspect || "free"
        onPicked: (v) => workspace.setCropAspect(v)
    }
    Txt {
        width: parent.width
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        numbers: true
        font.pixelSize: Theme.smallSize
        color: Theme.text2
        text: sec.c.set === true ? qsTr("Saved size: %1 × %2 pixels").arg(sec.c.outW).arg(sec.c.outH)
                                 : qsTr("No crop: the whole picture is saved.")
    }
    Txt {
        visible: !sec.toolOn && sec.c.set === true
        width: parent.width
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        font.pixelSize: Theme.tinySize
        color: Theme.text3
        text: qsTr("The dark part is not saved. Press \\ to see the result. Choose the Crop tool (X) to change the box.")
    }
    // Videos: the box follows the main people (engine/reframe.py)
    AppSwitch {
        objectName: "reframeSwitch"
        visible: workspace.isVideo && sec.c.set === true && (sec.c.canReframe === true || sec.c.auto === true)
        width: parent.width
        text: qsTr("Reframe automatically")
        checked: sec.c.auto === true
        onToggled: workspace.setReframe(checked)
    }
    Txt {
        visible: workspace.isVideo && sec.c.auto === true
        width: parent.width
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        font.pixelSize: Theme.tinySize
        color: Theme.text3
        text: qsTr("The box follows the main people. Drag it at a frame to correct it from there.")
              + (sec.c.corrections > 0 ? qsTr(" Corrections: %1.").arg(sec.c.corrections) : "")
    }
    Flow {
        width: parent.width
        spacing: 8
        QuietButton { text: qsTr("Reset"); compact: true; enabled: sec.c.set === true; onClicked: workspace.resetCrop()
                      tip: qsTr("The whole picture") }
        QuietButton { visible: sec.c.auto === true && sec.c.corrections > 0; text: qsTr("Remove corrections"); compact: true
                      onClicked: workspace.clearReframeCorrections() }
    }
}
