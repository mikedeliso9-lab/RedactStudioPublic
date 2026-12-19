import QtQuick
import QtQuick.Window

// The splash, shown before anything heavy is loaded: the icon settles in with a soft spring and a slim bar slides
// while the app loads. Plain QtQuick only (no theme singletons, so it is ready at once): its few colours are the
// Theme's, passed from Python (splashDark: the dark palette). Animations off in the system: shown still.
Window {
    id: splash
    width: 420
    height: 260
    visible: true
    color: splashDark ? "#121619" : "#f4f6f7"
    flags: Qt.SplashScreen | Qt.FramelessWindowHint
    title: qsTr("RedactStudio")
    readonly property color ink: splashDark ? "#e9eef0" : "#14212a"
    readonly property color accent: splashDark ? "#3ec9b8" : "#0b7268"
    readonly property color track: splashDark ? Qt.rgba(233 / 255, 238 / 255, 240 / 255, 0.16) : Qt.rgba(20 / 255, 33 / 255, 42 / 255, 0.12)
    readonly property bool moving: splashMotion

    Rectangle { anchors.fill: parent; color: "transparent"; border.width: 1; border.color: splash.track }

    Image {
        id: logo
        width: 84
        height: 84
        anchors.horizontalCenter: parent.horizontalCenter
        y: 52
        source: splashLogo
        sourceSize.width: 168
        sourceSize.height: 168
        mipmap: true
        scale: splash.moving ? 0.9 : 1.0
        opacity: splash.moving ? 0.0 : 1.0
        SpringAnimation on scale { running: splash.moving; from: 0.9; to: 1.0; spring: 4.0; damping: 0.45; epsilon: 0.002 }
        NumberAnimation on opacity { running: splash.moving; from: 0.0; to: 1.0; duration: 250; easing.type: Easing.OutCubic }
    }

    Text {
        anchors.horizontalCenter: parent.horizontalCenter
        y: 152
        text: qsTr("RedactStudio")
        color: splash.ink
        font.family: splashFont
        font.pixelSize: 20
        font.bold: true
    }

    // A slim bar: a short piece glides along it while the app loads (it is not a measure of anything)
    Rectangle {
        id: bar
        anchors.horizontalCenter: parent.horizontalCenter
        y: 200
        width: 160
        height: 4
        radius: 2
        color: splash.track
        clip: true
        Rectangle {
            width: 56
            height: parent.height
            radius: 2
            color: splash.accent
            x: splash.moving ? -width : (bar.width - width) / 2
            NumberAnimation on x { running: splash.moving; loops: Animation.Infinite; from: -56; to: 160; duration: 1100; easing.type: Easing.InOutCubic }
        }
    }
}
