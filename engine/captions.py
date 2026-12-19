"""Captions: the data model (words with times, grouped into caption blocks of at most two lines), automatic line
breaking, and the caption files (SRT, WebVTT). No Qt here; drawing captions is studio/caption_render.py.

Everything here lives in memory. Nothing is written unless the user exports captions."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

REDACT_BAR = "■■■"  # how a redacted word shows in captions (or "[redacted]", the user's choice)
REDACT_WORD = "[redacted]"


@dataclass
class Word:
    """One spoken word: its text (with the spacing / punctuation Whisper gives it), start and end in seconds."""

    text: str
    start: float
    end: float
    probability: float = 1.0
    redacted: bool = False  # muted / bleeped in the audio and hidden in captions
    keep: bool = False  # the user marked a flagged word "OK to keep"

    @property
    def clean(self) -> str:
        return self.text.strip()


@dataclass
class Caption:
    """One caption block: consecutive words shown together, as one or two lines."""

    words: list[Word]
    start: float
    end: float
    style: str = ""  # a style preset id for this block only ("" = the video's style)
    lines: list[str] = field(default_factory=list)  # the text as shown, after line breaking

    def text(self, redact_as: str = REDACT_BAR) -> str:
        """The text as shown, always made from the words (a word redacted since the lines were broken shows as
        redacted: the stored lines only give the line width)."""
        return "\n".join(caption_lines(self, redact_as))


@dataclass
class BreakRules:
    max_chars: int = 42  # characters per line (broadcast standard: 37-42)
    max_lines: int = 2
    min_duration: float = 1.0  # seconds a caption stays at least...
    max_duration: float = 7.0  # ...and at most
    max_gap: float = 1.2  # a pause longer than this starts a new caption


def shown(word: Word, redact_as: str = REDACT_BAR) -> str:
    """The word as captions show it: a redacted word becomes the bar (keeping its punctuation)."""
    if not word.redacted:
        return word.clean
    tail = re.search(r"[.,!?;:]+$", word.clean)
    return redact_as + (tail.group(0) if tail else "")


def words_text(words: list[Word], redact_as: str = REDACT_BAR) -> str:
    return " ".join(shown(w, redact_as) for w in words if w.clean)


def split_lines(words: list[Word], max_chars: int, redact_as: str = REDACT_BAR) -> list[str]:
    """Break the words of one caption into lines of at most max_chars (balanced: two lines of similar length)."""
    texts = [shown(w, redact_as) for w in words if w.clean]
    full = " ".join(texts)
    if len(full) <= max_chars:
        return [full]
    best, best_score = None, None
    for i in range(1, len(texts)):
        a, b = " ".join(texts[:i]), " ".join(texts[i:])
        if len(a) > max_chars or len(b) > max_chars:
            continue
        # balanced lines, and a break after punctuation is better
        score = abs(len(a) - len(b)) - (8 if re.search(r"[,.;:!?]$", texts[i - 1]) else 0)
        if best_score is None or score < best_score:
            best, best_score = [a, b], score
    if best:
        return best
    # too long for two lines: greedy (the caller keeps blocks short enough that this is rare)
    lines, line = [], ""
    for t in texts:
        if line and len(line) + 1 + len(t) > max_chars:
            lines.append(line)
            line = t
        else:
            line = (line + " " + t).strip()
    lines.append(line)
    return lines


def build_captions(
    words: list[Word], rules: BreakRules | None = None, cuts: list[float] | None = None, redact_as: str = REDACT_BAR
) -> list[Caption]:
    """Group words into caption blocks: at most max_lines lines of max_chars, at most max_duration long, a new block
    after a long pause or at a scene cut (a caption never runs across a cut), and at least min_duration on screen
    (stretched into the following silence when there is room, never over the next caption or a cut)."""
    rules = rules or BreakRules()
    cuts = sorted(cuts or [])
    limit = rules.max_chars * rules.max_lines
    blocks: list[list[Word]] = []
    current: list[Word] = []

    def mid(w: Word) -> float:
        return (w.start + w.end) / 2

    def cut_between(a: float, b: float) -> bool:
        return any(a < c <= b for c in cuts)

    for w in words:
        if not w.clean:
            continue
        if current:
            text = words_text(current + [w], redact_as)
            too_long = (
                len(text) > limit or len(split_lines(current + [w], rules.max_chars, redact_as)) > rules.max_lines
            )
            too_slow = w.end - current[0].start > rules.max_duration
            pause = w.start - current[-1].end > rules.max_gap
            sentence_end = re.search(r"[.!?]$", current[-1].clean) and len(words_text(current, redact_as)) > limit // 2
            if too_long or too_slow or pause or cut_between(mid(current[-1]), mid(w)) or sentence_end:
                blocks.append(current)
                current = []
        current.append(w)
    if current:
        blocks.append(current)
    captions = []
    for i, block in enumerate(blocks):
        start, end = block[0].start, block[-1].end
        # A word said across a cut belongs to the side its middle is on; the caption stops (starts) at the cut
        start = max([start] + [c for c in cuts if c <= mid(block[0])])
        end = min([end] + [c for c in cuts if c > mid(block[-1])])
        if end - start < rules.min_duration:
            room = blocks[i + 1][0].start if i + 1 < len(blocks) else end + rules.min_duration
            next_cut = next((c for c in cuts if c > end), None)
            if next_cut is not None:
                room = min(room, next_cut)
            end = max(end, min(start + rules.min_duration, room))
        captions.append(Caption(block, start, end, lines=split_lines(block, rules.max_chars, redact_as)))
    return captions


def refresh_lines(captions: list[Caption], rules: BreakRules | None = None, redact_as: str = REDACT_BAR) -> None:
    """After an edit (a word redacted, text changed): break the lines again, block by block."""
    rules = rules or BreakRules()
    for c in captions:
        c.lines = split_lines(c.words, rules.max_chars, redact_as)


# ---------- editing (the workspace keeps History of these) ----------
def split_caption(captions: list[Caption], index: int, at: float, redact_as: str = REDACT_BAR) -> list[Caption]:
    """Split block `index` at time `at` (between words). Returns the new list (only the two new blocks are made;
    the others are the same objects, never changed: History keeps them)."""
    c = captions[index]
    first = [w for w in c.words if w.end <= at + 1e-6]
    second = [w for w in c.words if w.end > at + 1e-6]
    if not first or not second:
        return captions
    a = replace(c, words=first, end=max(first[-1].end, min(at, second[0].start)), lines=[])
    b = replace(c, words=second, start=max(at, first[-1].end), lines=[])
    refresh_lines([a, b], redact_as=redact_as)
    return captions[:index] + [a, b] + captions[index + 1 :]


def shift(words: list[Word], captions: list[Caption], seconds: float) -> None:
    """Move every word and caption by `seconds` (in place). Caption words that are the transcript's own words move
    once, with the transcript."""
    if not seconds:
        return
    moved = set()
    for w in words:
        w.start, w.end = w.start + seconds, w.end + seconds
        moved.add(id(w))
    for c in captions:
        c.start, c.end = c.start + seconds, c.end + seconds
        for w in c.words:
            if id(w) not in moved:
                w.start, w.end = w.start + seconds, w.end + seconds
                moved.add(id(w))


def merge_captions(captions: list[Caption], index: int, redact_as: str = REDACT_BAR) -> list[Caption]:
    """Merge block `index` with the next one (only the new block is made; the others are not changed)."""
    if index + 1 >= len(captions):
        return captions
    a, b = captions[index], captions[index + 1]
    merged = replace(a, words=a.words + b.words, end=b.end, lines=[])
    refresh_lines([merged], redact_as=redact_as)
    return captions[:index] + [merged] + captions[index + 2 :]


def retime(captions: list[Caption], index: int, start: float, end: float) -> list[Caption]:
    """Move / trim block `index` (drag on the captions lane). Kept between its neighbours, at least 0.2 s long."""
    lo = captions[index - 1].end if index > 0 else 0.0
    hi = captions[index + 1].start if index + 1 < len(captions) else float("inf")
    start = max(lo, start)
    start = min(start, max(lo, hi - 0.2))  # room for 0.2 s before the next block, when the gap allows it
    end = min(hi, max(end, start + 0.2))
    end = max(start, end)  # never end before it starts
    out = list(captions)
    out[index] = replace(captions[index], start=start, end=end)
    return out


def caption_at(captions: list[Caption], t: float) -> Caption | None:
    for c in captions:
        if c.start <= t < c.end:
            return c
    return None


# ---------- caption files ----------
def _stamp(t: float, sep: str) -> str:
    ms = max(0, int(round(t * 1000)))
    h, ms = divmod(ms, 3600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def to_srt(captions: list[Caption], redact_as: str = REDACT_BAR) -> str:
    """SubRip text. Styling can't be kept in SRT (plain text and times only); redacted words show as the bar."""
    out = []
    for n, c in enumerate(captions, 1):
        out += [str(n), f"{_stamp(c.start, ',')} --> {_stamp(c.end, ',')}", _plain(c, redact_as), ""]
    return "\n".join(out)


def to_vtt(captions: list[Caption], redact_as: str = REDACT_BAR) -> str:
    """WebVTT text (plain; no styling, no metadata)."""
    out = ["WEBVTT", ""]
    for c in captions:
        out += [f"{_stamp(c.start, '.')} --> {_stamp(c.end, '.')}", _plain(c, redact_as), ""]
    return "\n".join(out)


def caption_lines(c: Caption, redact_as: str = REDACT_BAR) -> list[str]:
    """A caption's lines from its words NOW (never stale): broken at the stored lines' width, or one line."""
    if c.lines:
        return split_lines(c.words, max(len(x) for x in c.lines), redact_as)
    return [words_text(c.words, redact_as)]


def _plain(c: Caption, redact_as: str) -> str:
    return "\n".join(line.replace("-->", "->") for line in caption_lines(c, redact_as))


def parse_srt(text: str) -> list[tuple[float, float, str]]:
    """(start, end, text) of every block of an SRT file (used by the checks)."""
    blocks = []
    for part in re.split(r"\n\s*\n", text.strip()):
        lines = part.strip().splitlines()
        if len(lines) >= 2 and "-->" in lines[1]:
            a, b = [x.strip() for x in lines[1].split("-->")]
            blocks.append((_parse_stamp(a), _parse_stamp(b), "\n".join(lines[2:])))
    return blocks


def _parse_stamp(s: str) -> float:
    h, m, rest = s.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(rest)
