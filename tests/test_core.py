"""Tests for core.py's video tracking and hiding: the Android app's unit tests (TrackerTest, PlaceFacesTest,
SteadyTest, HideSizesTest), ported. No photos or videos needed.

Run:  python tests/test_core.py
"""

import math
import sys
import traceback
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core  # noqa: E402
from core import (  # noqa: E402
    BETWEEN,
    BLOCK_MIN,
    BLUR_MIN,
    BRIDGED,
    COVER_MAX,
    FOLLOWED,
    PADDED,
    SEEN,
    STRENGTH_MAX,
    STRETCH_MAX,
    Analysis,
    Face,
    Placed,
    Settings,
    Sighting,
    Tracker,
)

FPS = 30.0
tests = []


def test(fn):
    tests.append(fn)
    return fn


def near(a, b, tol):
    return abs(a - b) <= tol


# ---------- Tracker ----------


def follow(step, frames):
    tracker = Tracker(step)
    return [[t.id for t in tracker.update(faces) if t.missed == 0] for faces in frames]


@test
def a_fast_face_keeps_its_number():
    frames = [[Face(100 + 100 * i, 300, 110, 130, 0.9)] for i in range(20)]
    ids = follow(3, frames)
    assert {i for f in ids for i in f} == {1}, ids


@test
def a_still_face_keeps_its_number():
    frames = [[Face(500 + i % 2, 300, 80, 100, 0.8)] for i in range(30)]
    assert {i for f in follow(1, frames) for i in f} == {1}


@test
def two_faces_passing_each_other_keep_their_numbers():
    frames = []
    for i in range(50):
        pair = [Face(100 + 20 * i, 300, 80, 100, 0.9), Face(1100 - 20 * i, 300, 80, 100, 0.9)]
        frames.append(pair if abs((100 + 20 * i) - (1100 - 20 * i)) > 90 else [])
    tracker = Tracker(1)
    first_seen = {}
    for faces in frames:
        for t in tracker.update(faces):
            if t.missed == 0:
                first_seen.setdefault(t.id, t.x)
    last = {t.id: t.x for t in tracker.tracks if t.missed == 0}
    assert set(last) == {1, 2}, last
    assert first_seen[1] < 500 and last[1] > 900
    assert first_seen[2] > 700 and last[2] < 300


@test
def a_new_face_far_away_gets_a_new_number():
    frames = [[Face(100, 100, 80, 100, 0.9)], [Face(100, 100, 80, 100, 0.9), Face(900, 600, 80, 100, 0.9)]]
    assert follow(1, frames) == [[1], [1, 2]]


@test
def a_much_bigger_sighting_is_not_the_same_face():
    ids = follow(1, [[Face(100, 100, 80, 100, 0.9)], [Face(60, 50, 320, 400, 0.9)]])
    assert 1 not in ids[1], ids


# ---------- place_faces ----------

COUNT = 60
EVERY = [True] * COUNT


def at(frame, x, y=300.0, w=80.0):
    return Sighting(frame, x, y, w, 100.0, 0.9)


def place(sightings, looked=EVERY, **kw):
    return core.place_faces({1: sightings}, looked, FPS, 1920, 1080, **kw)


def kinds(sightings, looked=EVERY, **kw):
    return {f: boxes[0].kind for f, boxes in enumerate(place(sightings, looked, **kw)) if boxes}


@test
def a_short_loss_is_filled_in():
    s = [at(i, 500 + 5 * i) for i in range(10, 21)] + [at(i, 500 + 5 * i) for i in range(30, 41)]
    k = kinds(s)
    for f in range(21, 30):
        assert k[f] == BRIDGED, (f, k.get(f))
    assert near(place(s)[25][0].x, 500 + 5 * 25, 0.01)


@test
def a_long_loss_is_not_filled_in():
    s = [at(i, 500) for i in range(5, 11)] + [at(i, 500) for i in range(31, 37)]
    k = kinds(s)
    for f in range(11, 14):
        assert k[f] == PADDED, f
    for f in range(14, 28):
        assert f not in k, f
    for f in range(28, 31):
        assert k[f] == PADDED, f


@test
def no_filling_in_when_lost_at_the_edge_and_back_elsewhere():
    k = kinds([at(10, 1840), at(11, 1845), at(16, 1760), at(17, 1760)])
    for f in range(12, 16):
        assert k.get(f) != BRIDGED, (f, k.get(f))


@test
def a_face_cut_off_by_the_edge_that_stays_put_is_filled_in():
    k = kinds([at(10, 756, 0), at(11, 756, 0), at(16, 758, 1), at(17, 758, 1)])
    for f in range(12, 16):
        assert k[f] == BRIDGED, f


@test
def padding_never_goes_past_the_edge():
    s = [at(i, 1780 + 10 * (i - 40)) for i in range(40, 46)]
    boxes = place(s)
    for f in range(46, 49):
        assert near(boxes[f][0].x, 1830, 0.01)
    for f in range(46, 51):
        for b in boxes[f]:
            assert b.x + b.w <= 1920
    leaving = [at(i, 1800 + 10 * (i - 40)) for i in range(40, 46)]
    assert 46 not in kinds(leaving)


@test
def a_short_follow_still_gets_three_frames_after():
    s = [at(i, 500) for i in range(20, 31)]
    k = kinds(s, followed={1: {31: (505, 300, 80, 100)}}, peaks={1: 0.9})
    assert k[31] == FOLLOWED and k[32] == PADDED and k[33] == PADDED and 34 not in k, k


@test
def a_fast_pan_is_not_a_scene_cut_but_a_real_cut_is():
    import cv2

    rng = np.random.default_rng(11)
    # a busy street at the scale of people (blobs about 60 px), and another place for the real cut
    world = cv2.resize(rng.integers(0, 255, (12, 50), dtype=np.uint8), (3000, 720), interpolation=cv2.INTER_CUBIC)
    other = cv2.resize(rng.integers(0, 255, (12, 22), dtype=np.uint8), (1280, 720), interpolation=cv2.INTER_CUBIC)
    frames = [world[:, x : x + 1280] for x in range(0, 1600, 90)]  # a whip pan: 7% of the width per frame
    tiny = [core.tiny_copy(f) for f in frames]
    moved = [float(cv2.mean(cv2.absdiff(a, b))[0]) for a, b in zip(tiny, tiny[1:])]
    assert max(moved) > core.CUT_DIFFERENCE  # (the old test called this a cut)
    assert not any(core.is_scene_cut(a, b) for a, b in zip(tiny, tiny[1:]))
    assert core.is_scene_cut(tiny[3], core.tiny_copy(other))


@test
def padding_never_crosses_a_scene_cut():
    cuts = [False] * COUNT
    cuts[20] = cuts[41] = True
    k = kinds([at(i, 500) for i in range(20, 41)], cuts=cuts)
    assert 19 not in k and 41 not in k and k[20] == SEEN


@test
def padding_keeps_the_sightings_own_box():
    s = [at(i, 600 + 30 * (i - 40)) for i in range(40, 46)]
    boxes = place(s)
    for f in range(46, 49):
        assert near(boxes[f][0].x, 750, 0.01)
    assert not boxes[49]


@test
def three_frames_before_and_after():
    k = kinds([at(30, 500)])
    assert set(k) == set(range(27, 34)) and k[30] == SEEN


@test
def frames_skipped_by_the_speed_setting_are_filled_in():
    looked = [i % 3 == 0 for i in range(COUNT)]
    k = kinds([at(i * 3, 400 + 9 * i) for i in range(11)], looked)
    assert k[1] == BETWEEN and k[2] == BETWEEN and k[3] == SEEN


@test
def a_long_loss_followed_with_the_picture_is_covered_where_the_picture_says():
    s = [at(i, 500) for i in range(10, 16)] + [at(i, 500) for i in range(46, 51)]
    followed = {f: (500 + 200 * math.sin((f - 15) / 30 * math.pi), 300, 80, 100) for f in range(16, 46)}
    placed = place(s, followed={1: followed}, peaks={1: 0.9})
    for f in range(16, 46):
        b = placed[f][0]
        assert b.kind == FOLLOWED and near(b.x, followed[f][0], 0.01), f
    assert placed[16][0].vx > 15


@test
def a_new_face_is_covered_backwards_from_where_it_was_first_found():
    s = [at(i, 600) for i in range(20, 31)]
    back = {f: (600 - 10 * (20 - f), 300, 80, 100) for f in range(12, 20)}
    k = kinds(s, before={1: back})
    for f in range(12, 20):
        assert k[f] == FOLLOWED, f
    assert 11 not in k and k[20] == SEEN


# ---------- steady ovals ----------


def seen(cx, cy, w=100.0, h=125.0, marks=None):
    return Placed(1, cx - w / 2, cy - h / 2, w, h, SEEN, 0.9, marks=marks)


def steady(run, trace=None):
    return core._steady_run(run, FPS, 1920, 1080, trace)


def noise(i, amount):
    return (((i * 7919) % 13) / 6 - 1) * amount


def mid_x(p):
    return p.oval[0] + p.oval[2] / 2


@test
def a_still_face_keeps_a_still_oval():
    run = [
        seen(500 + noise(i, 4), 400 + noise(i + 3, 4), 100 * (1 + noise(i + 5, 0.06)), 125 * (1 + noise(i + 9, 0.06)))
        for i in range(90)
    ]
    out = steady(run)[10:-10]
    widths = [p.oval[2] for p in out]
    assert (max(widths) - min(widths)) / np.mean(widths) < 0.03, max(widths) - min(widths)
    for a, b in zip(out, out[1:]):
        assert abs(mid_x(a) - mid_x(b)) < 1.5


@test
def the_oval_always_holds_the_real_box():
    run = [seen(300 + 8 * i + noise(i, 5), 400 + noise(i + 2, 5), 100 * (1 + noise(i + 4, 0.08))) for i in range(60)]
    for i, p in enumerate(steady(run)):
        o, q = p.oval, run[i]
        scale = core._hold_scale_at(
            o[0] + o[2] / 2, o[1] + o[3] / 2, o[2], o[3], p.angle, q.x + q.w / 2, q.y + q.h / 2, q.w, q.h
        )
        assert scale <= 1.0001, (i, scale)


@test
def no_lag_on_a_moving_face():
    out = steady([seen(300 + 12 * i, 400) for i in range(60)])
    for i in range(10, 50):
        assert near(mid_x(out[i]), 300 + 12 * i, 0.5), i


@test
def grows_at_once_shrinks_slowly():
    w = [p.oval[2] for p in steady([seen(600, 400, 140 if 40 <= i < 70 else 100) for i in range(120)])]
    for i in range(40, 70):
        assert w[i] >= 140, (i, w[i])
    assert w[71] > 120 and w[85] < 104, (w[71], w[85])


@test
def a_still_face_is_covered_at_most_1_6_times():
    run = [
        seen(500 + noise(i, 6), 400 + noise(i + 3, 6), 100 * (1 + noise(i + 5, 0.08)), 125 * (1 + noise(i + 9, 0.08)))
        for i in range(90)
    ]
    sizes = {}
    out = steady(run, lambda k, w, h: sizes.__setitem__(k, (w, h)))
    for i, p in enumerate(out):
        o, q = p.oval, run[i]
        face, face_h = max(sizes[i][0], q.w), max(sizes[i][1], q.h)
        own_w, own_h = core._hold_size(
            o[0] + o[2] / 2, o[1] + o[3] / 2, p.angle, q.x + q.w / 2, q.y + q.h / 2, q.w, q.h
        )
        assert o[2] <= max(COVER_MAX / 1.3 * face, own_w) + 0.01, i
        assert o[3] <= max(COVER_MAX / 1.5 * face_h, own_h) + 0.01, i


@test
def movement_is_not_counted_twice():
    out = steady([seen(300 + 7 * i, 400, 60, 76) for i in range(60)])
    for i in range(10, 50):
        assert out[i].oval[2] <= 60 * (1 + STRETCH_MAX) + 0.5, (i, out[i].oval[2])
        assert out[i].oval[3] <= 76 * COVER_MAX / 1.5 + 0.5, (i, out[i].oval[3])


@test
def a_one_frame_jump_is_ignored():
    out = steady([seen(560 if i == 30 else 500, 400) for i in range(60)])
    assert near(mid_x(out[30]), 500, 1) and out[30].oval[2] < 110


@test
def the_stretch_fades_when_the_movement_stops():
    run = [seen(300 + 15 * min(i, 30), 400) for i in range(70)]
    out = steady(run)
    still = out[65].oval[2]
    assert out[20].oval[2] > still * 1.1
    face = max(out[20].strength_width, run[20].w)
    assert out[20].oval[2] <= face * (1 + STRETCH_MAX) + 1
    assert near(out[42].oval[2], still, still * 0.03), (out[42].oval[2], still)


@test
def a_weak_face_handed_over_to_a_sure_one_is_hidden_too():
    a = Analysis(FPS, 0, ())
    for f in range(40):
        boxes = []
        if f < 20:
            boxes.append(Placed(1, 300, 450, 130, 160, SEEN, 0.47))
        if f >= 15:
            boxes.append(Placed(2, 310, 455, 140, 170, SEEN, 0.9))
        boxes.append(Placed(3, 1200, 300, 60, 70, SEEN, 0.35))
        a.put(f, boxes, True, {1: 0.47, 2: 0.9, 3: 0.35})
    a.stop = 40
    core.link_handovers(a)
    assert near(a.tracks[1]["peak"], 0.9, 0.001) and near(a.tracks[3]["peak"], 0.35, 0.001)
    assert any(p.id == 1 for p in core.hidden_boxes(a, 5, Settings(score=0.6), {}))


@test
def the_tilt_comes_from_the_eyes():
    r = math.radians(20)

    def marks(cx, cy):
        dx, dy = 20 * math.cos(r), 20 * math.sin(r)
        return [cx - dx, cy - dy, cx + dx, cy + dy, cx, cy + 25, cx - 15, cy + 45, cx + 15, cy + 45]

    out = steady([seen(500, 420, marks=marks(500, 400)) for _ in range(40)])
    assert near(out[20].angle, 20, 0.5), out[20].angle


@test
def a_track_shorter_than_the_smoothing_keeps_its_length():
    for n in (1, 2, 5, 18):
        out = steady([seen(500, 400) for _ in range(n)])
        assert len(out) == n and all(near(p.strength_width, 100, 0.01) for p in out), n


# ---------- hiding sizes ----------


def sizes(width, style, strength=0.3, softness=0.15):
    return core.hide_sizes(width, Settings(style=style, blur=strength, feather=softness))


@test
def a_big_face_gets_sizes_from_its_own_width():
    edge, blur, _ = sizes(600, "blur")
    assert near(blur, 180, 0.01) and near(edge, 90, 0.01)
    assert near(sizes(40, "blur")[1], 12, 0.01)
    assert blur > sizes(152, "blur")[1] * 3


@test
def block_size_comes_from_the_face_too():
    assert sizes(600, "pixelate")[2] == 99 and sizes(40, "pixelate")[2] == 6 and sizes(5, "pixelate")[2] == 3
    assert sizes(600, "pixelate")[1] == 0


@test
def the_weakest_setting_still_hides_a_face():
    assert sizes(268, "blur", 0.05) == sizes(268, "blur", BLUR_MIN)
    assert sizes(268, "pixelate", 0.05) == sizes(268, "pixelate", BLOCK_MIN)
    assert sizes(268, "blur", 0.0)[1] >= 268 * 0.15 - 0.01
    assert 268 / sizes(268, "pixelate", 0.0)[2] <= 7.5
    assert sizes(268, "blur", 0.9) == sizes(268, "blur", STRENGTH_MAX)


@test
def a_big_face_among_small_ones_is_hidden_as_strongly_as_alone():
    """The privacy bug in the old blur_faces: the average width of all faces set the blur."""
    rng = np.random.default_rng(3)
    img = rng.integers(0, 255, (900, 1400, 3), dtype=np.uint8)
    big = (100, 100, 500, 600)
    for hardened in (False, True):
        s = Settings(style="blur", hardened=hardened)
        # Hardened adds fresh noise each time: the same noise for both, so only the strength can differ
        core.HARDEN_RNG = np.random.default_rng(1)
        alone = core.blur_faces(img, [big], s)
        core.HARDEN_RNG = np.random.default_rng(1)
        crowd = core.blur_faces(img, [big] + [(800 + 120 * k, 700, 40, 50) for k in range(4)], s)
        core.HARDEN_RNG = None
        assert np.array_equal(alone[100:700, 100:600], crowd[100:700, 100:600]), hardened


@test
def nothing_changes_outside_the_oval():
    """The soft edge lies inside the oval: pixels outside the drawn line are untouched."""
    rng = np.random.default_rng(4)
    img = rng.integers(0, 255, (400, 400, 3), dtype=np.uint8)
    for style in ("blur", "pixelate", "solid"):
        out = core.blur_faces(img, [core.Cover(100, 100, 200, 200)], Settings(style=style))
        yy, xx = np.mgrid[0:400, 0:400]
        # The oval is 130 x 150 around (200, 200); drawing it can touch at most one pixel past the line
        outside = ((xx - 200) / 130) ** 2 + ((yy - 200) / 150) ** 2 > 1.01**2
        assert np.array_equal(out[outside], img[outside]), style
        centre = out[190:210, 190:210].astype(int) - img[190:210, 190:210]
        assert np.abs(centre).mean() > 10, style


@test
def a_cover_far_outside_the_picture_or_not_a_real_number_changes_nothing_and_costs_nothing():
    """A cover wholly off the picture is skipped (a Pixelate grid reaching out to it was gigabytes); a box or a
    setting that is NaN or infinity (a damaged file) never crashes: the box draws nothing, the setting is the
    default."""
    import time

    from engine import redaction, render

    rng = np.random.default_rng(5)
    img = rng.integers(0, 255, (300, 400, 3), dtype=np.uint8)
    far = [
        core.Cover(-1e9, 100, 200, 200),
        core.Cover(1e9, 1e9, 200, 200),
        core.Cover(100, -5000, 200, 200),
        core.Cover(400 + 140, 0, 200, 200),  # its oval (130 wide each side of x = 640) ends past the right edge
    ]
    nan = float("nan")
    broken = [core.Cover(nan, 100, 50, 50), core.Cover(10, 10, float("inf"), 50)]
    for style in ("blur", "pixelate", "solid"):
        for hardened in (False, True):
            s = Settings(style=style, hardened=hardened)
            start = time.perf_counter()
            assert np.array_equal(core.blur_faces(img, far, s), img), (style, hardened)
            assert time.perf_counter() - start < 1.0, "an off-picture cover still did work"
            assert not render.coverage(img.shape, far, s).any()
            for bad in broken:
                for use_coverage in (False, True):
                    try:
                        if use_coverage:
                            render.coverage(img.shape, [bad], s)
                        else:
                            core.blur_faces(img, [bad], s)
                    except ValueError:
                        pass
                    else:
                        raise AssertionError("a box that can't be placed was left out without a word")
            # A turn that isn't a number: the face is covered as an upright oval
            upright = render.coverage(img.shape, [core.Cover(100, 50, 150, 180)], s)
            assert np.array_equal(render.coverage(img.shape, [core.Cover(100, 50, 150, 180, angle=nan)], s), upright)
            assert not np.array_equal(core.blur_faces(img, [core.Cover(100, 50, 150, 180, angle=nan)], s), img)
            # A NaN strength or soft edge is the default one: the same pixels
            redaction.HARDEN_RNG = np.random.default_rng(1)
            want = core.blur_faces(img, [core.Cover(100, 50, 150, 180)], s)
            redaction.HARDEN_RNG = np.random.default_rng(1)
            got = core.blur_faces(
                img,
                [core.Cover(100, 50, 150, 180)],
                Settings(style=style, hardened=hardened, blur=nan, feather=float("inf")),
            )
            redaction.HARDEN_RNG = None
            assert np.array_equal(want, got), (style, hardened)
    assert redaction.hide_sizes(nan, Settings()) == redaction.hide_sizes(1.0, Settings())


@test
def noise_patterns_are_kept_for_the_faces_drawn_last_and_forgotten_one_at_a_time():
    from engine import redaction

    redaction.NOISE_PATTERNS.clear()
    for key in range(redaction.PATTERNS_KEPT + 10):
        redaction._noise((8, 8, 3), 1.0, key, 0)
        if key == 5:
            first = redaction.NOISE_PATTERNS[0]
        if key > 5:
            redaction._noise((8, 8, 3), 1.0, 0, 0)  # face 0 is on screen all the time
    assert len(redaction.NOISE_PATTERNS) == redaction.PATTERNS_KEPT
    assert redaction.NOISE_PATTERNS[0] is first, "a face drawn in every frame lost its pattern (it would flicker)"
    assert 1 not in redaction.NOISE_PATTERNS and redaction.PATTERNS_KEPT + 9 in redaction.NOISE_PATTERNS
    redaction.NOISE_PATTERNS.clear()


@test
def an_upside_down_face_whose_eye_line_crosses_180_degrees_keeps_its_tilt():
    """The eye line's angle jumps between +179 and -179 degrees: smoothed as plain numbers, two frames of +179 and
    one of -179 made a 60 degree tilt (an oval turned across the face)."""
    run = []
    for i in range(30):
        dy = 1.0 if i % 3 else -1.0  # eyes nearly level, the right eye LEFT of the left eye: upside down
        marks = [1000.0, 500.0, 960.0, 500.0 + dy, 980.0, 470.0, 990.0, 450.0, 970.0, 450.0]
        run.append(seen(980.0, 490.0, marks=marks))
    for b in steady(run):
        off = b.angle % 180.0
        assert min(off, 180.0 - off) < 5.0, b.angle


@test
def a_steady_run_with_no_frame_rate_or_zero_widths_does_not_crash():
    run = [seen(500.0 + 30 * i, 400.0) for i in range(10)]
    assert len(core._steady_run(run, 0.0, 1920, 1080)) == 10
    flat = [Placed(1, 500.0 + 30 * i, 400.0, 0.0, 0.0, SEEN, 0.9) for i in range(10)]
    assert len(core._steady_run(flat, FPS, 1920, 1080)) == 10


class _FakeCapture:
    def __init__(self, width, fail_after=None):
        self.width, self.fail_after, self.reads, self.released = width, fail_after, 0, False

    def isOpened(self):
        return True

    def get(self, prop):
        import cv2

        return {cv2.CAP_PROP_FPS: 30.0, cv2.CAP_PROP_FRAME_WIDTH: self.width, cv2.CAP_PROP_FRAME_HEIGHT: 360,
                cv2.CAP_PROP_FRAME_COUNT: 20}.get(prop, 0.0)  # fmt: skip

    def set(self, prop, value):
        return True

    def read(self):
        self.reads += 1
        if self.fail_after is not None and self.reads > self.fail_after:
            raise RuntimeError("the decoder broke")
        return True, np.full((360, max(self.width, 1), 3), 90, np.uint8)

    def release(self):
        self.released = True


@test
def an_analysis_whose_reading_fails_fails_and_one_with_no_picture_size_is_not_opened():
    """A frame that can't be read must fail the analysis (it used to end there, as if the video were shorter, and
    the faces after it were never found)."""
    import threading

    from engine import tracking

    real = tracking.open_video
    try:
        broken = _FakeCapture(640, fail_after=5)
        tracking.open_video = lambda path: broken
        try:
            tracking.analyze_video("x.mp4", Settings(), lambda f: None, threading.Event())
        except RuntimeError as e:
            assert "decoder" in str(e)
        else:
            raise AssertionError("an analysis cut short by a read error was given as complete")
        assert broken.released
        sizeless = _FakeCapture(0)
        tracking.open_video = lambda path: sizeless
        assert tracking.analyze_video("x.mp4", Settings(), lambda f: None, threading.Event()) is None
        assert sizeless.released and sizeless.reads == 0
    finally:
        tracking.open_video = real


# ---------- sticker covers ----------


@test
def a_sticker_covers_exactly_the_solid_oval_and_nothing_shows_through():
    """Sticker: an opaque disc with the picture on it, cut to the SAME oval as Solid. Two different pictures under
    the same cover give the same pixels inside it (nothing of the face shows through the emoji's clear parts), and
    nothing outside the oval changes."""
    from engine import render

    rng = np.random.default_rng(21)
    a = rng.integers(0, 255, (400, 400, 3), dtype=np.uint8)
    b = rng.integers(0, 255, (400, 400, 3), dtype=np.uint8)
    for angle in (0.0, 30.0):
        cover = core.Cover(100, 80, 200, 240, angle=angle)
        sticker = Settings(style="sticker", sticker="cat")
        solid = Settings(style="solid")
        assert np.array_equal(render.coverage(a.shape, [cover], sticker), render.coverage(a.shape, [cover], solid))
        out_a, out_b = core.blur_faces(a, [cover], sticker), core.blur_faces(b, [cover], sticker)
        mask = render.coverage(a.shape, [cover], sticker)
        assert np.array_equal(out_a[~mask], a[~mask]), "a pixel outside the oval changed"
        inner = np.zeros(a.shape[:2], np.uint8)
        shrunk = core.Cover(100 + 30, 80 + 36, 200 - 60, 240 - 72, angle=angle)  # well inside: past the soft edge
        inner[render.coverage(a.shape, [shrunk], solid)] = 1
        assert np.array_equal(out_a[inner > 0], out_b[inner > 0]), "the face shows through the sticker"


@test
def a_sticker_turns_with_the_face_and_an_unknown_or_missing_one_still_covers():
    from engine import stickers

    img = np.full((300, 300, 3), 128, np.uint8)
    s = Settings(style="sticker", sticker="smile")
    upright = core.blur_faces(img, [core.Cover(50, 30, 200, 240)], s)
    turned = core.blur_faces(img, [core.Cover(50, 30, 200, 240, angle=90)], s)
    assert not np.array_equal(upright, turned), "the sticker did not turn with the face"
    assert stickers.known("no-such-sticker") == stickers.DEFAULT
    assert stickers.known(["not", "text"]) == stickers.DEFAULT and stickers.known(None) == stickers.DEFAULT
    # A face (or area) far bigger than the picture: the sticker is drawn at the patch's own size, never a huge copy
    import tracemalloc

    tracemalloc.start()
    part = stickers.patch((300, 400), 200, 150, 40000, 50000, 30.0, "cat")
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert part.shape == (300, 400, 3) and peak < 50_000_000, peak
    unknown = core.blur_faces(img, [core.Cover(50, 30, 200, 240)], Settings(style="sticker", sticker="nope"))
    assert np.array_equal(unknown, upright)  # (an unknown id is the default sticker)
    real = stickers.original
    try:
        stickers.original = lambda sid: None  # the picture's file is missing: the opaque disc alone
        disc = core.blur_faces(img, [core.Cover(50, 30, 200, 240)], s)
    finally:
        stickers.original = real
    centre = disc[150, 150].astype(int)
    assert np.array_equal(centre, np.array(stickers.STICKERS["smile"][2])), centre
    assert len(stickers.listing()) == len(stickers.STICKERS) and all(x["path"] for x in stickers.listing())


@test
def a_photo_covered_with_stickers_passes_the_leak_check():
    """The leak check searches the SAVED photo for faces: a smiling-face sticker inside its cover is never reported
    as a face that was missed (the whole export path, as the app saves it)."""
    import tempfile

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import make_test_media

    for sid in ("smile", "cool", "cat"):
        folder = Path(tempfile.mkdtemp())
        src = folder / "in.png"
        assert core.imwrite(src, make_test_media.photo())
        s = Settings(style="sticker", sticker=sid)
        report = {}
        core.process_image(src, folder, core.make_detector(s), s, None, None, report)
        assert report["faces"] == 3, report
        result = core.leak_check(report["path"], report["hidden"], [], s.coverage)
        assert result is not None
        assert core.serious_leaks(result) == [], (sid, result["leaks"])


if __name__ == "__main__":
    failed = 0
    for fn in tests:
        try:
            fn()
            print("PASS", fn.__name__)
        except Exception:
            failed += 1
            print("FAIL", fn.__name__)
            traceback.print_exc()
    print()
    print(f"{len(tests) - failed} of {len(tests)} passed")
    sys.exit(1 if failed else 0)
