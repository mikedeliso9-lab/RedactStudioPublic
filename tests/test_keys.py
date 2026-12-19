"""engine/keys.py: keyframe tracks (a value that changes over the frames of a video). Written from the module and
function docstrings of the contract, not from the implementation. Plain numbers and lists only: no media, no Qt.

Run:  .venv/Scripts/python -m pytest tests/test_keys.py -q
"""

from __future__ import annotations

import copy
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from engine import keys as K  # noqa: E402

EASES = ("linear", "ease_in", "ease_out", "ease_in_out")
EPS = 1e-9


def _at(track: Any, frame: int, **kw: Any) -> Any:
    """value_at, typed Any so the tests can index the result."""
    return K.value_at(track, frame, **kw)


def _mix(a: Any, b: Any, s: float, **kw: Any) -> Any:
    """mix, typed Any so the tests can take abs() and compare the result."""
    return K.mix(a, b, s, **kw)


def _span(ease: str, next_value: float = 1.0) -> dict[Any, Any]:
    """A track from frame 0 (value 0.0, with this ease) to frame 8 (next_value)."""
    return {0: {"v": 0.0, "ease": ease}, 8: next_value}


# ---------------------------------------------------------------- keys and their parts


def test_plain_value_is_hold():
    assert K.ease_of(0.5) == "hold"
    assert K.value_of(0.5) == 0.5
    assert K.ease_of([1, 2]) == "hold"
    assert K.value_of([1, 2]) == [1, 2]


def test_dict_key_has_value_and_ease():
    k = {"v": 3.0, "ease": "linear"}
    assert K.value_of(k) == 3.0
    assert K.ease_of(k) == "linear"


def test_unknown_ease_reads_as_hold():
    assert K.ease_of({"v": 1.0, "ease": "bounce"}) == "hold"


def test_key_builds_the_stored_form():
    assert K.key(3, "linear") == {"v": 3.0, "ease": "linear"}
    assert type(K.key(3, "linear")["v"]) is float


def test_key_default_ease_is_hold():
    k = K.key(1.5)
    assert k["ease"] == "hold"
    assert k["v"] == 1.5


def test_key_unknown_ease_is_hold():
    assert K.key(1.0, "bogus")["ease"] == "hold"


def test_key_list_value_is_list_of_floats():
    v = K.key([1, 2, 3], "ease_in")["v"]
    assert v == [1.0, 2.0, 3.0]
    assert type(v) is list
    assert all(type(x) is float for x in v)


def test_frames_sorted_ints_from_mixed_int_and_str():
    track = {"10": 1.0, 2: 0.0, "5": 0.5}
    assert K.frames(track) == [2, 5, 10]
    assert all(type(f) is int for f in K.frames(track))


def test_frames_of_none_and_empty_is_empty():
    assert K.frames(None) == []
    assert K.frames({}) == []


def test_get_finds_str_key_by_int_frame():
    track = {"7": 0.5}
    assert K.get(track, 7) == 0.5


def test_get_returns_stored_dict_key():
    track = {4: {"v": 2.0, "ease": "linear"}}
    assert K.get(track, 4) == {"v": 2.0, "ease": "linear"}


def test_get_missing_is_none():
    assert K.get({4: 1.0}, 5) is None
    assert K.get(None, 5) is None
    assert K.get({}, 5) is None


# ---------------------------------------------------------------- shape


def test_shape_clamps_t():
    assert K.shape(-1.0, "linear") == 0.0
    assert K.shape(2.0, "linear") == 1.0
    assert K.shape(-1.0, "ease_in") == 0.0
    assert K.shape(2.0, "ease_out") == 1.0


def test_shape_hold_is_zero_until_the_end():
    assert K.shape(0.0, "hold") == 0.0
    assert K.shape(0.5, "hold") == 0.0
    assert K.shape(0.999, "hold") == 0.0
    assert K.shape(1.0, "hold") == 1.0


def test_shape_values_at_halfway():
    assert K.shape(0.5, "linear") == 0.5
    assert K.shape(0.5, "ease_in") == 0.25
    assert K.shape(0.5, "ease_out") == 0.75
    assert K.shape(0.5, "ease_in_out") == 0.5


def test_shape_values_at_quarter():
    assert K.shape(0.25, "linear") == 0.25
    assert K.shape(0.25, "ease_in") == 0.0625
    assert abs(K.shape(0.25, "ease_out") - 0.4375) < EPS
    assert abs(K.shape(0.25, "ease_in_out") - 0.15625) < EPS


def test_shape_ends_are_exact():
    for ease in ("linear", "ease_in", "ease_out", "ease_in_out"):
        assert K.shape(0.0, ease) == 0.0
        assert K.shape(1.0, ease) == 1.0


# ---------------------------------------------------------------- mix


def test_mix_numbers_halfway():
    out = K.mix(0, 10, 0.5)
    assert out == 5.0
    assert type(out) is float


def test_mix_lists_element_by_element_returns_list_of_floats():
    out = K.mix([0, 10], (10, 20), 0.5)
    assert out == [5.0, 15.0]
    assert type(out) is list
    assert all(type(x) is float for x in out)


def test_mix_s0_and_s1_are_exact_floats():
    assert K.mix(2, 7, 0.0) == 2.0 and type(K.mix(2, 7, 0.0)) is float
    assert K.mix(2, 7, 1.0) == 7.0 and type(K.mix(2, 7, 1.0)) is float
    out0 = K.mix([1, 2], [3, 4], 0.0)
    out1 = K.mix([1, 2], [3, 4], 1.0)
    assert out0 == [1.0, 2.0] and type(out0) is list
    assert out1 == [3.0, 4.0] and type(out1) is list
    assert all(type(x) is float for x in out0 + out1)


def test_mix_angle_170_to_minus_170_goes_the_short_way():
    out = _mix(170.0, -170.0, 0.5, angles=(0,))
    assert abs(abs(out) - 180.0) < EPS
    assert -180.0 <= out <= 180.0


def test_mix_angle_10_to_minus_10_passes_zero():
    out = _mix(10.0, -10.0, 0.5, angles=(0,))
    assert abs(out) < EPS


def test_mix_angle_350_to_10_passes_zero():
    out = _mix(350.0, 10.0, 0.5, angles=(0,))
    assert abs(out) < EPS or abs(abs(out) - 360.0) < EPS


def test_mix_without_angles_takes_the_long_way():
    # Same numbers, no angle index: a plain straight line
    assert _mix(170.0, -170.0, 0.5) == 0.0


def test_mix_angle_result_stays_in_range():
    for s in (0.1, 0.3, 0.5, 0.7, 0.9):
        out = _mix(170.0, -170.0, s, angles=(0,))
        assert -180.0 <= out <= 180.0


def test_mix_angle_at_s1_is_b():
    assert _mix(170.0, -170.0, 1.0, angles=(0,)) == -170.0


def test_mix_non_angle_index_is_unaffected_in_a_list():
    out = _mix([170.0, 0.0], [-170.0, 100.0], 0.5, angles=(0,))
    assert abs(abs(out[0]) - 180.0) < EPS
    assert out[1] == 50.0


# ---------------------------------------------------------------- value_at: basics


def test_value_at_empty_track_returns_default():
    assert _at({}, 3, default=7.0) == 7.0
    assert _at({}, 3) is None


def test_value_at_none_track_returns_default():
    # Inferred from the signature (track | None); the spec only names the empty track
    assert _at(None, 3, default=7.0) == 7.0
    assert _at(None, 3) is None


def test_value_at_before_first_key_with_default_gives_default():
    track = {10: 1.0, 20: 2.0}
    assert _at(track, 5, default=-1.0) == -1.0


def test_value_at_before_first_key_without_default_gives_first_value():
    track = {10: 1.0, 20: 2.0}
    assert _at(track, 5) == 1.0


def test_value_at_before_first_key_without_default_list():
    track = {10: [1.0, 2.0], 20: [3.0, 4.0]}
    assert _at(track, 0) == [1.0, 2.0]


def test_value_at_exactly_at_keys_gives_key_value_as_float():
    track = {0: 0, 10: {"v": 4, "ease": "linear"}}
    v0 = _at(track, 0)
    v10 = _at(track, 10)
    assert v0 == 0.0 and type(v0) is float
    assert v10 == 4.0 and type(v10) is float


def test_value_at_exact_key_for_list_is_list_of_floats():
    track = {5: [1, 2]}
    out = _at(track, 5)
    assert out == [1.0, 2.0]
    assert type(out) is list
    assert all(type(x) is float for x in out)


def test_value_at_after_last_key_is_last_value():
    track = {0: {"v": 0.0, "ease": "linear"}, 10: 5.0}
    assert _at(track, 11) == 5.0
    assert _at(track, 1000) == 5.0


def test_value_at_after_last_key_with_linear_last_key_is_last_value():
    # The last key has no next key, so its ease does nothing after it
    track = {0: 1.0, 10: {"v": 3.0, "ease": "linear"}}
    assert _at(track, 50) == 3.0


def test_value_at_with_str_keys_as_from_json():
    track = {"0": {"v": 0.0, "ease": "linear"}, "10": {"v": 10.0, "ease": "linear"}}
    assert _at(track, 5) == 5.0
    assert _at(track, 10) == 10.0


def test_value_at_mixed_int_and_str_frames():
    track = {0: {"v": 0.0, "ease": "linear"}, "10": {"v": 1.0, "ease": "linear"}, 20: 2.0}
    assert _at(track, 5) == 0.5
    assert _at(track, 15) == 1.5
    assert _at(track, 20) == 2.0


# ---------------------------------------------------------------- value_at: eases between keys


def test_hold_between_keys_holds_first_value():
    track = {0: {"v": 0.0, "ease": "hold"}, 10: 1.0}
    assert _at(track, 5) == 0.0
    assert _at(track, 9) == 0.0


def test_plain_value_between_keys_holds():
    track = {0: 0.0, 10: 1.0}
    assert _at(track, 5) == 0.0


def test_linear_halfway():
    assert abs(_at(_span("linear"), 4) - 0.5) < EPS


def test_ease_in_halfway():
    assert abs(_at(_span("ease_in"), 4) - 0.25) < EPS


def test_ease_out_halfway():
    assert abs(_at(_span("ease_out"), 4) - 0.75) < EPS


def test_ease_in_out_halfway():
    assert abs(_at(_span("ease_in_out"), 4) - 0.5) < EPS


def test_eases_at_quarter_way():
    # frame 2 of a span of 8: t = 0.25
    assert abs(_at(_span("linear"), 2) - 0.25) < EPS
    assert abs(_at(_span("ease_in"), 2) - 0.0625) < EPS
    assert abs(_at(_span("ease_out"), 2) - 0.4375) < EPS
    assert abs(_at(_span("ease_in_out"), 2) - 0.15625) < EPS


def test_hold_between_keys_is_zero_at_halfway_and_quarter():
    track = _span("hold")
    assert _at(track, 2) == 0.0
    assert _at(track, 4) == 0.0


def test_between_keys_with_list_values_uses_each_element():
    track = {0: {"v": [0.0, 10.0], "ease": "linear"}, 10: [10.0, 20.0]}
    out = _at(track, 5)
    assert out == [5.0, 15.0]
    assert all(type(x) is float for x in out)


def test_ease_in_out_list_halfway():
    track = {0: {"v": [0.0, 100.0], "ease": "ease_in_out"}, 8: [8.0, 200.0]}
    out = _at(track, 4)
    assert abs(out[0] - 4.0) < EPS
    assert abs(out[1] - 150.0) < EPS


# ---------------------------------------------------------------- ease belongs to the FIRST key


def test_linear_first_key_then_hold_key_interpolates():
    track = {0: {"v": 0.0, "ease": "linear"}, 10: {"v": 1.0, "ease": "hold"}}
    assert abs(_at(track, 5) - 0.5) < EPS


def test_hold_first_key_then_linear_key_steps():
    track = {0: {"v": 0.0, "ease": "hold"}, 10: {"v": 1.0, "ease": "linear"}}
    assert _at(track, 5) == 0.0


def test_ease_of_later_span_uses_that_spans_first_key():
    # 0 -> 10 is hold (steps), 10 -> 20 is linear (interpolates)
    track = {0: {"v": 0.0, "ease": "hold"}, 10: {"v": 10.0, "ease": "linear"}, 20: 20.0}
    assert _at(track, 5) == 0.0
    assert abs(_at(track, 15) - 15.0) < EPS


# ---------------------------------------------------------------- angles through value_at


def test_value_at_angle_170_to_minus_170_halfway_is_plus_minus_180():
    track = {0: {"v": 170.0, "ease": "linear"}, 10: -170.0}
    out = _at(track, 5, angles=(0,))
    assert abs(abs(out) - 180.0) < EPS
    assert -180.0 <= out <= 180.0


def test_value_at_without_angles_170_to_minus_170_halfway_is_zero():
    track = {0: {"v": 170.0, "ease": "linear"}, 10: -170.0}
    assert abs(_at(track, 5)) < EPS


def test_value_at_angle_10_to_minus_10_halfway_is_zero():
    track = {0: {"v": 10.0, "ease": "linear"}, 10: -10.0}
    assert abs(_at(track, 5, angles=(0,))) < EPS


def test_value_at_angle_list_element_wraps_and_others_do_not():
    track = {0: {"v": [170.0, 0.0], "ease": "linear"}, 10: [-170.0, 100.0]}
    out = _at(track, 5, angles=(0,))
    assert abs(abs(out[0]) - 180.0) < EPS
    assert -180.0 <= out[0] <= 180.0
    assert out[1] == 50.0


def test_value_at_non_angle_index_is_a_straight_line():
    # Index 1 is not an angle here: a straight line from 170 to -170 passes 0
    track = {0: {"v": [0.0, 170.0], "ease": "linear"}, 10: [0.0, -170.0]}
    out = _at(track, 5, angles=(0,))
    assert out[0] == 0.0
    assert abs(out[1]) < EPS


def test_value_at_angle_at_keys_is_the_key_value():
    track = {0: {"v": 170.0, "ease": "linear"}, 10: -170.0}
    assert _at(track, 0, angles=(0,)) == 170.0
    assert _at(track, 10, angles=(0,)) == -170.0


# ---------------------------------------------------------------- put


def test_put_stores_in_place_and_returns_same_track():
    track: dict[Any, Any] = {}
    out = K.put(track, 4, 2.0)
    assert out is track
    assert K.frames(track) == [4]
    assert _at(track, 4) == 2.0


def test_put_stores_int_frame():
    track: dict[Any, Any] = {}
    K.put(track, 4, 2.0)
    assert all(type(f) is int for f in track)
    assert 4 in track


def test_put_ease_none_keeps_existing_ease():
    track: dict[Any, Any] = {4: {"v": 1.0, "ease": "ease_out"}}
    K.put(track, 4, 2.0)
    assert K.ease_of(K.get(track, 4)) == "ease_out"
    assert K.value_of(K.get(track, 4)) == 2.0


def test_put_ease_none_on_new_key_is_hold():
    track: dict[Any, Any] = {}
    K.put(track, 4, 2.0)
    assert K.ease_of(K.get(track, 4)) == "hold"


def test_put_explicit_ease_on_existing_key_replaces_it():
    track: dict[Any, Any] = {4: {"v": 1.0, "ease": "hold"}}
    K.put(track, 4, 2.0, "linear")
    assert K.ease_of(K.get(track, 4)) == "linear"


def test_put_unknown_ease_is_hold():
    track: dict[Any, Any] = {}
    K.put(track, 4, 2.0, "bogus")
    assert K.ease_of(K.get(track, 4)) == "hold"


def test_put_removes_str_duplicate():
    track: dict[Any, Any] = {"10": 1.0}
    K.put(track, 10, 2.0)
    assert K.frames(track) == [10]
    assert "10" not in track
    assert _at(track, 10) == 2.0


def test_put_list_value_stored_as_list_of_floats():
    track: dict[Any, Any] = {}
    K.put(track, 3, [1, 2])
    assert K.value_of(K.get(track, 3)) == [1.0, 2.0]


def test_put_keeps_other_keys():
    track: dict[Any, Any] = {0: 0.0}
    K.put(track, 10, 1.0)
    assert K.frames(track) == [0, 10]


# ---------------------------------------------------------------- remove


def test_remove_key_in_place():
    track: dict[Any, Any] = {0: 0.0, 10: 1.0}
    out = K.remove(track, 10)
    assert out is track
    assert K.frames(track) == [0]


def test_remove_str_key():
    track: dict[Any, Any] = {"10": 1.0, 20: 2.0}
    K.remove(track, 10)
    assert K.frames(track) == [20]


def test_remove_missing_is_fine():
    track: dict[Any, Any] = {0: 0.0}
    before = copy.deepcopy(track)
    out = K.remove(track, 99)
    assert out is track
    assert track == before


def test_remove_from_empty_track_is_fine():
    track: dict[Any, Any] = {}
    assert K.remove(track, 5) is track
    assert track == {}


# ---------------------------------------------------------------- move


def test_move_keeps_value_and_ease():
    track: dict[Any, Any] = {2: {"v": 1.0, "ease": "linear"}, 5: 3.0}
    out = K.move(track, 2, 8)
    assert out is track
    assert K.frames(track) == [5, 8]
    assert K.value_of(K.get(track, 8)) == 1.0
    assert K.ease_of(K.get(track, 8)) == "linear"
    assert K.get(track, 2) is None


def test_move_replaces_key_at_target():
    track: dict[Any, Any] = {2: {"v": 1.0, "ease": "linear"}, 5: 3.0}
    K.move(track, 2, 5)
    assert K.frames(track) == [5]
    assert K.value_of(K.get(track, 5)) == 1.0
    assert K.ease_of(K.get(track, 5)) == "linear"


def test_move_missing_old_leaves_track_unchanged():
    track: dict[Any, Any] = {2: 1.0, 5: 3.0}
    before = K.normalized(track)
    out = K.move(track, 99, 7)
    assert out is track
    assert K.normalized(track) == before


# ---------------------------------------------------------------- set_ease


def test_set_ease_changes_ease_keeps_value():
    track: dict[Any, Any] = {4: {"v": 2.0, "ease": "hold"}}
    out = K.set_ease(track, 4, "ease_in")
    assert out is track
    assert K.ease_of(K.get(track, 4)) == "ease_in"
    assert K.value_of(K.get(track, 4)) == 2.0


def test_set_ease_on_plain_value_sets_ease():
    track: dict[Any, Any] = {4: 2.0}
    K.set_ease(track, 4, "linear")
    assert K.ease_of(K.get(track, 4)) == "linear"
    assert K.value_of(K.get(track, 4)) == 2.0


def test_set_ease_unknown_is_hold():
    track: dict[Any, Any] = {4: {"v": 2.0, "ease": "linear"}}
    K.set_ease(track, 4, "bogus")
    assert K.ease_of(K.get(track, 4)) == "hold"


def test_set_ease_missing_frame_leaves_track_unchanged():
    track: dict[Any, Any] = {4: {"v": 2.0, "ease": "linear"}}
    before = copy.deepcopy(track)
    out = K.set_ease(track, 9, "ease_out")
    assert out is track
    assert track == before


# ---------------------------------------------------------------- normalized


def test_normalized_int_frames_and_dict_keys():
    track: dict[Any, Any] = {"10": 1.0, 0: {"v": [1, 2], "ease": "linear"}}
    out = K.normalized(track)
    assert set(out.keys()) == {0, 10}
    assert all(type(f) is int for f in out)
    assert out[10] == {"v": 1.0, "ease": "hold"}
    assert out[0] == {"v": [1.0, 2.0], "ease": "linear"}


def test_normalized_is_a_copy_and_original_is_unchanged():
    track: dict[Any, Any] = {"10": 1.0, 0: {"v": [1.0, 2.0], "ease": "linear"}}
    before = copy.deepcopy(track)
    out = K.normalized(track)
    assert out is not track
    assert track == before
    out[0]["v"][0] = 99.0
    out[10]["v"] = 9.0
    assert track == before


def test_normalized_none_is_empty():
    # Inferred from the signature (track | None)
    assert K.normalized(None) == {}


def test_normalized_empty_is_empty():
    assert K.normalized({}) == {}


# ---------------------------------------------------------------- old area-correction form (steps)


def test_area_corrections_hold_until_the_next_key():
    areas = {0: [10, 20, 30, 40, 0], 10: [50, 60, 30, 40, 90]}
    assert _at(areas, 0) == [10.0, 20.0, 30.0, 40.0, 0.0]
    assert _at(areas, 5) == [10.0, 20.0, 30.0, 40.0, 0.0]
    assert _at(areas, 9) == [10.0, 20.0, 30.0, 40.0, 0.0]
    assert _at(areas, 10) == [50.0, 60.0, 30.0, 40.0, 90.0]


def test_area_corrections_are_steps_with_angles_too():
    areas = {0: [10, 20, 30, 40, 0], 10: [50, 60, 30, 40, 90]}
    out = _at(areas, 5, angles=(4,))
    assert out == [10.0, 20.0, 30.0, 40.0, 0.0]


def test_area_corrections_after_last_key_hold_last_value():
    areas = {0: [10, 20, 30, 40, 0], 10: [50, 60, 30, 40, 90]}
    assert _at(areas, 500) == [50.0, 60.0, 30.0, 40.0, 90.0]


def test_area_corrections_from_json_str_frames():
    areas = {"0": [1, 2, 3, 4, 0], "6": [5, 6, 7, 8, 45]}
    assert _at(areas, 3) == [1.0, 2.0, 3.0, 4.0, 0.0]
    assert _at(areas, 6) == [5.0, 6.0, 7.0, 8.0, 45.0]
    assert all(type(x) is float for x in _at(areas, 3))


def test_area_corrections_before_first_key_default():
    areas = {10: [1, 2, 3, 4, 0]}
    assert _at(areas, 0, default=[9, 9, 9, 9, 0]) == [9, 9, 9, 9, 0]
    assert _at(areas, 0) == [1.0, 2.0, 3.0, 4.0, 0.0]


# ---------- settings that change over a video (engine/render.py settings_at, P1c) ----------


def _scene(tracks: dict[Any, Any] | None):
    from engine.common import Settings
    from engine.render import Scene

    return Scene(s=Settings(blur=0.3, feather=0.15), edits=None if tracks is None else {"keys": tracks})


def test_settings_at_keys_blur_and_feather_only():
    from engine.render import settings_at

    plain = _scene(None)
    assert settings_at(plain, 5) is plain.s  # no keys: the panel's settings, unchanged
    sc = _scene({"blur": {10: {"v": 0.2, "ease": "linear"}, "20": 0.6}, "score": {0: 0.9}})
    assert settings_at(sc, 5).blur == 0.3  # before the first key: the panel's value
    assert abs(settings_at(sc, 15).blur - 0.4) < EPS and settings_at(sc, 30).blur == 0.6
    assert settings_at(sc, 15).score == sc.s.score  # only "how strong / how soft" can be keyed, never where
    assert settings_at(sc, None) is sc.s  # a photo (no frame): never keyed
    assert sc.s.blur == 0.3  # the scene's own settings are never changed


def test_a_keyed_blur_draws_exactly_like_that_blur_set_by_hand():
    import numpy as np

    from engine.common import Settings
    from engine.redaction import Cover
    from engine.render import Scene, render

    rng = np.random.default_rng(7)
    frame = rng.integers(0, 255, (120, 160, 3), dtype=np.uint8)
    covers = [Cover(40, 30, 60, 60, 0.0, 0.0, True, ("area", 1), "oval", 0.0, None)]
    keyed = _scene({"blur": {0: {"v": 0.2, "ease": "linear"}, 10: 0.6}})
    keyed.s.hardened = False
    for index, blur in ((0, 0.2), (5, 0.4), (10, 0.6)):
        by_hand = Scene(s=Settings(blur=blur, feather=0.15, hardened=False))
        a = render(frame, keyed, index, covers=covers).picture
        b = render(frame, by_hand, index, covers=covers).picture
        assert np.array_equal(a, b), index


def test_projects_keep_keyed_settings_and_old_ones_still_open():
    from engine import project

    tracks = {"blur": {12: {"v": 0.5, "ease": "ease_in_out"}, 40: 0.2}}
    model = project.make({"kind": "videos"}, {}, {"keys": copy.deepcopy(tracks)}, None)
    assert model["schema"] == project.SCHEMA >= 4  # (keys came with schema 4)
    back = project.unpack(project.migrate(_json(model)))["choices"]["keys"]["blur"]
    assert K.normalized(back) == K.normalized(tracks["blur"])  # frames come back as str: the same track
    old = {"schema": 3, "source": {"kind": "videos"}, "edit": {"s": {}, "choices": {}}}
    assert project.migrate(old)["schema"] == project.SCHEMA  # (an older project is brought up to date)


def _json(m):
    import json

    return json.loads(json.dumps(m))
