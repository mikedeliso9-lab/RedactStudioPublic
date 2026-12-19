"""Trim and split (1.3 Part B, item 4): which parts of a video are kept, as a list of SEGMENTS of source frames.

    trim = None                      the whole video (nothing cut)
    trim = {"keep": [[a, b], ...]}   frames a..b-1 of the original, in order; segments may touch (a split)

It is part of the project model (Doc.trim, engine/project.py "edit"), so History, projects and recovery keep it.
Nothing is ever redrawn for a cut: every frame that is kept is redacted EXACTLY as that frame of the original (its own
analysis, areas and captions), so a cut can never show a face that was hidden (tests/test_trim.py runs the leak check
over every exported frame). The timeline shows the EDITED video (removed parts closed up); edit_of / source_of map
between the two, and the export writes only the kept frames, with the sound and the captions cut the same way."""

from __future__ import annotations

from bisect import bisect_right

from engine.common import SOUND_ON_PICTURE_CLOCK


def segments(trim: dict | None, total: int) -> list[list[int]]:
    """The kept segments (source frames, half-open), in order and never overlapping (a damaged or hand-edited project
    could hold either: an overlap would show and export frames twice); never empty for a video with frames."""
    keep = (trim or {}).get("keep") if isinstance(trim, dict) else None
    out = []
    for a, b in sorted((int(a), int(b)) for a, b in keep or [[0, total]]):
        a, b = max(0, a, out[-1][1] if out else 0), min(int(total), b)
        if b > a:
            out.append([a, b])
    return out or [[0, max(0, int(total))]]


def is_cut(trim: dict | None, total: int) -> bool:
    """True if anything was removed or split (the export has to follow the segments)."""
    segs = segments(trim, total)
    return not (len(segs) == 1 and segs[0] == [0, total])


def length(segs: list[list[int]]) -> int:
    """Frames in the edited video."""
    return sum(b - a for a, b in segs)


def edit_of(frame: float, segs: list[list[int]]) -> float:
    """Where a source frame is in the edited video. A removed frame maps to the joint where its part was."""
    acc = 0.0
    for a, b in segs:
        if frame < a:
            return acc
        if frame < b:
            return acc + (frame - a)
        acc += b - a
    return acc


def source_of(edit: float, segs: list[list[int]]) -> float:
    """The source frame at a place in the edited video (the end clamps to the last kept frame)."""
    acc = 0.0
    for a, b in segs:
        if edit < acc + (b - a):
            return a + max(0.0, edit - acc)
        acc += b - a
    return float(segs[-1][1] - 1) if segs else 0.0


def kept(frame: int, segs: list[list[int]]) -> bool:
    return any(a <= frame < b for a, b in segs)


def snap(frame: int, segs: list[list[int]], direction: int = 1) -> int:
    """The nearest kept frame (forward by default; backward with direction -1)."""
    if kept(frame, segs) or not segs:  # (no segments at all: nothing to move to, the frame stays)
        return frame
    starts = [a for a, _ in segs]
    i = bisect_right(starts, frame)
    if direction >= 0 and i < len(segs):
        return segs[i][0]
    if i > 0:
        return segs[i - 1][1] - 1
    return segs[0][0]


def segment_at(frame: int, segs: list[list[int]]) -> int:
    """The index of the segment holding this frame, or -1."""
    for i, (a, b) in enumerate(segs):
        if a <= frame < b:
            return i
    return -1


def split(segs: list[list[int]], frame: int) -> list[list[int]]:
    """Split the segment holding `frame` there (frame starts the second part). No change at a segment's edge."""
    out = []
    for a, b in segs:
        if a < frame < b:
            out += [[a, frame], [frame, b]]
        else:
            out.append([a, b])
    return out


def remove(segs: list[list[int]], start: int, end: int) -> list[list[int]]:
    """Remove source frames start..end-1 (ripple: the rest closes up). Never removes everything."""
    out = []
    for a, b in segs:
        if b <= start or a >= end:
            out.append([a, b])
            continue
        if a < start:
            out.append([a, start])
        if end < b:
            out.append([end, b])
    return out or segs


def keep_only(segs: list[list[int]], start: int, end: int) -> list[list[int]]:
    """Keep only source frames start..end-1 (trim to the in and out points)."""
    out = [[max(a, start), min(b, end)] for a, b in segs if min(b, end) > max(a, start)]
    return out or segs


def as_trim(segs: list[list[int]], total: int) -> dict | None:
    """The model's value: None when nothing is cut or split."""
    if len(segs) == 1 and segs[0] == [0, total]:
        return None
    return {"keep": [[int(a), int(b)] for a, b in segs]}


def keep_words(captions: list, segs: list[list[int]], fps: float, redact_as: str | None = None) -> list:
    """Copies of the captions (same order and number, still on the SOURCE clock) without the words said in a removed
    part: a word is kept if it starts in a kept frame (the speech check also listens for words that only end in one). Lines are broken again where a
    word went; a caption with no word left has no words and no lines (nothing is drawn for it)."""
    import copy

    from engine.captions import REDACT_BAR, refresh_lines

    out = []
    for c in captions:
        c2 = copy.deepcopy(c)
        kept = [w for w in c2.words if any(a <= w.start * fps < b for a, b in segs)]
        if len(kept) != len(c2.words):
            c2.words = kept
            refresh_lines([c2], redact_as=redact_as or REDACT_BAR)
        out.append(c2)
    return out


def cut_captions(captions: list, segs: list[list[int]], fps: float, redact_as: str | None = None) -> list:
    """Captions on the EDITED video's clock: a caption's kept parts are moved up with the video (its words too); a
    word said in a removed part is left out (keep_words), and so is a caption with nothing left. (Copies: the
    originals are not changed.)"""
    out = []
    for c in keep_words(captions, segs, fps, redact_as):
        if not c.words:
            continue
        lo, hi = c.start * fps, c.end * fps
        parts = [(max(lo, a), min(hi, b)) for a, b in segs if min(hi, b) > max(lo, a)]
        if not parts:
            continue
        s0, s1 = edit_of(parts[0][0], segs), edit_of(parts[-1][1] - 1e-9, segs)
        c.start, c.end = s0 / fps, max(s0 / fps + 0.01, s1 / fps)
        for w in c.words:
            w.start, w.end = edit_of(w.start * fps, segs) / fps, edit_of(w.end * fps, segs) / fps
        out.append(c)
    return out


def audio_filter(segs: list[list[int]], fps: float) -> str:
    """An FFmpeg audio filter that keeps the sound of the kept segments, closed up like the picture. Cut to the
    sample (atrim per part, then concat): never a scrap of a removed part (aselect kept or dropped whole packets)."""
    trims = [f"atrim=start={a / fps:.6f}:end={b / fps:.6f},asetpts=PTS-STARTPTS" for a, b in segs]
    # (first on the picture's clock: the trims are times of the picture)
    if len(trims) == 1:
        return f"{SOUND_ON_PICTURE_CLOCK},{trims[0]}"
    n = len(trims)
    split = f"{SOUND_ON_PICTURE_CLOCK},asplit={n}" + "".join(f"[i{k}]" for k in range(n))
    parts = ";".join(f"[i{k}]{t}[o{k}]" for k, t in enumerate(trims))
    return f"{split};{parts};" + "".join(f"[o{k}]" for k in range(n)) + f"concat=n={n}:v=0:a=1"
