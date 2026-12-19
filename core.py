"""The RedactStudio engine (no interface). The code lives in the engine package, one module per job:

    common     paths, settings, file types, FFmpeg          names      saved file names
    redaction  hiding faces (blur, pixelate, solid)          detection  finding faces in photos
    photo_io   reading / saving photos (sRGB, no metadata)   metadata   hidden data: find, remove, check, inspect
    tracking   following faces through videos                video_io   writing videos (and their sound)
    export     saving photos, videos and folders             leak       is a face still visible in a saved file?

This file only re-exports all of it, so `import core` works as before (tests, the app). Setting a value
here (core.HARDEN_RNG = ..., core.soft_oval = ...) also sets it in the module that uses it.
"""

import sys
import types

import cv2  # noqa: F401  (kept: core.cv2 / core.np were reachable before)
import numpy as np  # noqa: F401

from engine import (
    areas,
    common,
    detection,
    export,
    identity,
    leak,
    metadata,
    names,
    photo_io,
    redaction,
    tracking,
    video_io,
)
from engine.areas import covers as area_covers  # noqa: F401
from engine.common import (  # noqa: F401
    APP_DIR,
    FOREVER,
    FROZEN,
    IMAGE_EXTENSIONS,
    MODEL,
    OPAQUE_STYLES,
    RESOURCE_DIR,
    SOLID_COLOR,
    START_MIN_SCORE,
    STYLES,
    VIDEO_EXTENSIONS,
    PathLike,
    Settings,
    find_ffmpeg,
    imread,
    imwrite,
    os_path,
)
from engine.detection import (  # noqa: F401
    detect_faces,
    faces_to_blur,
    iou,
    make_detector,
)
from engine.export import (  # noqa: F401
    process_image,
    run_batch,
)
from engine.identity import group_peaks  # noqa: F401
from engine.leak import (  # noqa: F401
    LEAK_SCALES,
    LEAK_SCORE,
    LEAK_SIDE,
    LEAK_WARN,
    _find_for_leaks,
    _inside_cover,
    _sort_faces,
    describe_leaks,
    leak_check,
    leak_moments,
    serious_leaks,
)
from engine.metadata import (  # noqa: F401
    EXIF_TAG_LABELS,
    IPTC_NAMES,
    MP4_CONTAINERS,
    MP4_EPOCH,
    MP4_NAMES,
    PNG_KEEP,
    VIDEO_TAG_IGNORE,
    VIDEO_TAG_LABELS,
    _clean_jpeg,
    _clean_png,
    _clean_webp,
    _exif_items,
    _exif_labels,
    _icc_items,
    _iptc_items,
    _item,
    _jpeg_items,
    _mp4_items,
    _png_items,
    _short,
    _video_tag_items,
    _webp_items,
    _xmp_items,
    check_saved,
    clean_photo,
    clean_video,
    describe_removed,
    inspect_metadata,
    is_sideways,
    metadata_diff,
    metadata_found,
    video_metadata_found,
)
from engine.names import (  # noqa: F401
    _LETTERS,
    CUSTOM_START_MAX,
    NAME_STYLES,
    NAME_TRIES,
    TEMP_PREFIX,
    clean_custom_start,
    delete_leftovers,
    example_file_name,
    new_file_name,
    path_key,
    saved_path,
)
from engine.photo_io import (  # noqa: F401
    _SRGB,
    BytesIO,
    Image,
    ImageCms,
    _transforms,
    color_profile,
    is_srgb,
    load_photo,
    save_photo,
    to_srgb,
)
from engine.redaction import (  # noqa: F401
    BLOCK_MIN,
    BLUR_MIN,
    FAST_BLUR_SIGMA,
    HARDEN_BLOCK_NOISE,
    HARDEN_NOISE,
    HARDEN_RNG,
    HARDEN_SHRINK,
    SOLID_EDGE,
    STRENGTH_MAX,
    Cover,
    _harden_rng,
    as_cover,
    blur_faces,
    draw_oval,
    harden,
    harden_blocks,
    hide_one,
    hide_sizes,
    oval_reach,
    pixel_blocks,
    pixelate,
    soft_oval,
    strength_range,
    strong_blur,
)
from engine.tracking import (  # noqa: F401
    _CIRCLE,
    _COS16,
    _SIN16,
    AREAS,
    BACK_SECONDS,
    BETWEEN,
    BRIDGE_MAX_SECONDS,
    BRIDGED,
    CHECK_GUESS_SECONDS,
    CHECK_NEAR,
    COVER_MAX,
    CUT_DIFFERENCE,
    CUT_SHIFT,
    DETECT_SIDE,
    EDGE_MARGIN,
    ENVELOPE_FRAMES,
    ESTIMATE_MARGIN,
    ESTIMATE_SIZE_WEIGHT,
    ESTIMATE_WEIGHT,
    FAST_SEARCH,
    FOLLOW_KEEP_SECONDS,
    FOLLOW_MAX_ERROR,
    FOLLOW_MIN_POINTS,
    FOLLOW_WINDOW,
    FOLLOWED,
    GROW_FRAMES,
    GROW_MAX,
    HANDOVER_FRAMES,
    HANDOVER_OVERLAP,
    KEEP_DETAIL,
    MAX_JUMP,
    MAX_JUMP_NEW,
    MIN_SIZE_RATIO,
    MOTION_LEARN,
    OUTLIER_MOVE,
    OUTLIER_SIZE,
    OUTLIER_TILT,
    PAD_FRAMES,
    PADDED,
    PIPELINE_FRAMES,
    PLAIN_DETAIL,
    POSITION_SIGMA,
    RESCORE_AREA,
    RESCORE_BELOW,
    RESCORE_FROM,
    RESCORE_SCALES,
    RESCORE_TRIES,
    SCORE_FLOOR,
    SCRUB_MAX,
    SCRUB_PER_SECOND,
    SCRUB_SIDE,
    SEARCH_WORKERS,
    SEEN,
    SHRINK_SECONDS,
    SIZE_SIGMA,
    SMALL_EVERY,
    SMALL_EVERY_BEST,
    SMALL_FACE_MAX,
    STRETCH_FADE,
    STRETCH_FROM,
    STRETCH_MAX,
    Analysis,
    Detectors,
    Face,
    Placed,
    Sighting,
    Track,
    Tracker,
    _box_overlap,
    _crop_detectors,
    _drop_outliers,
    _face_overlap,
    _follow_back,
    _frame_search,
    _gaussian,
    _hold_scale_at,
    _hold_size,
    _iou_xywh,
    _measure,
    _resize_to,
    _steady_run,
    analysis_signature,
    analyze_video,
    boxes_for_frame,
    check_moments,
    clamp_rect,
    cover_box,
    cover_faces,
    detail_in,
    find_in,
    follow_boxes,
    hidden_boxes,
    is_plain,
    is_scene_cut,
    link_handovers,
    merge_faces,
    place_faces,
    rescore_face,
    steady_boxes,
    still_like_face,
    tiny_copy,
    track_blurred,
)
from engine.video_io import (  # noqa: F401
    ExportExtras,
    add_audio,
    process_video,
    render_video,
)

_MODULES = (common, names, redaction, detection, photo_io, metadata, tracking, video_io, export, leak, areas, identity)


class _Core(types.ModuleType):
    """Setting a name on core sets it in the engine module that defines it too (tests set HARDEN_RNG this way)."""

    def __setattr__(self, name, value):
        for module in _MODULES:
            if name in vars(module):
                setattr(module, name, value)
        super().__setattr__(name, value)


sys.modules[__name__].__class__ = _Core
