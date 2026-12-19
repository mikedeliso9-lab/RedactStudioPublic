pragma Singleton
import QtQuick

// THE look of RedactStudio: every colour, the typeface, the shapes and the sizes come from here. Nothing else in the
// QML may name a colour of the brand (the app's wording lives in studio/brand.py, the icon in assets/, both drawn by
// tools/make_icon.py). Two palettes, Light and Dark (Settings > Appearance: Light, Dark or Match the system).
//
// Contrast (WCAG 2.1), checked by tests/test_theme.py from the values below:
//   Light: text 15:1 on the window, secondary text 6.7:1, quiet notes about 5.5:1, the accent 5.3:1 (also as small
//   text), white labels on the accent 5.8:1.
//   Dark: text 15:1, secondary 8.9:1, quiet notes 6.5:1, the accent 8.9:1, dark labels on the accent 7:1.
// Windows contrast themes ("Aquatic", "Desert", "Dusk", "Night sky"...): the user's own system colours replace both
// palettes (set from Python at start: highContrast + sys). Every colour is then solid, as those themes need.
QtObject {
    property bool highContrast: false
    // The theme's colours, "#rrggbb": window, text, highlight, highlightText, grayText, buttonFace, buttonText, hotlight
    property var sys: ({})
    readonly property bool useSys: highContrast && sys.window !== undefined
    property bool dark: false                            // set from Python at start and when Appearance changes

    // ---------- the two palettes ----------
    readonly property var light: ({
        base: "#f4f6f7", surface: "#ffffff", stage: "#e3e8eb", popup: "#ffffff",
        ink: "#14212a", accent: "#0b7268", accentStrong: "#085a52", onAccent: "#ffffff", danger: "#b42318",
        onDanger: "#ffffff", quiet: 0.68
    })
    readonly property var night: ({
        base: "#121619", surface: "#1a1f23", stage: "#0c0f11", popup: "#232a2f",
        ink: "#e9eef0", accent: "#3ec9b8", accentStrong: "#6fdccf", onAccent: "#05302b", danger: "#ff8a7a",
        onDanger: "#2b0a06", quiet: 0.62
    })
    readonly property var pal: dark ? night : light

    // ---------- the main colours ----------
    readonly property color base: useSys ? sys.window : pal.base          // the window
    readonly property color surface: useSys ? sys.window : pal.surface    // panels and cards
    readonly property color ink: useSys ? sys.text : pal.ink              // text and line icons
    readonly property color accent: useSys ? sys.highlight : pal.accent   // the one accent: main buttons, "on", progress
    readonly property color accentStrong: useSys ? sys.highlight : pal.accentStrong   // the accent hovered / pressed
    readonly property color danger: useSys ? sys.highlight : pal.danger   // warnings and errors only
    // On the picture (face ovals, areas, the caption box): the same in both palettes, as pictures can be light or dark
    readonly property color markCovered: useSys ? sys.highlight : "#2ed1bf"
    readonly property color markShown: useSys ? sys.text : "#ffffff"
    readonly property color markEdge: useSys ? sys.window : "#000000"   // the thin dark edge around marks
    readonly property color knob: useSys ? sys.highlightText : "#ffffff"   // the knob of switches and sliders
    readonly property color textOnDanger: useSys ? sys.highlightText : pal.onDanger

    // The ink at a transparency (in a contrast theme: its text colour for strong uses, its window colour for faint)
    function fg(a) { return useSys ? (a >= 0.3 ? ink : base) : Qt.rgba(ink.r, ink.g, ink.b, a) }
    // Black at a transparency: shadows and scrims over pictures, in both palettes
    function shade(a) { return useSys ? Qt.rgba(base.r, base.g, base.b, a) : Qt.rgba(0, 0, 0, a) }
    // Frosted glass on the picture (pills, the navigator, the drop sign): the window colour at a transparency, so
    // light glass with dark words in the light palette, dark glass with light words in the dark one
    function glass(a) { return useSys ? base : Qt.rgba(base.r, base.g, base.b, a) }
    // The accent at a transparency (a faint wash; in a contrast theme: solid highlight edges, no wash)
    function ac(a) { return useSys ? (a >= 0.3 ? accent : base) : Qt.rgba(accent.r, accent.g, accent.b, a) }

    // ---------- surfaces ----------
    readonly property color window: base
    readonly property color canvas: useSys ? sys.window : pal.stage      // the picture's stage
    readonly property color chrome: surface                              // title bar, tool strip
    readonly property color panel: surface                               // panels on the window
    readonly property color panelRaised: useSys ? base : dark ? fg(0.05) : base
    readonly property color field: fg(0.05)                              // inputs, number fields
    // In a contrast theme the states are light tints of the system's text and highlight colours: visible, and the
    // ink text on top stays readable (a solid highlight or grey under ink text could not be read)
    readonly property color hover: useSys ? Qt.tint(base, Qt.rgba(ink.r, ink.g, ink.b, 0.16)) : fg(0.06)
    readonly property color pressed: useSys ? Qt.tint(base, Qt.rgba(ink.r, ink.g, ink.b, 0.28)) : fg(0.10)
    readonly property color selected: useSys ? Qt.tint(base, Qt.rgba(accent.r, accent.g, accent.b, 0.30)) : ac(0.12)
    readonly property color disabledEdge: useSys ? sys.grayText : fg(dark ? 0.25 : 0.22)   // the edge of a disabled main button
    readonly property color border: useSys ? ink : highContrast ? fg(0.5) : fg(dark ? 0.10 : 0.12)
    readonly property color borderStrong: highContrast ? ink : fg(dark ? 0.2 : 0.24)
    readonly property color track: useSys ? sys.grayText : fg(dark ? 0.16 : 0.14)   // the empty part of sliders, bars
    readonly property color scrim: shade(dark ? 0.55 : 0.32)              // behind the command palette and dialogs
    readonly property color popup: useSys ? base : pal.popup              // menus, tooltips, dialogs: always solid
    readonly property color shadow: shade(dark ? 0.5 : 0.14)

    // ---------- text ----------
    readonly property color text: ink
    readonly property color text2: highContrast ? ink : fg(0.74)          // secondary
    readonly property color text3: highContrast ? ink : fg(pal.quiet)     // quiet notes (AA in both palettes)
    readonly property color textDisabled: useSys ? sys.grayText : fg(0.38)
    readonly property color textOnAccent: useSys ? sys.highlightText : pal.onAccent

    // ---------- type ----------
    // Nunito (bundled, SIL Open Font License), set from Python at start (Main.qml). textScale: the system's text size
    // (Windows "Make text bigger", 1.0-2.25); every font size goes through it (Theme sizes, or Theme.px(n) for the
    // others), so layouts must let text grow: no fixed widths or heights around text.
    property string font: "Nunito"
    property real textScale: 1.0
    function px(n) { return Math.round(n * textScale) }
    readonly property int titleSize: px(13)              // panel titles: semibold, sentence case
    readonly property real titleSpacing: 0.2
    readonly property int titleWeight: Font.Bold
    readonly property int buttonSize: px(13)
    readonly property real buttonSpacing: 0.2
    readonly property int bodySize: px(14)
    readonly property int smallSize: px(12)
    readonly property int tinySize: px(11)
    readonly property int headlineSize: px(46)
    readonly property var tabular: ({ "tnum": 1 })       // tabular figures for every number and timecode

    // ---------- shapes: soft and round ----------
    readonly property int radiusPrimary: 18              // main actions: a pill (half of primaryHeight)
    readonly property int radius: 8                      // controls
    readonly property int radiusPanel: 12
    readonly property int radiusCard: 16
    readonly property int controlHeight: 30
    readonly property int primaryHeight: 36
    readonly property real iconStroke: 1.75              // every icon, at every size
    readonly property real focusWidth: highContrast ? 3 : 2

    // ---------- layout ----------
    readonly property int titleBarHeight: 44
    readonly property int navWidth: 232
    readonly property int toolStripWidth: 48
    readonly property int leftPanelWidth: 240
    readonly property int rightPanelWidth: 300
    readonly property int timelineHeight: 232
}
