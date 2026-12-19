import QtQuick
import QtQuick.Controls.Basic
import "../theme"

// The first-run tutorial: three short screens, shown once (Help > Tutorial shows it again). Skip on every screen;
// three dots show where you are. Each screen's little animation plays once and holds on its last frame; with the
// system's animations off, every screen shows its last frame at once.
Popup {
    id: tour
    property int slide: 0
    readonly property int count: 3
    function start() { slide = 0; open(); Qt.callLater(playSlide) }
    function next() { if (slide < count - 1) { slide++; playSlide() } else close() }
    function back() { if (slide > 0) { slide--; playSlide() } }
    function playSlide() {
        const s = slides.itemAt(slide)
        if (s && s.play) s.play()
    }
    onClosed: studio.markTutorialSeen()

    parent: Overlay.overlay
    modal: true
    focus: true
    width: Math.min(720, parent ? parent.width - 64 : 720)
    height: Math.min(540, parent ? parent.height - 64 : 540)
    x: parent ? (parent.width - width) / 2 : 0
    y: parent ? (parent.height - height) / 2 : 0
    padding: 0
    closePolicy: Popup.CloseOnEscape
    Overlay.modal: Rectangle { color: Theme.scrim }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Motion.slow; easing.type: Motion.ease } }
    exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: Motion.fast } }
    background: Rectangle { color: Theme.popup; radius: Theme.radiusCard; border.width: 1; border.color: Theme.border }

    contentItem: Item {
        id: body
        Accessible.role: Accessible.Dialog
        Accessible.name: qsTr("Welcome, screen %1 of %2").arg(tour.slide + 1).arg(tour.count)
        Keys.onRightPressed: tour.next()
        Keys.onLeftPressed: tour.back()

        Item {
            id: stage
            anchors { left: parent.left; right: parent.right; top: parent.top; bottom: bar.top; margins: 36; bottomMargin: 12 }
            Repeater {
                id: slides
                model: 3
                delegate: Loader {
                    required property int index
                    anchors.fill: parent
                    active: true
                    visible: tour.slide === index
                    opacity: visible ? 1 : 0
                    Behavior on opacity { NumberAnimation { duration: Motion.base; easing.type: Motion.ease } }
                    sourceComponent: [slide1, slide2, slide3][index]
                    function play() { if (item) item.play() }
                }
            }
        }

        // ---------- bottom: three dots, Skip, Back, Next / Let's start ----------
        Item {
            id: bar
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 28 }
            height: 40
            Row {
                id: dots
                anchors.verticalCenter: parent.verticalCenter
                spacing: 8
                Accessible.role: Accessible.ProgressBar
                Accessible.name: qsTr("Screen %1 of %2").arg(tour.slide + 1).arg(tour.count)
                Repeater {
                    model: tour.count
                    delegate: Rectangle {
                        required property int index
                        width: index === tour.slide ? 24 : 8
                        height: 8
                        radius: 4
                        color: index <= tour.slide ? Theme.accent : Theme.track
                        Behavior on width { NumberAnimation { duration: Motion.base; easing.type: Motion.easeData } }
                    }
                }
            }
            Row {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: 12
                QuietButton {
                    visible: tour.slide < tour.count - 1
                    text: qsTr("Skip")
                    onClicked: tour.close()
                }
                QuietButton {
                    visible: tour.slide > 0
                    text: qsTr("Back")
                    onClicked: tour.back()
                }
                PrimaryButton {
                    id: nextButton
                    text: tour.slide < tour.count - 1 ? qsTr("Next") : qsTr("Let's start")
                    focus: true
                    onClicked: tour.next()
                }
            }
        }
    }

    // ---------- pieces ----------
    // A screen: its picture above, a short title and one friendly line below
    component Slide: Item {
        id: sl
        property string title
        property string line
        property alias picture: pictureHost.data
        Item { id: pictureHost; anchors { left: parent.left; right: parent.right; top: parent.top; bottom: words.top; bottomMargin: 24 } }
        Column {
            id: words
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            spacing: 8
            Txt { text: sl.title; font.pixelSize: Theme.px(26); font.bold: true; width: parent.width; wrapMode: Text.WordWrap; elide: Text.ElideNone; Accessible.role: Accessible.Heading }
            Txt { text: sl.line; width: parent.width; wrapMode: Text.WordWrap; elide: Text.ElideNone; font.pixelSize: Theme.px(16); color: Theme.text2 }
        }
    }

    // A drawn person (never a photo): a round head and shoulders, in soft colours
    component Person: Item {
        id: person
        property color skin: "#e8b48f"
        property color shirt: "#6c8fb8"
        property real covered: 0            // 0: the face shows; 1: the cover is on (it pops in)
        property bool kept: false           // "Keep visible": a ring instead of the cover
        width: 96
        height: 120
        Rectangle { x: 8; y: 72; width: 80; height: 60; radius: 30; color: person.shirt }
        Rectangle {
            id: head
            x: 22; y: 12
            width: 52; height: 60; radius: 26
            color: person.skin
            Rectangle { x: 14; y: 24; width: 6; height: 6; radius: 3; color: "#3b2a22" }
            Rectangle { x: 32; y: 24; width: 6; height: 6; radius: 3; color: "#3b2a22" }
            Rectangle { x: 18; y: 40; width: 16; height: 4; radius: 2; color: "#a15c48" }
        }
        // The cover: an oval that pops in over the head (the motion rulebook's pop)
        Rectangle {
            x: head.x - 8; y: head.y - 8
            width: head.width + 16; height: head.height + 16
            radius: width / 2
            color: Theme.markCovered
            opacity: person.kept ? 0 : 0.92 * person.covered
            scale: Motion.popFrom + (1 - Motion.popFrom) * person.covered
            Behavior on opacity { NumberAnimation { duration: Motion.fast } }
        }
        Rectangle {
            visible: person.kept
            x: head.x - 8; y: head.y - 8
            width: head.width + 16; height: head.height + 16
            radius: width / 2
            color: "transparent"
            border.width: 2
            border.color: Theme.markShown
        }
    }

    // The picture frame the people stand in
    component Frame: Rectangle {
        radius: Theme.radiusPanel
        color: Theme.dark ? "#2a3a44" : "#cfe3ea"
        clip: true
    }

    // ---------- 1: cover faces ----------
    Component {
        id: slide1
        Slide {
            id: s1
            title: qsTr("Cover faces before you share")
            line: qsTr("Pick photos or a video. RedactStudio finds the faces and covers them for you, right here on your computer.")
            function play() {
                if (!Motion.enabled) { p1.covered = p2.covered = p3.covered = 1; return }
                p1.covered = p2.covered = p3.covered = 0
                anim1.restart()
            }
            picture: Frame {
                anchors.centerIn: parent
                width: Math.min(parent.width, 420)
                height: Math.min(parent.height, 200)
                Row {
                    anchors.centerIn: parent
                    anchors.verticalCenterOffset: 20
                    spacing: 24
                    Person { id: p1 }
                    Person { id: p2; skin: "#c98e6b"; shirt: "#e0a458" }
                    Person { id: p3; skin: "#f1c9a5"; shirt: "#7fb39a" }
                }
                SequentialAnimation {
                    id: anim1
                    PauseAnimation { duration: 500 }
                    NumberAnimation { target: p1; property: "covered"; to: 1; duration: Motion.pop; easing.type: Motion.easePop; easing.overshoot: Motion.popOvershoot }
                    NumberAnimation { target: p2; property: "covered"; to: 1; duration: Motion.pop; easing.type: Motion.easePop; easing.overshoot: Motion.popOvershoot }
                    NumberAnimation { target: p3; property: "covered"; to: 1; duration: Motion.pop; easing.type: Motion.easePop; easing.overshoot: Motion.popOvershoot }
                }
            }
        }
    }

    // ---------- 2: keep someone visible ----------
    Component {
        id: slide2
        Slide {
            title: qsTr("Tap a face to keep it visible")
            line: qsTr("Want to show yourself? Tap your face to keep it clear. Everyone else stays covered.")
            function play() {
                q2.kept = false
                if (!Motion.enabled) { q2.kept = true; return }
                anim2.restart()
            }
            picture: Frame {
                anchors.centerIn: parent
                width: Math.min(parent.width, 420)
                height: Math.min(parent.height, 200)
                Row {
                    anchors.centerIn: parent
                    anchors.verticalCenterOffset: 20
                    spacing: 24
                    Person { covered: 1 }
                    Person { id: q2; covered: 1; skin: "#c98e6b"; shirt: "#e0a458" }
                    Person { covered: 1; skin: "#f1c9a5"; shirt: "#7fb39a" }
                }
                Rectangle {
                    visible: q2.kept
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 12
                    width: keptWords.implicitWidth + 24
                    height: keptWords.implicitHeight + 8
                    radius: height / 2
                    color: Theme.popup
                    Txt { id: keptWords; anchors.centerIn: parent; text: qsTr("Kept visible"); font.pixelSize: Theme.smallSize }
                }
                SequentialAnimation {
                    id: anim2
                    PauseAnimation { duration: 700 }
                    PropertyAction { target: q2; property: "kept"; value: true }
                }
            }
        }
    }

    // ---------- 3: check, then save or share ----------
    Component {
        id: slide3
        Slide {
            title: qsTr("Check, then save or share")
            line: qsTr("The app can miss a face, so look at every face before you save. Location and other hidden data are always removed. Nothing is uploaded.")
            function play() { }
            picture: Rectangle {
                anchors.centerIn: parent
                width: Math.min(parent.width, 420)
                height: checks.implicitHeight + 40
                radius: Theme.radiusPanel
                color: Theme.panelRaised
                border.width: 1
                border.color: Theme.border
                Column {
                    id: checks
                    anchors.centerIn: parent
                    width: parent.width - 40
                    spacing: 12
                    Repeater {
                        model: [qsTr("You looked at every face"), qsTr("Location and hidden data removed"), qsTr("Saved on this computer only")]
                        delegate: Row {
                            required property string modelData
                            spacing: 12
                            Rectangle {
                                width: 24; height: 24; radius: 12
                                color: Theme.accent
                                Icon { anchors.centerIn: parent; name: "check"; size: 14; color: Theme.textOnAccent }
                            }
                            Txt { text: modelData; anchors.verticalCenter: parent.verticalCenter }
                        }
                    }
                }
            }
        }
    }
}
