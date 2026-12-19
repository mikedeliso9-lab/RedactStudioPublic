"""THE caption renderer: draws one caption (with its style, effects and animation at time t) into a transparent
picture the size of the video frame. The workspace preview and the export both call render() and composite(), so
what you see is what is saved, pixel for pixel (before video compression).

Qt (QPainter on a QImage) works on any thread here; a QGuiApplication must exist (fonts)."""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QTransform,
)

from engine.caption_style import FALLBACK_FONT, CaptionStyle, apply_case
from engine.captions import REDACT_BAR, Caption, Word, shown, split_lines

SAFE = 0.06  # the title-safe margin: text stays this far (part of the frame) from every edge
_FONTS: dict[str, set[str] | None] = {"families": None}
_FONTS_LOCK: threading.Lock = threading.Lock()  # export and playback render on worker threads


def load_caption_fonts(folder: Path) -> list[str]:
    """Register every bundled caption font (fonts/<family>/*.ttf) with Qt, and fill the family list once (on the
    interface thread, at start). Returns the family names."""
    families = set()
    for ttf in sorted(Path(folder).rglob("*.ttf")):
        fid = QFontDatabase.addApplicationFont(str(ttf))
        if fid >= 0:
            families.update(QFontDatabase.applicationFontFamilies(fid))
    with _FONTS_LOCK:
        _FONTS["families"] = set(QFontDatabase.families())
    return sorted(families)


def font_exists(family: str) -> bool:
    with _FONTS_LOCK:  # two threads never fill the list at once
        if _FONTS["families"] is None:
            _FONTS["families"] = set(QFontDatabase.families())
        return family in _FONTS["families"]


def short_side(w: int, h: int) -> int:
    """What every caption size is measured against: the frame's short side. Landscape: the height; portrait (phone
    videos): the width, so the text is as big as on a landscape video of the same quality, not 1.8x bigger."""
    return min(w, h)


def make_font(style: CaptionStyle, height: int) -> tuple[QFont, str | None]:
    """The QFont of a style for a frame whose short side is `height`; a missing family falls back to Nunito (and says
    so)."""
    family, note = style.font, None
    if not font_exists(family):
        family, note = FALLBACK_FONT, f"The font {style.font} is not on this computer: Nunito is used instead."
    f = QFont(family)
    f.setPixelSize(max(4, int(round(style.size * style.text_scale * height))))
    f.setWeight(QFont.Weight(int(max(100, min(900, style.weight)))))
    f.setItalic(style.italic)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, style.letter_spacing * style.text_scale * height / 1080)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)  # the same shapes at every size
    return f, note


def qcolor(hexstr: str, opacity: float = 1.0) -> QColor:
    c = QColor(hexstr)
    c.setAlphaF(max(0.0, min(1.0, c.alphaF() * opacity)))
    return c


@dataclass
class Placed:
    """One word, laid out: its outline (path), its box, and when it is spoken."""

    path: QPainterPath
    rect: QRectF
    start: float
    end: float
    line: int


def _ease_out_back(x: float) -> float:
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def laid_out(cap: Caption, style: CaptionStyle, redact_as: str = REDACT_BAR) -> tuple[list[Word], list[str]]:
    """The words that are laid out (the spoken ones, in order) and the text each one shows (a redacted word shows
    the redaction mark, never its text). Layout, the animations and the drawing all index these lists, so a
    word's number is the same everywhere."""
    words = [wd for wd in cap.words if wd.clean]
    return words, [apply_case(shown(wd, redact_as), style) for wd in words]


def animation_state(style: CaptionStyle, cap: Caption, t: float, animate: bool, redact_as: str = REDACT_BAR) -> dict:
    """How far the caption's animation is at time t: overall opacity, scale, y offset (part of frame height),
    and how many characters / words are shown (typewriter, pop per word). word_scale and chars count the laid-out
    words (see laid_out), with the same text as the drawing."""
    s = {"alpha": 1.0, "scale": 1.0, "dy": 0.0, "word_scale": {}, "chars": None}
    if not animate or style.animation == "none":
        return s
    speed = max(0.1, style.speed)
    age = max(0.0, t - cap.start) * speed
    if style.animation == "fade":
        s["alpha"] = min(1.0, age / 0.25) * min(1.0, max(0.0, (cap.end - t) * speed / 0.25))
    elif style.animation == "pop_line":
        s["scale"] = 0.6 + 0.4 * _ease_out_back(min(1.0, age / 0.22))
        s["alpha"] = min(1.0, age / 0.08)
    elif style.animation == "slide_up":
        k = min(1.0, age / 0.3)
        s["dy"] = 0.04 * (1 - k) ** 3
        s["alpha"] = k
    elif style.animation == "bounce":
        s["dy"] = -0.03 * math.exp(-age * 5) * abs(math.sin(age * 12)) if age < 1.2 else 0.0
        s["alpha"] = min(1.0, age / 0.08)
    elif style.animation == "pop_word":
        words, _ = laid_out(cap, style, redact_as)
        for i, w in enumerate(words):
            wa = (t - w.start) * speed
            s["word_scale"][i] = 0.0 if wa < 0 else 0.6 + 0.4 * _ease_out_back(min(1.0, wa / 0.18))
    elif style.animation == "typewriter":
        words, tokens = laid_out(cap, style, redact_as)
        count = 0
        for w, text in zip(words, tokens, strict=True):
            if t >= w.end:
                count += len(text) + 1
            elif t > w.start:
                count += int(len(text) * (t - w.start) / max(0.05, w.end - w.start))
                break
            else:
                break
        s["chars"] = count
    return s


def _line_counts(lines: list[str], tokens: list[str]) -> list[int]:
    """How many laid-out words each line holds. A line is its words joined by one space; a blank line holds none
    (it keeps the height of a line). The counts always add up to len(tokens), so no word is left out or read twice."""
    counts: list[int] = []
    k = 0
    for line in lines:
        n = 0
        if line:
            n = next((m for m in range(1, len(tokens) - k + 1) if " ".join(tokens[k : k + m]) == line), 0)
            if n == 0:  # the line does not join the words exactly (a word with a space inside): count its parts
                n = min(len(line.split(" ")), len(tokens) - k)
        counts.append(n)
        k += n
    if not counts:
        return [len(tokens)] if tokens else []
    counts[-1] += len(tokens) - k  # any words the lines did not hold go on the last line
    return counts


def text_box(style: CaptionStyle, w: int, h: int, block_h: float) -> QRectF:
    """The custom text box in frame pixels (before rotation): centre x, y; width max_width; height box_h, or the
    text's height plus the padding when box_h is 0."""
    pad = style.box_padding * short_side(w, h) / 1080
    bw = style.max_width * w
    bh = style.box_h * h if style.box_h > 0 else block_h + 2 * pad
    return QRectF(style.x * w - bw / 2, style.y * h - bh / 2, bw, bh)


def layout(cap: Caption, style: CaptionStyle, w: int, h: int, redact_as: str) -> tuple[list[Placed], QRectF, QFont]:
    """Every word of the caption placed in frame pixels (before the animation and the rotation), and the block's
    box. A custom position places the text inside the text box: wrapped to its width less the padding, aligned
    left / centre / right and top / middle / bottom."""
    font, _ = make_font(style, short_side(w, h))
    fm = QFontMetricsF(font)
    custom = style.position == "custom"
    pad = style.box_padding * short_side(w, h) / 1080
    max_w = style.max_width * w - (2 * pad if custom else 0)
    words, tokens = laid_out(cap, style, redact_as)
    # line breaking by width (pixels), as close as possible to the caption's own lines
    chars = max(8, max((len(x) for x in cap.lines), default=42))
    lines = split_lines(words, chars, redact_as)
    while True:
        too_wide = any(fm.horizontalAdvance(apply_case(line, style)) > max_w for line in lines)
        if not too_wide or chars <= 8:
            break
        chars -= 2
        lines = split_lines(words, chars, redact_as)
    counts = _line_counts([apply_case(line, style) for line in lines], tokens)
    line_h = fm.height() * style.line_height
    space = fm.horizontalAdvance(" ")
    placed, k = [], 0
    widths = []
    for n in counts:
        widths.append(sum(fm.horizontalAdvance(t) for t in tokens[k : k + n]) + space * max(0, n - 1))
        k += n
    block_w = max(widths) if widths else 0
    block_h = line_h * len(counts)
    # where the block goes (title-safe)
    if style.position == "top":
        top = h * SAFE
        cx = w / 2
    elif custom:  # inside the text box (placed by the user: not held inside the safe area)
        box = text_box(style, w, h, block_h)
        top = {"top": box.top() + pad, "bottom": box.bottom() - pad - block_h}.get(
            style.valign, box.center().y() - block_h / 2
        )
        inner_w = box.width() - 2 * pad
        cx = {"left": box.left() + pad + block_w / 2, "right": box.right() - pad - block_w / 2}.get(
            style.align, box.center().x()
        )
        if style.align in ("left", "right") and block_w > inner_w:
            cx = box.center().x()
    else:
        top = h * (1 - SAFE) - block_h
        cx = w / 2
    left_edge = {"left": max(w * SAFE, cx - block_w / 2) if style.position != "custom" else cx - block_w / 2}
    k = 0
    for li, n in enumerate(counts):
        lw = widths[li]
        if style.align == "left":
            x = left_edge["left"] if style.position != "custom" else cx - block_w / 2
            x = w * SAFE if style.position != "custom" and style.box == "band" else x
        elif style.align == "right":
            x = cx + block_w / 2 - lw
        else:
            x = cx - lw / 2
        baseline = top + li * line_h + fm.ascent() + (line_h - fm.height()) / 2
        for j in range(n):
            text = tokens[k + j]
            path = QPainterPath()
            path.addText(QPointF(x, baseline), font, text)
            adv = fm.horizontalAdvance(text)
            rect = QRectF(x, top + li * line_h, adv, line_h)
            wd = words[k + j]
            placed.append(Placed(path, rect, wd.start, wd.end, li))
            x += adv + space
        k += n
    block = QRectF(cx - block_w / 2, top, block_w, block_h)
    if style.align == "left" and style.position != "custom":
        block = QRectF(left_edge["left"], top, block_w, block_h)
    return placed, block, font


def avoid(block: QRectF, faces: list[tuple[float, float, float, float]], h: int) -> float:
    """How far to move the block up so it covers no redacted face (x, y, w, h in frame pixels); 0 if nothing."""
    dy = 0.0
    # a lift can carry the block up onto a face checked earlier, so repeat until no face is covered (each pass
    # only raises dy, so this ends after at most one pass per face)
    for _ in range(len(faces) + 1):
        changed = False
        for fx, fy, fw, fh in faces:
            if block.translated(0, -dy).intersects(QRectF(fx, fy, fw, fh)):
                # the block's own bottom must end above the face's top (not the bottom after the last lift)
                dy = max(dy, block.bottom() - fy + 0.01 * h)
                changed = True
        if not changed:
            break
    return dy if block.top() - dy >= h * SAFE else 0.0


def _blur_layer(path: QPainterPath, w: int, h: int, radius: float, color: QColor, offset=(0.0, 0.0)) -> QImage:
    """A soft coloured copy of the text (shadow, glow): the shape drawn, blurred, coloured."""
    k = max(1, int(radius) | 1)
    sigma = max(0.5, radius / 2.5)
    # only the area around the shape is blurred: the blur reaches about 4 sigma, plus a few pixels for the edge of
    # the drawing, so every pixel that changes is inside this area (the result is the same as blurring the frame)
    margin = int(math.ceil(4 * sigma)) + 3 if k > 1 else 3
    box = path.boundingRect().translated(offset[0], offset[1])
    x0 = max(0, int(math.floor(box.left())) - margin)
    y0 = max(0, int(math.floor(box.top())) - margin)
    x1 = min(w, int(math.ceil(box.right())) + margin)
    y1 = min(h, int(math.ceil(box.bottom())) + margin)
    rgba = np.zeros((h, w, 4), np.uint8)
    # the shape is drawn on the whole frame, as before (a shifted, smaller picture rounds the glyph edges
    # differently); only the blur and the colour arithmetic run on the area
    mask = np.zeros((h, w), np.uint8)
    img = QImage(mask.data, w, h, w, QImage.Format.Format_Grayscale8)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(*offset)
    p.fillPath(path, QColor(255, 255, 255))
    p.end()
    if x1 > x0 and y1 > y0:
        area = np.ascontiguousarray(mask[y0:y1, x0:x1])
        soft = cv2.GaussianBlur(area, (0, 0), sigmaX=sigma) if k > 1 else area
        a = (soft.astype(np.float32) * color.alphaF()).astype(np.uint8)
        part = rgba[y0:y1, x0:x1]
        part[..., 3] = a
        # premultiplied BGRA
        part[..., 0] = (a.astype(np.float32) * color.blue() / 255).astype(np.uint8)
        part[..., 1] = (a.astype(np.float32) * color.green() / 255).astype(np.uint8)
        part[..., 2] = (a.astype(np.float32) * color.red() / 255).astype(np.uint8)
    return QImage(rgba.data, w, h, w * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()


def render(
    cap: Caption | None,
    style: CaptionStyle,
    t: float,
    w: int,
    h: int,
    animate: bool = True,
    faces: list[tuple[float, float, float, float]] | None = None,
    redact_as: str = "■■■",
) -> QImage | None:
    """The caption at time t as a transparent picture w x h (premultiplied ARGB), or None if there is nothing."""
    if cap is None or not (cap.start <= t < cap.end) or not any(wd.clean for wd in cap.words):
        return None
    placed, block, font = layout(cap, style, w, h, redact_as)
    turned = style.position == "custom" and abs(style.rotation) > 0.01
    pivot = text_box(style, w, h, block.height()).center() if turned else None
    state = animation_state(style, cap, t, animate, redact_as)
    _, tokens = laid_out(cap, style, redact_as)  # the same words layout() placed, in the same order
    # bottom / top captions move up off a redacted face; a box the user placed stays where it was put
    lift = avoid(block, faces or [], h) if style.avoid_faces and style.position != "custom" else 0.0
    sc = short_side(w, h) / 1080  # effects are in pixels at 1080p
    # the whole block's transform: lift, slide / bounce, pop (scale around the block's centre)
    tr = QTransform()
    tr.translate(0, -lift + state["dy"] * h)
    centre = block.center()
    tr.translate(centre.x(), centre.y())
    tr.scale(state["scale"], state["scale"])
    tr.translate(-centre.x(), -centre.y())
    # words shown now (typewriter / pop per word), each with its own path
    paths = []
    chars_left = state["chars"]
    for i, pl in enumerate(placed):
        path = pl.path
        if chars_left is not None:
            n = len(tokens[i])
            if chars_left <= 0:
                break
            if chars_left < n:  # part of this word: clip to its first characters
                fm = QFontMetricsF(font)
                text = tokens[i][:chars_left]
                part = QPainterPath()
                part.addText(QPointF(pl.rect.left(), _baseline(pl, fm)), font, text)
                path = part
            chars_left -= n + 1
        ws = state["word_scale"].get(i, 1.0)
        if ws <= 0:
            continue
        if ws != 1.0:
            c = pl.rect.center()
            wt = QTransform().translate(c.x(), c.y()).scale(ws, ws).translate(-c.x(), -c.y())
            path = wt.map(path)
        paths.append((i, pl, tr.map(path)))
    if not paths:
        return None
    text_path = QPainterPath()
    for _, _, p in paths:
        text_path.addPath(p)
    text_path.setFillRule(Qt.FillRule.WindingFill)
    out = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(0)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setOpacity(max(0.0, min(1.0, state["alpha"] * style.opacity)))
    pad = style.box_padding * sc
    # background box
    if style.box != "none":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor(style.box_color, style.box_opacity))
        b = tr.mapRect(block)
        if style.box == "band":
            painter.drawRect(QRectF(0, b.top() - pad, w, b.height() + 2 * pad))
        elif style.box == "bar":  # one bar behind each line
            for li in sorted({pl.line for _, pl, _ in paths}):
                rects = [p.boundingRect() for _, pl, p in paths if pl.line == li]
                lr = rects[0]
                for r in rects[1:]:
                    lr = lr.united(r)
                lh = block.height() / max(1, max(pl.line for pl in placed) + 1)
                top = tr.map(QPointF(0, block.top() + li * lh)).y()
                painter.drawRect(
                    QRectF(lr.left() - pad, top - pad / 3, lr.width() + 2 * pad, lh * state["scale"] + pad / 1.5)
                )
        elif style.position == "custom":  # the text box the user placed and sized is the background
            tb = tr.mapRect(text_box(style, w, h, block.height()))
            r = style.box_radius * sc if style.box == "rounded" else min(tb.height(), tb.width()) / 2
            painter.drawRoundedRect(tb, r, r)
        else:
            r = style.box_radius * sc if style.box == "rounded" else (b.height() + 2 * pad) / 2
            painter.drawRoundedRect(b.adjusted(-pad * 1.2, -pad, pad * 1.2, pad), r, r)
    # karaoke: a box behind the word being spoken
    if style.highlight == "box":
        for _i, pl, p in paths:
            if pl.start <= t < max(pl.end, pl.start + 0.05):
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(qcolor(style.highlight_color, 0.9))
                r = p.boundingRect().adjusted(-pad / 2, -pad / 3, pad / 2, pad / 3)
                painter.drawRoundedRect(r, 4 * sc, 4 * sc)
    painter.end()
    layers = []
    if style.glow > 0:
        layers.append(_blur_layer(text_path, w, h, style.glow * sc, qcolor(style.glow_color, style.glow_opacity)))
    if style.shadow > 0:
        layers.append(
            _blur_layer(
                text_path,
                w,
                h,
                style.shadow * sc,
                qcolor(style.shadow_color, style.shadow_opacity),
                (style.shadow_dx * sc, style.shadow_dy * sc),
            )  # fmt: skip
        )
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setOpacity(max(0.0, min(1.0, state["alpha"] * style.opacity)))
    for layer in layers:
        painter.drawImage(0, 0, layer)
    # 3D extrude: the shape repeated along the angle, darkest at the back
    if style.extrude > 0:
        depth = style.extrude * sc
        ang = math.radians(style.extrude_angle)
        steps = max(1, int(depth))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor(style.extrude_color))
        for s in range(steps, 0, -1):
            painter.drawPath(QTransform().translate(math.cos(ang) * s, math.sin(ang) * s).map(text_path))
    # outline (outside: a wide stroke under the fill; inside: drawn over the fill, clipped to the letters)
    stroke_w = style.outline * sc
    if stroke_w > 0 and not style.outline_inside:
        stroker = QPainterPathStroker()
        stroker.setWidth(2 * stroke_w)
        stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.fillPath(stroker.createStroke(text_path).united(text_path), qcolor(style.outline_color))
    # fill: solid or gradient
    if style.gradient:
        br = text_path.boundingRect()
        ang = math.radians(style.gradient_angle)
        c = br.center()
        r = max(br.width(), br.height()) / 2
        g = QLinearGradient(c.x() - math.cos(ang) * r, c.y() - math.sin(ang) * r, c.x() + math.cos(ang) * r,
                            c.y() + math.sin(ang) * r)  # fmt: skip
        for n, col in enumerate(style.gradient):
            g.setColorAt(n / max(1, len(style.gradient) - 1), QColor(col))
        painter.fillPath(text_path, QBrush(g))
    else:
        painter.fillPath(text_path, qcolor(style.color))
    if stroke_w > 0 and style.outline_inside:
        painter.save()
        painter.setClipPath(text_path)
        painter.setPen(QPen(qcolor(style.outline_color), 2 * stroke_w))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(text_path)
        painter.restore()
    # karaoke: the word being spoken in the highlight colour
    if style.highlight == "color":
        for _i, pl, p in paths:
            if pl.start <= t < max(pl.end, pl.start + 0.05):
                painter.fillPath(p, qcolor(style.highlight_color))
    painter.end()
    if turned:  # the whole caption, every effect with it, turned around the box's centre
        assert pivot is not None  # pivot is set whenever turned is
        pivot = QPointF(pivot.x(), pivot.y() - lift)
        flat, out = out, QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        out.fill(0)
        painter = QPainter(out)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(pivot)
        painter.rotate(style.rotation)
        painter.translate(-pivot)
        painter.drawImage(0, 0, flat)
        painter.end()
    return out


def _baseline(pl: Placed, fm: QFontMetricsF) -> float:
    return pl.rect.top() + fm.ascent() + (pl.rect.height() - fm.height()) / 2


def composite(frame_bgr: np.ndarray, overlay: QImage | None) -> np.ndarray:
    """The caption picture over a video frame (BGR, same size). Returns a new frame."""
    if overlay is None:
        return frame_bgr
    h, w = frame_bgr.shape[:2]
    if overlay.width() != w or overlay.height() != h:
        raise ValueError(f"caption picture {overlay.width()}x{overlay.height()} does not match the frame {w}x{h}")
    img = overlay.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    ptr = img.constBits()
    arr = np.frombuffer(ptr, np.uint8, count=img.sizeInBytes()).reshape(img.height(), img.bytesPerLine())
    bgra = arr[:, : w * 4].reshape(h, w, 4).astype(np.float32)
    alpha = bgra[..., 3:4] / 255.0
    out = frame_bgr.astype(np.float32) * (1 - alpha) + bgra[..., :3]
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def overlay_for(captions: list[Caption], style_of, fps: float, w: int, h: int, faces_at=None, redact_as="■■■"):
    """For the export: a function (frame, index) -> frame with the caption of that moment burned in."""

    def burn(frame: np.ndarray, index: int) -> np.ndarray:
        t = index / fps
        cap = next((c for c in captions if c.start <= t < c.end), None)
        if cap is None:
            return frame
        img = render(cap, style_of(cap), t, w, h, True, faces_at(index) if faces_at else None, redact_as)
        return composite(frame, img)

    return burn


__all__ = ["Word", "composite", "load_caption_fonts", "make_font", "overlay_for", "render"]
