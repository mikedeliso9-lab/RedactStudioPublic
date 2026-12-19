import QtQuick
import QtQuick.Shapes
import "../theme"

// A thin line icon from Icons.qml. The stroke stays Theme.iconStroke pixels wide at every size.
Item {
    id: root
    property string name
    property color color: Theme.text
    property real size: 18
    implicitWidth: size
    implicitHeight: size

    Shape {
        width: 24
        height: 24
        anchors.centerIn: parent
        scale: root.size / 24
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: root.color
            strokeWidth: Theme.iconStroke * 24 / root.size
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathSvg { path: Icons.paths[root.name] || "" }
        }
    }
}
