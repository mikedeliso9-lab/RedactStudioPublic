pragma Singleton
import QtQuick

// The motion rulebook. Every animation in the app takes its numbers from here.
//  - UI: 150-250 ms, ease-out.
//  - A redaction appearing gets a small "pop"; cards lift on hover.
//  - NO bounce on data (numbers, progress, timeline): easeData never overshoots.
//  - Redactions ALWAYS come back instantly. There is deliberately no duration for that.
//  - Windows "Show animations" off (or REDACTSTUDIO_ANIMATIONS=0): every duration is 0.
QtObject {
    property bool enabled: true                          // set from Python at start (Main.qml)

    readonly property int fast: enabled ? 150 : 0        // hover, press, small state changes
    readonly property int base: enabled ? 200 : 0        // panels, segments, toggles
    readonly property int slow: enabled ? 250 : 0        // screens, palette, cards
    readonly property int sweep: enabled ? 400 : 0       // the soft oval growing over a face being covered
    readonly property int pop: enabled ? 180 : 0         // a redaction popping in
    readonly property int check: enabled ? 220 : 0       // the DONE check popping in

    readonly property int ease: Easing.OutCubic          // UI
    readonly property int easeData: Easing.OutQuad       // data: never overshoots
    readonly property int easePop: Easing.OutBack        // pops only, never data
    readonly property real popOvershoot: 1.4
    readonly property real popFrom: 0.86
    readonly property real lift: enabled ? 3 : 0         // card hover lift, pixels
    readonly property real press: enabled ? 0.97 : 1.0   // pressed scale
    // The workspace after ANALYZE: a soft spring (it settles without a visible bounce: never on data)
    readonly property real spring: 4.0
    readonly property real springDamping: 0.45
    readonly property real springFrom: enabled ? 0.97 : 1.0
}
