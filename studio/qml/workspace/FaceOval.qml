import QtQuick
import QtQuick.Shapes
import "../theme"
import "../components"

// One face's outline: the oval really covered. Solid accent = hidden, dashed white = shown.
// Hover: a soft ring and a small label.
Item {
    id: face
    property var oval
    property real k: 1
    property bool hovered: false
    property bool keyFocused: false          // chosen with the keyboard (arrows on the picture)
    readonly property bool hidden: oval.hidden
    readonly property bool labelled: hovered || keyFocused
    readonly property real rx: oval.rx * k
    readonly property real ry: oval.ry * k
    x: oval.cx * k - rx
    y: oval.cy * k - ry
    width: rx * 2
    height: ry * 2
    rotation: oval.angle
    transformOrigin: Item.Center
    Accessible.role: Accessible.Button
    Accessible.name: oval.label + (hidden ? qsTr(", redacted") : qsTr(", shown")) + (oval.range ? qsTr(", ") + oval.range : "")
    Accessible.description: hidden ? qsTr("Press Space to show this face") : qsTr("Press Space to redact this face")

    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        // The soft hover ring
        ShapePath {
            strokeColor: face.hovered ? Theme.fg(0.22) : "transparent"
            strokeWidth: 9
            fillColor: "transparent"
            PathAngleArc { centerX: face.rx; centerY: face.ry; radiusX: face.rx; radiusY: face.ry; startAngle: 0; sweepAngle: 360 }
        }
        // The keyboard focus ring: an white line just outside the outline
        ShapePath {
            strokeColor: face.keyFocused ? Theme.markShown : "transparent"
            strokeWidth: Theme.focusWidth
            fillColor: "transparent"
            PathAngleArc { centerX: face.rx; centerY: face.ry; radiusX: face.rx + 6; radiusY: face.ry + 6; startAngle: 0; sweepAngle: 360 }
        }
        ShapePath {
            strokeColor: face.hidden ? Theme.markCovered : Theme.markShown
            strokeWidth: face.hidden ? 2.25 : 1.5
            strokeStyle: face.hidden ? ShapePath.SolidLine : ShapePath.DashLine
            dashPattern: [4, 3]
            fillColor: "transparent"
            PathAngleArc { centerX: face.rx; centerY: face.ry; radiusX: face.rx; radiusY: face.ry; startAngle: 0; sweepAngle: 360 }
        }
    }

    // The label, upright, above the oval
    Rectangle {
        visible: face.labelled
        rotation: -face.oval.angle
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.top
        anchors.bottomMargin: 8
        width: labelText.implicitWidth + 18
        height: 22
        radius: 11
        color: face.hidden ? Theme.markCovered : Theme.markShown
        Txt {
            id: labelText
            anchors.centerIn: parent
            text: face.oval.label + (face.hidden ? qsTr("  ·  redacted") : qsTr("  ·  shown")) + (face.oval.range ? qsTr("  ·  ") + face.oval.range : "")
                  + (face.oval.kind === "detected" ? "" : face.keyFocused
                     ? (face.hidden ? qsTr("  ·  Space to show") : qsTr("  ·  Space to redact"))
                     : (face.hidden ? qsTr("  ·  click to show") : qsTr("  ·  click to redact")))
            font.pixelSize: Theme.tinySize
            color: face.hidden ? Theme.markEdge : Theme.markEdge
        }
    }
}
