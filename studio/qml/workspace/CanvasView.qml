import QtQuick
import QtQuick.Shapes
import QtQuick.Effects
import "../theme"
import "../components"

// The picture: the darkest area. Smooth zoom (wheel, pinch) and pan (drag with Hand, trackpad, middle button).
// Outlines: solid accent = covered, dashed white = shown. Clicking a face to cover it grows a soft oval over it,
// then the redaction pops in. Showing a face again is instant.
Item {
    id: canvas
    property string tool: "select"
    property Item revealHost
    property real zoom: 1
    property real panX: 0
    property real panY: 0
    property bool animateView: true
    property string hoveredId: ""
    // Keyboard on the picture: Tab in, arrows move between faces, Space / Enter hides or shows (same as a click)
    property string keyFaceId: ""
    readonly property bool keyMode: keyFaceId !== "" && outlines.visible
    function keyFaces() { return workspace.overlay }
    function moveKeyFace(step) {
        const list = keyFaces()
        if (list.length === 0) { keyFaceId = ""; return }
        let i = list.findIndex(o => o.id === keyFaceId)
        i = i < 0 ? 0 : (i + step + list.length) % list.length
        keyFaceId = list[i].id
        focusKeyFace()
    }
    function focusKeyFace() {
        for (let n = 0; n < faceRepeater.count; n++) {
            const item = faceRepeater.itemAt(n)
            if (item && item.oval.id === keyFaceId) { item.forceActiveFocus(Qt.TabFocusReason); return }
        }
    }
    function switchKeyFace() {
        if (keyFaceId === "") return
        const result = workspace.toggleFace(keyFaceId)
        if (result && result.hidden && result.rx) sweep.play(result)
    }
    readonly property real pw: workspace.pictureWidth
    readonly property real ph: workspace.pictureHeight
    readonly property bool hasPicture: workspace.hasDoc && workspace.loaded && pw > 0
    // Never 0 or negative (a tiny viewport, or a picture with no height): the zoom stays a small positive number
    readonly property real fitZoom: pw > 0 && ph > 0 ? Math.max(0.01, Math.min((viewport.width - 64) / pw, (viewport.height - 64) / ph)) : 1

    function fit() { zoom = fitZoom; panX = (viewport.width - pw * zoom) / 2; panY = (viewport.height - ph * zoom) / 2 }
    // Bottom part of the view kept clear (a card over the picture, e.g. the save check): the box is centred above it
    property real reserveBottom: 0
    // Zooms so the box (x, y, w, h in FULL picture pixels) fills the view with room around it (about 2.5 times its
    // size), centred. Never closer than Fit, never past 16 times. The stage's own Behavior animates the change.
    function zoomToBox(x: real, y: real, w: real, h: real) {
        if (!hasPicture) return
        const viewH = Math.max(64, viewport.height - reserveBottom)
        const side = 2.5
        const z = Math.max(fitZoom, Math.min(16, Math.min((viewport.width - 64) / (Math.max(w, 1) * side),
                                                          (viewH - 64) / (Math.max(h, 1) * side))))
        zoom = z
        panX = clampAxis(viewport.width / 2 - (x + w / 2) * z, pw * z, viewport.width, false)
        panY = clampAxis(viewH / 2 - (y + h / 2) * z, ph * z, viewport.height, false)
        userZoomed = true
    }
    function zoomAround(k, vx, vy) {
        const z = Math.max(fitZoom * 0.25, Math.min(16, zoom * k))
        const px = (vx - panX) / zoom, py = (vy - panY) / zoom
        zoom = z
        panX = clampAxis(vx - px * z, pw * z, viewport.width, false)
        panY = clampAxis(vy - py * z, ph * z, viewport.height, false)
    }

    // ---------- moving a zoomed picture (pan) ----------
    // The picture can't be pushed out of view: an edge comes in at most edgeRoom px (the same margin as Fit). A side
    // that fits the window stays centred, so at Fit panning does nothing. While dragging, past the edge the picture
    // follows with resistance (a soft stop) and slides back when let go.
    readonly property real edgeRoom: 32
    readonly property bool canPan: hasPicture && (pw * zoom > viewport.width - 2 * edgeRoom + 0.5
                                                  || ph * zoom > viewport.height - 2 * edgeRoom + 0.5)
    function clampAxis(v, size, room, soft) {
        if (size <= room - 2 * edgeRoom) return (room - size) / 2
        const lo = room - size - edgeRoom, hi = edgeRoom
        if (!soft) return Math.max(lo, Math.min(hi, v))
        const over = v > hi ? v - hi : v < lo ? v - lo : 0
        if (over === 0) return v
        const give = 64 * (1 - Math.exp(-Math.abs(over) / 160))   // at most 64 px past the edge, harder the further
        return over > 0 ? hi + give : lo - give
    }
    function panTo(x, y, soft) {
        panX = clampAxis(x, pw * zoom, viewport.width, soft)
        panY = clampAxis(y, ph * zoom, viewport.height, soft)
        if (canPan) userZoomed = true
    }
    function panBy(dx, dy) { if (canPan) { animateView = false; panTo(panX + dx, panY + dy, false); animateView = true } }
    function settlePan() { panTo(panX, panY, false) }   // back inside the edges (animated by the stage's Behavior)
    property bool spaceHeld: false      // Space held over the picture: the Hand tool for as long as it is held
    property bool spaceUsed: false      // ...and the picture was dragged meanwhile (then letting go doesn't play)
    property bool hoverOnPicture: false
    readonly property real anglePixels: 0.5   // wheel steps to pixels: one mouse notch (120) = 60 px
    // Settings > Navigation
    property int prefRev: 0
    Connections { target: studio; function onPrefsChanged() { canvas.prefRev++ } }
    readonly property string wheelMouse: { prefRev; return studio.pref("wheel_mouse") === "scroll" ? "scroll" : "zoom" }
    readonly property string wheelTrackpad: { prefRev; return studio.pref("wheel_trackpad") === "zoom" ? "zoom" : "pan" }
    readonly property bool momentum: { prefRev; return Motion.enabled && studio.pref("pan_momentum") !== false }
    readonly property real swipeSign: { prefRev; return studio.pref("pan_invert") === true ? -1 : 1 }
    // A trackpad, not a mouse wheel: pixels (macOS, Linux), a TouchPad device, or (Windows, where a precision trackpad's
    // swipe arrives as wheel steps) steps that are not whole notches, or sideways steps without Shift
    function isTrackpad(w) {
        if (w.pixelDelta.x !== 0 || w.pixelDelta.y !== 0) return true
        if (w.device && w.device.type === PointerDevice.TouchPad) return true
        return (w.angleDelta.x !== 0 && !(w.modifiers & Qt.ShiftModifier)) || (w.angleDelta.y % 120) !== 0
    }
    // "zoom", "pan", "panSideways" or "none"
    function wheelKind(w) {
        if (w.modifiers & Qt.ControlModifier) return "zoom"
        if (isTrackpad(w)) return wheelTrackpad
        if (w.modifiers & Qt.ShiftModifier) return "panSideways"
        return wheelMouse === "scroll" ? "pan" : "zoom"
    }
    // ---------- the keyboard on the picture (it, or a face on it, has the focus) ----------
    // Alt + arrows move a zoomed picture (Shift: bigger steps); + / - zoom; 0 = Fit; 1 = 100 %
    readonly property real keyStep: 40
    function viewKey(e) {
        if (!hasPicture || (e.modifiers & Qt.ControlModifier)) return ""
        const arrow = [Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down].indexOf(e.key) >= 0
        if (arrow && (e.modifiers & Qt.AltModifier)) return canPan ? "pan" : ""
        if (e.modifiers & Qt.AltModifier) return ""
        if (e.key === Qt.Key_Plus || e.key === Qt.Key_Equal) return "in"
        if (e.key === Qt.Key_Minus || e.key === Qt.Key_Underscore) return "out"
        if (e.key === Qt.Key_0) return "fit"
        if (e.key === Qt.Key_1) return "actual"
        return ""
    }
    Keys.onShortcutOverride: (e) => {
        // Space over a zoomed picture is the Hand tool, not Play (a tap still plays)
        if (e.key === Qt.Key_Space && !(e.modifiers & (Qt.ControlModifier | Qt.AltModifier)) && canvas.canPan && mouse.containsMouse)
            e.accepted = true
        else if (viewKey(e) !== "") e.accepted = true
    }
    Keys.onPressed: (e) => {
        if (e.key === Qt.Key_Space && canvas.canPan && mouse.containsMouse) {
            if (!e.isAutoRepeat) { canvas.spaceHeld = true; canvas.spaceUsed = false }
            e.accepted = true
            return
        }
        const what = viewKey(e)
        if (what === "") return
        e.accepted = true
        const step = (e.modifiers & Qt.ShiftModifier) ? keyStep * 4 : keyStep
        if (what === "pan") {   // the arrow says where to look: the picture moves the other way
            const dx = e.key === Qt.Key_Left ? step : e.key === Qt.Key_Right ? -step : 0
            const dy = e.key === Qt.Key_Up ? step : e.key === Qt.Key_Down ? -step : 0
            canvas.panTo(canvas.panX + dx, canvas.panY + dy, false)
        }
        else if (what === "in") { canvas.userZoomed = true; canvas.zoomBy(1.25) }
        else if (what === "out") { canvas.userZoomed = true; canvas.zoomBy(0.8) }
        else if (what === "fit") { canvas.userZoomed = false; canvas.fit() }
        else if (what === "actual") { canvas.userZoomed = true; canvas.actualSize() }
    }
    Keys.onReleased: (e) => {
        if (e.key !== Qt.Key_Space || e.isAutoRepeat || !canvas.spaceHeld) return
        canvas.spaceHeld = false
        e.accepted = true
        if (!canvas.spaceUsed && workspace.isVideo) workspace.togglePlay()   // a tap: Play / pause as always
    }
    function zoomBy(k) { zoomAround(k, viewport.width / 2, viewport.height / 2) }
    function actualSize() { zoomAround(1 / zoom, viewport.width / 2, viewport.height / 2) }
    function toPicture(vx, vy) { return Qt.point((vx - panX) / zoom, (vy - panY) / zoom) }
    // Drawing an area: Shift makes it a circle / square (the larger side wins)
    function drawnTo(p, mods) {
        if (!(mods & Qt.ShiftModifier)) return p
        const dx = p.x - mouse.pressPicture.x, dy = p.y - mouse.pressPicture.y
        const side = Math.max(Math.abs(dx), Math.abs(dy))
        return Qt.point(mouse.pressPicture.x + Math.sign(dx || 1) * side, mouse.pressPicture.y + Math.sign(dy || 1) * side)
    }
    onZoomChanged: workspace.setZoom(zoom)
    function ovalAt(px, py) {
        let best = null
        for (const o of workspace.overlay) {
            const r = -o.angle * Math.PI / 180
            const dx = px - o.cx, dy = py - o.cy
            const qx = dx * Math.cos(r) - dy * Math.sin(r), qy = dx * Math.sin(r) + dy * Math.cos(r)
            if ((qx / o.rx) ** 2 + (qy / o.ry) ** 2 <= 1.21 && (!best || o.rx * o.ry < best.rx * best.ry)) best = o
        }
        return best
    }

    onFitZoomChanged: if (!userZoomed) fit()
    property bool userZoomed: false
    Connections {
        target: workspace
        function onDocChanged() { if (!canvas.userZoomed || workspace.pictureWidth !== canvas.lastW) { canvas.userZoomed = false; canvas.animateView = false; canvas.fit(); canvas.animateView = true; canvas.lastW = workspace.pictureWidth } }
        function onPopRequested(cx, cy, rx, ry, angle) { sweep.hide(); pop.play(cx, cy, rx, ry, angle) }
    }
    property real lastW: 0
    // True while the keyboard is on a face of the picture. Focus that goes to nothing (the outlines being made again)
    // keeps it; focus that moves to another control ends it.
    property bool keyInside: false
    Connections {
        target: canvas.Window.window
        function onActiveFocusItemChanged() {
            const item = canvas.Window.window ? canvas.Window.window.activeFocusItem : null
            if (item && item.keyFocused !== undefined) { canvas.keyInside = true; return }
            // A destroyed outline hands the focus back to the picture or a focus scope around it: that is not the user
            // moving away
            for (let up = canvas; up; up = up.parent) if (item === up) return
            if (item) canvas.keyInside = false
        }
    }
    Connections {
        target: workspace
        // The face that had the keyboard is gone (an area removed, the frame changed): go to the first face, or back
        // to the picture itself
        function onOverlayChanged() {
            if (!canvas.keyInside) return
            Qt.callLater(() => {
                if (workspace.overlay.some(o => o.id === canvas.keyFaceId)) { canvas.focusKeyFace(); return }
                if (workspace.overlay.length > 0) { canvas.keyFaceId = workspace.overlay[0].id; canvas.focusKeyFace() }
                else { canvas.keyFaceId = ""; canvas.forceActiveFocus() }
            })
        }
    }

    Rectangle { anchors.fill: parent; color: Theme.canvas }
    activeFocusOnTab: canvas.hasPicture && outlines.visible && workspace.overlay.length > 0
    // Tab into the picture: the first face (or the one chosen last time) takes the focus
    property bool byMouse: false             // a click gives the picture the focus, not a face (no focus ring)
    onActiveFocusChanged: {
        if (!activeFocus) spaceHeld = false   // Space let go somewhere else (another control, another window)
        if (activeFocus && !byMouse && workspace.overlay.length > 0) {
            if (!workspace.overlay.some(o => o.id === keyFaceId)) keyFaceId = workspace.overlay[0].id
            focusKeyFace()
        }
    }
    Accessible.role: Accessible.Graphic
    Accessible.name: canvas.hasPicture ? workspace.docName + qsTr(", ") + workspace.hiddenCount + qsTr(" faces redacted") + (workspace.isVideo ? qsTr(" in this frame") : "")
                                       : qsTr("No file open")
    Accessible.description: qsTr("Press Tab to reach the faces on the picture, the arrow keys to move between them, and Space to redact or show one. They are also listed under FACES in Properties.")

    // ---------- the picture (glass effects sample only this, and it only ever holds hidden pictures) ----------
    Item {
        id: viewport
        anchors.fill: parent
        clip: true

        Item {
            id: viewportContent
            anchors.fill: parent

            Item {
                id: stage
                x: canvas.panX
                y: canvas.panY
                width: canvas.pw * canvas.zoom
                height: canvas.ph * canvas.zoom
                visible: canvas.hasPicture
                Behavior on x { enabled: canvas.animateView && !pan.active; NumberAnimation { duration: Motion.fast; easing.type: Motion.ease } }
                Behavior on y { enabled: canvas.animateView && !pan.active; NumberAnimation { duration: Motion.fast; easing.type: Motion.ease } }
                Behavior on width { enabled: canvas.animateView; NumberAnimation { duration: Motion.fast; easing.type: Motion.ease } }
                Behavior on height { enabled: canvas.animateView; NumberAnimation { duration: Motion.fast; easing.type: Motion.ease } }

                Image {
                    id: frameView
                    anchors.fill: parent
                    source: workspace.mainFrame.url
                    cache: false
                    asynchronous: false
                    retainWhileLoading: true
                    smooth: true
                    fillMode: Image.Stretch
                }
            }
        }

        // Outlines (not while playing, not in Preview, not while revealing). The faces' outlines are drawn with the
        // curve renderer, which the viewport's clip alone does not cut off: panned, an outline was drawn over the tool
        // strip and MEDIA. This layer (the size of the canvas, only while outlines show) cuts them at the canvas's edge.
        Item {
            id: outlinesClip
            objectName: "outlinesClip"
            readonly property bool layered: layer.enabled   // (for the tests)
            anchors.fill: parent
            visible: canvas.hasPicture && !workspace.previewOn && !workspace.playing && !workspace.revealing
            layer.enabled: visible
            Item {
                id: outlines
                x: stage.x
                y: stage.y
                width: stage.width
                height: stage.height
                readonly property real k: stage.width / Math.max(1, canvas.pw)
                visible: canvas.hasPicture && !workspace.previewOn && !workspace.playing && !workspace.revealing
                Repeater {
                    id: faceRepeater
                    model: workspace.overlay
                    delegate: FaceOval {
                        id: faceItem
                        required property var modelData
                        oval: modelData
                        k: outlines.k
                        hovered: canvas.hoveredId === modelData.id
                        keyFocused: activeFocus
                        // On a face these keys belong to the face, not to the app-wide video shortcuts (Space plays,
                        // Left / Right step a frame)
                        Keys.onShortcutOverride: (e) => {
                            if ([Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down].indexOf(e.key) >= 0
                                && !(e.modifiers & (Qt.ControlModifier | Qt.AltModifier))) e.accepted = true
                        }
                        Keys.onPressed: (e) => {
                            // Tab / Shift Tab leave the picture (the faces are one stop in the Tab order)
                            if (e.key === Qt.Key_Tab || e.key === Qt.Key_Backtab) {
                                const next = canvas.nextItemInFocusChain(e.key === Qt.Key_Tab && !(e.modifiers & Qt.ShiftModifier))
                                if (next) next.forceActiveFocus(e.key === Qt.Key_Tab ? Qt.TabFocusReason : Qt.BacktabFocusReason)
                                e.accepted = true
                            }
                            else if (e.key === Qt.Key_Right || e.key === Qt.Key_Down) { canvas.moveKeyFace(1); e.accepted = true }
                            else if (e.key === Qt.Key_Left || e.key === Qt.Key_Up) { canvas.moveKeyFace(-1); e.accepted = true }
                            else if (e.key === Qt.Key_Space || e.key === Qt.Key_Return || e.key === Qt.Key_Enter) {
                                if (!e.isAutoRepeat) canvas.switchKeyFace()
                                e.accepted = true
                            }
                        }
                        // The outlines are made again after every change: keep the keyboard on the same face
                        Component.onCompleted: if (canvas.keyInside && canvas.keyFaceId === modelData.id) Qt.callLater(canvas.focusKeyFace)
                    }
                }
                // A drawn area (Add area tool)
                Rectangle {
                    id: drawing
                    visible: false
                    color: Theme.fg(0.06)
                    border.width: 1.5
                    border.color: Theme.markCovered
                }
                Sweep { id: sweep; k: outlines.k }
                Pop { id: pop; k: outlines.k; source: viewportContent; stageItem: stage }
            }
        }
    }

    // ---------- the mouse ----------
    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton | Qt.MiddleButton
        property point pressAt
        property point pressPicture
        property bool dragging: false
        cursorShape: !canvas.hasPicture ? Qt.ArrowCursor
                   : pan.active ? Qt.ClosedHandCursor
                   : captionsEyedropper.waiting ? Qt.CrossCursor
                   : canvas.tool === "hand" || canvas.spaceHeld ? (pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor)
                   : canvas.tool === "zoom" ? Qt.CrossCursor
                   : canvas.tool === "area" ? Qt.CrossCursor
                   : canvas.hoveredId !== "" ? Qt.PointingHandCursor
                   : canvas.tool === "select" && canvas.canPan && canvas.hoverOnPicture ? Qt.OpenHandCursor
                   : Qt.ArrowCursor

        function startPan() {
            pan.active = true
            pan.startPanX = canvas.panX
            pan.startPanY = canvas.panY
            if (canvas.spaceHeld) canvas.spaceUsed = true
        }
        onPositionChanged: (m) => {
            const p = canvas.toPicture(m.x, m.y)
            canvas.hoverOnPicture = p.x >= 0 && p.y >= 0 && p.x <= canvas.pw && p.y <= canvas.ph
            // Select tool on an empty part of the picture: a drag (not a click) moves the picture
            if (pan.armed && pressed && !pan.active && canvas.canPan
                && Math.abs(m.x - pressAt.x) + Math.abs(m.y - pressAt.y) > 4) startPan()
            if (pan.active) {
                canvas.panTo(pan.startPanX + (m.x - pressAt.x), pan.startPanY + (m.y - pressAt.y), true)  // 1:1
                return
            }
            if (pressed && canvas.tool === "area") {
                dragging = Math.abs(m.x - pressAt.x) > 6 && Math.abs(m.y - pressAt.y) > 6
                const q = canvas.drawnTo(p, m.modifiers)
                drawing.visible = dragging
                drawing.x = Math.min(pressPicture.x, q.x) * outlines.k
                drawing.y = Math.min(pressPicture.y, q.y) * outlines.k
                drawing.width = Math.abs(q.x - pressPicture.x) * outlines.k
                drawing.height = Math.abs(q.y - pressPicture.y) * outlines.k
                return
            }
            const o = outlines.visible ? canvas.ovalAt(p.x, p.y) : null
            canvas.hoveredId = o ? o.id : ""
        }
        onExited: { canvas.hoveredId = ""; canvas.hoverOnPicture = false }
        onPressed: (m) => {
            captionBox.deselect()
            workspace.selectedArea = -1   // a click on the picture lets the area go
            canvas.byMouse = true
            canvas.forceActiveFocus()
            canvas.byMouse = false
            pressAt = Qt.point(m.x, m.y)
            pressPicture = canvas.toPicture(m.x, m.y)
            dragging = false
            pan.armed = false
            if (m.button === Qt.MiddleButton || canvas.tool === "hand" || canvas.spaceHeld) startPan()
            else if (canvas.tool === "select" && !captionsEyedropper.waiting
                     && !(outlines.visible && canvas.ovalAt(pressPicture.x, pressPicture.y))) pan.armed = true
        }
        // A second finger came (the pinch takes over): this press is no drag and no click; the picture goes back to where
        // it was when the finger came down
        onCanceled: {
            pan.armed = false
            if (pan.active) { pan.active = false; canvas.panTo(pan.startPanX, pan.startPanY, false) }
            drawing.visible = false
        }
        onReleased: (m) => {
            pan.armed = false
            if (pan.active) { pan.active = false; canvas.settlePan(); return }  // a pan is never also a click
            if (!canvas.hasPicture) return
            const p = canvas.toPicture(m.x, m.y)
            if (captionsEyedropper.waiting) {  // the colour picker's eyedropper: this click gives a colour
                captionsEyedropper.pick(p.x / canvas.pw, p.y / canvas.ph)
                return
            }
            if (canvas.tool === "zoom") {
                canvas.userZoomed = true
                canvas.zoomAround((m.modifiers & Qt.AltModifier) ? 0.5 : 2, m.x, m.y)
                return
            }
            if (workspace.previewOn) { workspace.previewOn = false; return }     // a click on the picture goes back
            if (canvas.tool === "area" && dragging) {
                drawing.visible = false
                const q = canvas.drawnTo(p, m.modifiers)
                workspace.addArea(pressPicture.x, pressPicture.y, q.x, q.y)  // it stays selected, with its handles
                return
            }
            drawing.visible = false
            const result = workspace.clickAt(p.x, p.y)
            if (result && result.hidden && result.rx) sweep.play(result)
        }
        // Wheel: a mouse wheel zooms around the cursor and never pans; a trackpad's two-finger swipe pans (its pinch
        // comes as Ctrl + wheel on Windows: zoom). Shift + wheel pans sideways, Ctrl + wheel always zooms. (The wheel is
        // the WheelHandler's below: a MouseArea gets only the start and the end of a trackpad swipe that has phases.)
        onDoubleClicked: (m) => {
            const p = canvas.toPicture(m.x, m.y)
            if (canvas.tool === "hand" || (canvas.tool === "select" && !(outlines.visible && canvas.ovalAt(p.x, p.y)))) {
                canvas.userZoomed = false
                canvas.fit()
            }
        }
    }
    // The areas and the caption box are cut off at the canvas's edge: zoomed in, they reached over the title bar and
    // the panels and took their clicks (CLOSE, EXPORT...). A clipping parent also stops clicks outside it.
    Item {
        id: onPicture
        objectName: "onPicture"
        anchors.fill: parent
        clip: true
        // The areas drawn by hand (not in Preview, while playing or revealing). Above the mouse area: they get their own
        // clicks; a click anywhere else on the picture lets the selected one go.
        AreaLayer {
            id: areaLayer
            objectName: "areaLayer"
            x: stage.x
            y: stage.y
            width: stage.width
            height: stage.height
            pw: stage.width
            ph: stage.height
            picW: canvas.pw
            picH: canvas.ph
            visible: canvas.hasPicture && !workspace.previewOn && !workspace.playing && !workspace.revealing
            enabled: canvas.tool === "select" || canvas.tool === "area"
            faceAt: (x, y) => canvas.ovalAt(x, y)
            onFaceClicked: (px, py) => { const result = workspace.clickAt(px, py); if (result && result.hidden && result.rx) sweep.play(result) }
        }
        // The crop (darkened outside; the box itself with the Crop tool). Not in Preview: it shows the cut picture.
        CropLayer {
            id: cropLayer
            objectName: "cropLayer"
            x: stage.x
            y: stage.y
            width: stage.width
            height: stage.height
            pw: stage.width
            ph: stage.height
            picW: canvas.pw
            picH: canvas.ph
            editing: canvas.tool === "crop"
            visible: canvas.hasPicture && !workspace.previewOn && !workspace.revealing
            enabled: canvas.tool === "crop"
        }
        // The caption text box (videos with captions; not in Preview, while playing or revealing). Above the mouse
        // area so it gets its own clicks; a click anywhere else on the picture lets it go.
        CaptionBox {
            id: captionBox
            objectName: "captionBox"
            x: stage.x
            y: stage.y
            width: stage.width
            height: stage.height
            pw: stage.width
            ph: stage.height
            visible: canvas.hasPicture && workspace.isVideo && captionsCtl.hasCaptions && captionsCtl.shown
                     && !workspace.previewOn && !workspace.playing && !workspace.revealing
            enabled: canvas.tool === "select" && !captionsEyedropper.waiting
            showSafe: canvas.showSafeAreas
        }
    }
    property bool showSafeAreas: studio.pref("show_safe_areas") === true
    onShowSafeAreasChanged: studio.setPref("show_safe_areas", showSafeAreas)
    function selectCaptionBox() { if (captionBox.visible) { captionBox.selected = true; captionBox.focusBox() } }

    // The wheel and trackpad swipes (see the mouse area above). A pointer handler, not MouseArea.onWheel: Qt Quick sends
    // the middle of a swipe that has phases (macOS: begin, update..., end, momentum) only to a handler that grabbed it.
    WheelHandler {
        id: wheelHandler
        target: null
        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
        onWheel: (w) => canvas.onWheelEvent(w, w.x, w.y)
    }
    function onWheelEvent(w, x, y) {
        if (!hasPicture) return
        // The glide after a fast swipe, where the system sends it as its own phase (macOS): only with animations on
        if (w.phase === Qt.ScrollMomentum && !momentum) return
        const kind = wheelKind(w)
        if (kind === "zoom") {
            userZoomed = true
            const d = w.angleDelta.y !== 0 ? w.angleDelta.y : w.angleDelta.x
            zoomAround(Math.pow(1.0018, d), x, y)
        } else if (kind === "pan") {
            const px = w.pixelDelta.x !== 0 || w.pixelDelta.y !== 0
            const s = swipeSign
            panBy(s * (px ? w.pixelDelta.x : w.angleDelta.x * anglePixels), s * (px ? w.pixelDelta.y : w.angleDelta.y * anglePixels))
        } else if (kind === "panSideways") {
            const d = w.angleDelta.x !== 0 ? w.angleDelta.x : w.angleDelta.y   // Qt may already turn Shift + wheel sideways
            panBy(swipeSign * d * anglePixels, 0)
        }
    }

    // Pinch (touchscreen, macOS trackpad): zoom around the fingers; two fingers moving together pan. One finger is the
    // mouse (the current tool).
    PinchHandler {
        target: null
        property real last: 1
        property point lastAt
        onActiveChanged: { last = 1; lastAt = centroid.position; if (!active) canvas.settlePan() }
        onActiveScaleChanged: { canvas.userZoomed = true; canvas.zoomAround(activeScale / last, centroid.position.x, centroid.position.y); last = activeScale }
        onCentroidChanged: {
            if (!active) return
            canvas.panBy(centroid.position.x - lastAt.x, centroid.position.y - lastAt.y)
            lastAt = centroid.position
        }
    }
    QtObject { id: pan; property bool active: false; property bool armed: false; property real startPanX; property real startPanY }

    // ---------- Hold to reveal: the ORIGINAL, drawn outside the glass-sampled content ----------
    Item {
        parent: canvas.revealHost
        readonly property point at: {
            stage.x; stage.y; canvas.width; canvas.height; canvas.x; canvas.y   // (every move re-reads the place)
            return canvas.revealHost ? viewport.mapToItem(canvas.revealHost, 0, 0) : Qt.point(0, 0)
        }
        x: at.x
        y: at.y
        width: viewport.width
        height: viewport.height
        clip: true
        visible: workspace.revealing           // never animated: hiding is back at once
        Image {
            source: workspace.revealFrame.url
            cache: false
            asynchronous: false
            smooth: true
            fillMode: Image.Stretch
            x: stage.x
            y: stage.y
            width: stage.width
            height: stage.height
        }
        Rectangle {
            anchors.top: parent.top
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.topMargin: 12
            width: revealText.implicitWidth + 28
            height: 30
            radius: 15
            color: Theme.markShown
            Caps { id: revealText; anchors.centerIn: parent; text: qsTr("Original  ·  let go to redact"); color: Theme.markEdge; font.pixelSize: Theme.px(11) }
        }
    }

    // ---------- corners ----------
    // File info, top-left (not when the canvas is narrow: the controls on the right need the room)
    Column {
        visible: canvas.hasPicture && canvas.width > 680
        x: 16
        y: 14
        spacing: 2
        Txt { text: workspace.docName; font.pixelSize: Theme.smallSize; font.bold: true; style: Text.Outline; styleColor: Theme.glass(0.6) }
        Txt { text: workspace.docInfo; numbers: true; font.pixelSize: Theme.tinySize; color: Theme.text2; style: Text.Outline; styleColor: Theme.glass(0.6) }
    }

    // PREVIEW and zoom, top-right
    Row {
        visible: canvas.hasPicture
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 12
        spacing: 8
        GlassPill {
            width: previewBtn.implicitWidth + 8
            QuietButton {
                id: previewBtn
                anchors.centerIn: parent
                text: qsTr("Preview")
                iconName: "eye"
                compact: true
                outlined: false
                checkable: true
                checked: workspace.previewOn
                onClicked: workspace.previewOn = !workspace.previewOn
                tip: qsTr("Preview without outlines  ( \\ )")
            }
        }
        GlassPill {
            width: zoomRow.implicitWidth + 8
            Row {
                id: zoomRow
                anchors.centerIn: parent
                spacing: 0
                IconButton { iconName: "minus"; tip: qsTr("Zoom out"); keys: qsTr("Ctrl −"); box: 26; iconSize: 16; onClicked: { canvas.userZoomed = true; canvas.zoomBy(0.8) } }
                Txt {
                    width: Theme.px(52)   // "1600%" at any text size
                    height: 26
                    horizontalAlignment: Text.AlignHCenter
                    text: Math.round(canvas.zoom * 100) + qsTr("%")
                    numbers: true
                    font.pixelSize: Theme.smallSize
                    MouseArea { anchors.fill: parent; onClicked: { canvas.userZoomed = true; canvas.actualSize() } }
                }
                IconButton { iconName: "plus"; tip: qsTr("Zoom in"); keys: qsTr("Ctrl +"); box: 26; iconSize: 16; onClicked: { canvas.userZoomed = true; canvas.zoomBy(1.25) } }
                QuietButton { text: qsTr("Fit"); compact: true; outlined: false; onClicked: { canvas.userZoomed = false; canvas.fit() } }
            }
        }
    }

    // Hidden counter, bottom-left
    GlassPill {
        visible: canvas.hasPicture && canvas.reserveBottom <= 0  // a panel along the bottom (the check before saving) would cover it
        anchors.left: parent.left
        anchors.bottom: parent.bottom
        anchors.margins: 12
        width: counter.implicitWidth + 26
        Row {
            id: counter
            anchors.centerIn: parent
            spacing: 8
            Rectangle { width: 8; height: 8; radius: 4; color: Theme.accent; anchors.verticalCenter: parent.verticalCenter }
            Txt {
                text: workspace.hiddenCount + (workspace.hiddenCount === 1 ? qsTr(" face redacted") : qsTr(" faces redacted"))
                      + (workspace.areaShown > 0 ? "  ·  " + workspace.areaShown + (workspace.areaShown === 1 ? qsTr(" area") : qsTr(" areas")) : "")
                      + (workspace.isVideo ? qsTr(" in this frame") : "")
                numbers: true
                font.pixelSize: Theme.smallSize
            }
        }
    }

    // ---------- the navigator, bottom-right: the whole picture small, with the part on screen ----------
    // Only when zoomed in (hidden at Fit). The small picture is the picture on screen (frameView: always the redacted
    // one), copied on the graphics card: no second picture is made, and the original never shows here.
    Item {
        id: navigator
        objectName: "navigator"
        readonly property real k: Math.max(1, width) / Math.max(1, canvas.pw)        // picture pixels -> navigator pixels (never 0: it is divided by)
        visible: canvas.canPan && canvas.width > 240 && canvas.height > 200 && canvas.reserveBottom <= 0
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: 12
        // at most 176 px wide (132 px tall for portrait pictures), and never more than a third of the canvas
        width: Math.max(1, Math.min(canvas.width / 3, canvas.pw >= canvas.ph ? 176 : Math.round(132 * canvas.pw / Math.max(1, canvas.ph))))
        height: Math.max(1, Math.round(width * canvas.ph / Math.max(1, canvas.pw)))
        Accessible.role: Accessible.Graphic
        Accessible.name: qsTr("Navigator: the whole picture. Drag the frame to move the part on screen.")
        GlassBack { anchors.fill: parent; anchors.margins: -4 }
        ShaderEffectSource {
            anchors.fill: parent
            sourceItem: frameView
            textureSize: Qt.size(Math.ceil(width * Screen.devicePixelRatio), Math.ceil(height * Screen.devicePixelRatio))
            live: navigator.visible
            hideSource: false
            smooth: true
        }
        // The part of the picture on screen
        Rectangle {
            id: navFrame
            objectName: "navigatorFrame"
            readonly property real fx: Math.max(0, -canvas.panX / canvas.zoom)
            readonly property real fy: Math.max(0, -canvas.panY / canvas.zoom)
            x: fx * navigator.k
            y: fy * navigator.k
            width: Math.min(canvas.pw - fx, viewport.width / canvas.zoom) * navigator.k
            height: Math.min(canvas.ph - fy, viewport.height / canvas.zoom) * navigator.k
            color: Theme.fg(0.10)
            border.width: 1.5
            border.color: Theme.ink
        }
        MouseArea {
            anchors.fill: parent
            cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
            property point grab   // where in the frame it was taken (a click outside the frame: its middle)
            // Show the part of the picture whose frame is at (nx, ny) (navigator pixels)
            function showAt(nx, ny) {
                const px = (nx - grab.x) / navigator.k, py = (ny - grab.y) / navigator.k
                canvas.animateView = false
                canvas.panTo(-px * canvas.zoom, -py * canvas.zoom, false)
                canvas.animateView = true
            }
            onPressed: (m) => {
                const inside = m.x >= navFrame.x && m.x <= navFrame.x + navFrame.width && m.y >= navFrame.y && m.y <= navFrame.y + navFrame.height
                grab = inside ? Qt.point(m.x - navFrame.x, m.y - navFrame.y) : Qt.point(navFrame.width / 2, navFrame.height / 2)
                if (!inside) showAt(m.x, m.y)   // a click: jump there
            }
            onPositionChanged: (m) => { if (pressed) showAt(m.x, m.y) }
        }
    }

    // Preview label
    GlassPill {
        visible: canvas.hasPicture && workspace.previewOn
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.margins: 12
        width: pv.implicitWidth + 28
        Caps { id: pv; anchors.centerIn: parent; text: qsTr("Preview  ·  click the picture to edit"); font.pixelSize: Theme.px(10); color: Theme.text2 }
    }

    // ---------- working / empty ----------
    BusyCard { anchors.centerIn: parent }

    Column {
        visible: !workspace.hasDoc
        anchors.centerIn: parent
        spacing: 12
        Icon { name: "layers"; size: 30; color: Theme.text3; anchors.horizontalCenter: parent.horizontalCenter }
        Txt { text: qsTr("Open a photo or a video, or drop it here."); color: Theme.text2; anchors.horizontalCenter: parent.horizontalCenter }
    }

    // A pill of frosted glass, made only from the hidden picture under it
    component GlassPill: Item {
        id: pill
        height: 34
        ShaderEffectSource {
            id: under
            anchors.fill: parent
            sourceItem: viewportContent
            readonly property point at: { pill.x; pill.y; stage.x; stage.y; stage.width; return pill.mapToItem(viewportContent, 0, 0) }
            sourceRect: Qt.rect(at.x, at.y, pill.width, pill.height)
            visible: false
        }
        MultiEffect {
            anchors.fill: parent
            source: under
            autoPaddingEnabled: false
            blurEnabled: true
            blurMax: 32
            blur: 1
            maskEnabled: true
            maskSource: pillMask
        }
        Item { id: pillMask; anchors.fill: parent; layer.enabled: true; visible: false; Rectangle { anchors.fill: parent; radius: Theme.radius + 2 } }
        Rectangle { anchors.fill: parent; radius: Theme.radius + 2; color: Theme.glass(0.8); border.width: 1; border.color: Theme.border }
    }
    // The same frosted glass behind a panel of any size (the navigator)
    component GlassBack: Item {
        id: glass
        ShaderEffectSource {
            id: glassUnder
            anchors.fill: parent
            sourceItem: viewportContent
            readonly property point at: { glass.x; glass.y; glass.width; stage.x; stage.y; stage.width; navigator.x; navigator.y; return glass.mapToItem(viewportContent, 0, 0) }
            sourceRect: Qt.rect(at.x, at.y, glass.width, glass.height)
            visible: false
        }
        MultiEffect {
            anchors.fill: parent
            source: glassUnder
            autoPaddingEnabled: false
            blurEnabled: true
            blurMax: 32
            blur: 1
            maskEnabled: true
            maskSource: glassMask
        }
        Item { id: glassMask; anchors.fill: parent; layer.enabled: true; visible: false; Rectangle { anchors.fill: parent; radius: Theme.radiusPanel } }
        Rectangle { anchors.fill: parent; radius: Theme.radiusPanel; color: Theme.glass(0.8); border.width: 1; border.color: Theme.border }
    }
}
