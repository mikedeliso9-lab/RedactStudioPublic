import QtQuick
import QtQuick.Window

// Resizing the frameless window from its edges and corners (Windows' own resize).
Item {
    id: edges
    property int grip: 6
    z: 1000

    component Edge: MouseArea {
        property int sides
        hoverEnabled: true
        enabled: edges.enabled
        onPressed: Window.window.startSystemResize(sides)
    }
    Edge { sides: Qt.LeftEdge; cursorShape: Qt.SizeHorCursor; x: 0; y: edges.grip; width: edges.grip; height: parent.height - 2 * edges.grip }
    Edge { sides: Qt.RightEdge; cursorShape: Qt.SizeHorCursor; x: parent.width - edges.grip; y: edges.grip; width: edges.grip; height: parent.height - 2 * edges.grip }
    Edge { sides: Qt.TopEdge; cursorShape: Qt.SizeVerCursor; x: edges.grip; y: 0; width: parent.width - 2 * edges.grip; height: 3 }
    Edge { sides: Qt.BottomEdge; cursorShape: Qt.SizeVerCursor; x: edges.grip; y: parent.height - edges.grip; width: parent.width - 2 * edges.grip; height: edges.grip }
    Edge { sides: Qt.LeftEdge | Qt.TopEdge; cursorShape: Qt.SizeFDiagCursor; x: 0; y: 0; width: edges.grip; height: edges.grip }
    Edge { sides: Qt.RightEdge | Qt.TopEdge; cursorShape: Qt.SizeBDiagCursor; x: parent.width - edges.grip; y: 0; width: edges.grip; height: edges.grip }
    Edge { sides: Qt.LeftEdge | Qt.BottomEdge; cursorShape: Qt.SizeBDiagCursor; x: 0; y: parent.height - edges.grip; width: edges.grip; height: edges.grip }
    Edge { sides: Qt.RightEdge | Qt.BottomEdge; cursorShape: Qt.SizeFDiagCursor; x: parent.width - edges.grip; y: parent.height - edges.grip; width: edges.grip; height: edges.grip }
}
