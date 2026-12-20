"""Text styles for captions: plain data (no Qt), the built-in gallery of presets, and style files (JSON with style
fields only: no personal data). Drawing a style is studio/caption_render.py, the ONE renderer used for the preview
and the export."""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, field, fields

from engine.caption_box import MAX_SCALE, MIN_SCALE, Box, clamp

ANIMATIONS = ("none", "fade", "pop_line", "pop_word", "typewriter", "slide_up", "bounce")
BOXES = ("none", "bar", "rounded", "pill", "band")
CASES = ("as_is", "upper", "lower")
ALIGNS = ("center", "left", "right")
FALLBACK_FONT = "Nunito"  # the app's own typeface (studio/brand.py), always bundled


@dataclass
class CaptionStyle:
    name: str = "Classic"
    # Font
    font: str = "Nunito"
    weight: int = 700  # 100-900
    italic: bool = False
    size: float = 0.055  # text height as a part of the frame's short side (scales with the video; same in portrait)
    letter_spacing: float = 0.0  # in pixels at 1080p (scaled)
    line_height: float = 1.15
    case: str = "as_is"
    align: str = "center"
    # Colour: a solid fill, or a gradient (2-3 stops, an angle)
    color: str = "#ffffff"
    gradient: list[str] = field(default_factory=list)  # e.g. ["#ff5f6d", "#ffc371"]; empty = solid
    gradient_angle: float = 90.0
    opacity: float = 1.0
    # Effects (each 0 / empty = off)
    outline: float = 0.0  # width in pixels at 1080p
    outline_color: str = "#000000"
    outline_inside: bool = False
    shadow: float = 0.0  # blur radius at 1080p (0 = off)
    shadow_dx: float = 0.0
    shadow_dy: float = 4.0
    shadow_color: str = "#000000"
    shadow_opacity: float = 0.6
    glow: float = 0.0  # radius at 1080p
    glow_color: str = "#2ed1bf"
    glow_opacity: float = 0.8
    box: str = "bar"  # none, bar (behind each line), rounded, pill, band (full width)
    box_color: str = "#000000"
    box_opacity: float = 0.75
    box_padding: float = 14.0
    box_radius: float = 6.0
    extrude: float = 0.0  # 3D depth in pixels at 1080p
    extrude_angle: float = 45.0
    extrude_color: str = "#0b7268"
    highlight: str = "none"  # the word being spoken: none, color, box
    highlight_color: str = "#ffd23f"
    # Animation (burned-in only)
    animation: str = "none"
    speed: float = 1.0
    # Position
    position: str = "bottom"  # bottom, top, custom
    x: float = 0.5  # custom position: the centre of the text block, as parts of the frame
    y: float = 0.85
    max_width: float = 0.8  # the widest a line may be (= the text box's width), as a part of the frame width
    avoid_faces: bool = True  # move up when a redacted face would be covered
    # The text box (engine/caption_box.py): position "custom" puts the box's centre at x, y
    box_h: float = 0.0  # the box's height as a part of the frame height; 0 = as tall as the text
    rotation: float = 0.0  # degrees, clockwise, around the box's centre
    valign: str = "middle"  # the text inside a taller box: top, middle, bottom
    fit: str = "wrap"  # how the box was last resized: wrap (text wraps again) or scale (text grows with it)
    text_scale: float = 1.0  # the text's size times this (Scale mode)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=1)


STYLE_FIELDS = {f.name for f in fields(CaptionStyle)}
HEX = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")
HIGHLIGHTS = ("none", "color", "box")
# The limits of each number in a style file: the ranges of the style panel's sliders (studio/qml/workspace/
# TextStylePanel.qml), the weight's range (100-900) and 0..1 for opacities. A value outside is brought to the nearest
# limit. Angles and colours have no limit here (any angle draws; colours are checked as hex).
RANGES: dict[str, tuple[float, float]] = {
    "weight": (100, 900),
    "size": (0.025, 0.12),
    "letter_spacing": (-2, 12),
    "line_height": (0.9, 1.8),
    "opacity": (0, 1),
    "outline": (0, 12),
    "shadow": (0, 30),
    "shadow_dx": (-20, 20),
    "shadow_dy": (-20, 20),
    "shadow_opacity": (0, 1),
    "glow": (0, 40),
    "glow_opacity": (0, 1),
    "box_opacity": (0, 1),
    "box_padding": (0, 40),
    "box_radius": (0, 30),
    "extrude": (0, 16),
    "speed": (0.25, 3),
}


def _number(value: object) -> float | None:
    """The value as a finite float, or None (not a number, a bool, NaN, Infinity or too large)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _limited(key: str, number: float) -> float:
    lo, hi = RANGES.get(key, (-math.inf, math.inf))
    return min(hi, max(lo, number))


def _choice(key: str, value: str, options: tuple[str, ...], fallback: str, notes: list[str]) -> str:
    """The value if it is one of the choices; otherwise the fallback, and a note saying so."""
    if value in options:
        return value
    notes.append(f"replaced: {key}")
    return fallback


def from_dict(data: dict) -> tuple[CaptionStyle, list[str]]:
    """A style from a style file: only known fields with sane values are taken (anything else is ignored and noted).
    Numbers are limited to RANGES (NaN and Infinity are ignored). Returns the style and notes for the user."""
    notes, values = [], {}
    default = CaptionStyle()
    for key, value in (data or {}).items():
        if key not in STYLE_FIELDS:
            notes.append(f"ignored: {key}")
            continue
        want = type(getattr(default, key))
        number = _number(value) if want in (float, int) else None
        if want is float and number is not None:
            values[key] = _limited(key, number)
            if values[key] != number:
                notes.append(f"limited: {key}")
        elif want is int and number is not None:
            limited = _limited(key, number)
            if limited != number:
                notes.append(f"limited: {key}")
            values[key] = int(limited)
        elif want is bool and isinstance(value, bool):
            values[key] = value
        elif want is str and isinstance(value, str) and len(value) <= 80:
            values[key] = value
        elif want is list and isinstance(value, list) and all(isinstance(v, str) and HEX.match(v) for v in value):
            values[key] = value[:3]
        else:
            notes.append(f"ignored: {key}")
    style = CaptionStyle(**{**asdict(default), **values})
    for key in (
        "color",
        "outline_color",
        "shadow_color",
        "glow_color",
        "box_color",
        "extrude_color",
        "highlight_color",
    ):
        if not HEX.match(getattr(style, key)):
            setattr(style, key, getattr(default, key))
            notes.append(f"replaced: {key}")
    style.animation = _choice("animation", style.animation, ANIMATIONS, "none", notes)
    style.box = _choice("box", style.box, BOXES, "none", notes)
    style.case = _choice("case", style.case, CASES, "as_is", notes)
    style.align = _choice("align", style.align, ALIGNS, "center", notes)
    style.highlight = _choice("highlight", style.highlight, HIGHLIGHTS, default.highlight, notes)
    style.position = _choice("position", style.position, ("bottom", "top", "custom"), "bottom", notes)
    style.valign = _choice("valign", style.valign, ("top", "middle", "bottom"), "middle", notes)
    style.fit = _choice("fit", style.fit, ("wrap", "scale"), "wrap", notes)
    # the box's limits; a rotation is wrapped into -180..180 by clamp, so only one outside that range is a change
    box = clamp(Box(style.x, style.y, style.max_width, style.box_h, style.rotation))
    for key, before, after in (
        ("x", style.x, box.x),
        ("y", style.y, box.y),
        ("max_width", style.max_width, box.w),
        ("box_h", style.box_h, box.h),
    ):
        if before != after:
            notes.append(f"limited: {key}")
    if not -180.0 <= style.rotation <= 180.0:
        notes.append("limited: rotation")
    style.x, style.y, style.max_width, style.box_h, style.rotation = box.x, box.y, box.w, box.h, box.rotation
    text_scale = min(MAX_SCALE, max(MIN_SCALE, style.text_scale))
    if text_scale != style.text_scale:
        notes.append("limited: text_scale")
    style.text_scale = text_scale
    return style, notes


def load_style_file(text: str) -> tuple[list[CaptionStyle], list[str]]:
    """A style file: one style or a list of them."""
    data = json.loads(text)
    items = data if isinstance(data, list) else [data]
    styles, notes = [], []
    for item in items:
        s, n = from_dict(item if isinstance(item, dict) else {})
        styles.append(s)
        notes += n
    return styles, notes


def save_style_file(styles: list[CaptionStyle]) -> str:
    return json.dumps([asdict(s) for s in styles], indent=1)


def preset(name: str, **changes) -> CaptionStyle:
    return CaptionStyle(**{**asdict(CaptionStyle()), "name": name, **changes})


PRESETS = [
    preset("Classic"),  # Nunito bold white on a dark bar
    preset("Bright Highlight", case="upper", letter_spacing=2.0, box="none", outline=3.0, highlight="color",
           highlight_color="#ffd23f", shadow=6.0),
    preset("Clean White", font="Montserrat", weight=600, color="#ffffff", box="none", shadow=8.0, shadow_dy=2.0),
    preset("Yellow Classic", font="Roboto Slab", weight=600, color="#ffe14d", box="none", outline=2.5,
           outline_color="#000000"),
    preset("Bold Outline", font="Anton", weight=400, case="upper", color="#ffffff", box="none", outline=6.0,
           size=0.065),
    preset("Neon Glow", font="Montserrat", weight=800, color="#ffffff", box="none", glow=18.0, glow_color="#ff2bd6",
           glow_opacity=0.9),
    preset("Gradient Pop", font="Archivo Black", weight=400, gradient=["#ff5f6d", "#ffc371"], box="none",
           outline=3.0, outline_color="#1a0000", animation="pop_word"),
    preset("Newsroom Bar", font="Oswald", weight=600, case="upper", color="#ffffff", box="band", box_color="#0b7268",
           box_opacity=0.95, align="left", x=0.08),
    preset("Typewriter", font="Space Mono", weight=400, color="#f2f2f2", box="rounded", box_opacity=0.65,
           animation="typewriter", size=0.045),
    preset("Handwritten", font="Caveat", weight=700, color="#fff7e6", box="none", shadow=6.0, size=0.07),
    preset("Comic", font="Bangers", weight=400, case="upper", color="#ffe600", box="none", outline=5.0,
           extrude=6.0, extrude_color="#e63946", letter_spacing=1.5, animation="bounce"),
    preset("Minimal Lowercase", font="Nunito", weight=400, case="lower", color="#ffffff", box="none", shadow=4.0,
           size=0.045),
    preset("Karaoke", font="Montserrat", weight=800, color="#ffffff", box="pill", box_opacity=0.6,
           highlight="box", highlight_color="#0b7268", animation="pop_line"),
    preset("Cinema Serif", font="Playfair Display", weight=600, italic=True, color="#fff6e8", box="none",
           shadow=10.0, shadow_dy=3.0, animation="fade"),
]  # fmt: skip


def apply_case(text: str, style: CaptionStyle) -> str:
    return text.upper() if style.case == "upper" else text.lower() if style.case == "lower" else text


def _mix_hex(a: str, b: str, k: float) -> str:
    """Mix two colours (#rrggbb or #rrggbbaa). If either has alpha, the result has alpha (a missing one is ff);
    two 6-digit colours give a 6-digit colour, as before."""
    ca = [int(a[i : i + 2], 16) for i in range(1, len(a), 2)]
    cb = [int(b[i : i + 2], 16) for i in range(1, len(b), 2)]
    if len(ca) == 4 or len(cb) == 4:
        ca += [255] * (4 - len(ca))
        cb += [255] * (4 - len(cb))
    return "#" + "".join(f"{round(x + (y - x) * k):02x}" for x, y in zip(ca, cb, strict=True))


def blend(a: CaptionStyle, b: CaptionStyle, k: float) -> CaptionStyle:
    """A style part of the way (k = 0..1) from a to b, for the short change when a preset is chosen (preview only).
    Numbers and colours move; a box that appears or goes fades; the font and other choices change at once."""
    k = max(0.0, min(1.0, k))
    da, db = asdict(a), asdict(b)
    out = dict(db)
    for name, vb in db.items():
        va = da[name]
        if isinstance(vb, bool) or va == vb:
            continue
        if isinstance(vb, int | float) and isinstance(va, int | float):
            out[name] = va + (vb - va) * k if isinstance(vb, float) else round(va + (vb - va) * k)
        elif isinstance(vb, str) and vb.startswith("#") and isinstance(va, str) and va.startswith("#"):
            out[name] = _mix_hex(va, vb, k)
    if a.box != b.box:
        if b.box == "none":
            out["box"], out["box_color"], out["box_opacity"] = a.box, a.box_color, a.box_opacity * (1 - k)
        elif a.box == "none":
            out["box_opacity"] = b.box_opacity * k
    if a.gradient != b.gradient and k < 0.5:
        out["gradient"] = list(a.gradient)
    return CaptionStyle(**out)
