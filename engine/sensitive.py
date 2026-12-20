"""Sensitive words in a transcript, found on this computer: names, places, organisations, dates and times (spaCy,
English only, when its model is installed), and patterns for every language: phone numbers, e-mail addresses, street
addresses, number plates, ID-like numbers, web addresses and social media handles.

A finding is a run of words (first, last: word indexes) with a reason the user can read."""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from typing import Any

from engine.captions import Word

ENTITY_REASONS = {
    "PERSON": "a name",
    "GPE": "a place (city, country)",
    "LOC": "a place",
    "FAC": "a building or street",
    "ORG": "an organisation",
    "DATE": "a date",
    "TIME": "a time",
}
NUMBER_WORDS = r"(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)"
PATTERNS = [
    # (reason, pattern on the transcript text); spoken numbers come as digits from Whisper most of the time
    # the domain may have any number of parts (mail.example.co.uk); the last part is the top-level domain
    (
        "an e-mail address",
        r"[\w.+-]+\s*(?:@|\bat\b)\s*[\w-]+(?:\s*(?:\.|\bdot\b)\s*[\w-]+)*\s*(?:\.|\bdot\b)\s*[a-z]{2,}",
    ),
    ("a web address", r"\b(?:https?://|www\.)\S+|\b[\w-]+\s*(?:\.|\bdot\b)\s*(?:com|org|net|nl|co|uk|de|io)\b"),
    ("a social media handle", r"(?<!\w)@[A-Za-z0-9_]{2,}"),
    ("a phone number", r"(?:\+?\d[\d\s().-]{6,}\d)|(?:\b" + NUMBER_WORDS + r"(?:[\s-]+" + NUMBER_WORDS + r"){6,})"),
    (
        "a street address",
        r"\b\d{1,5}\s+(?:[A-Z][a-z]+\s+){1,3}(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Drive|Dr|Way|Boulevard|Blvd|"
        r"Court|Square|Place|straat|weg|laan|plein)\b",
    ),
    # 2-3 groups of 1-4 capitals/digits, joined by an optional single space or hyphen; _is_plate checks the rest
    ("a number plate", r"\b[A-Z0-9]{1,4}(?:[ -]?[A-Z0-9]{1,4}){1,2}\b"),
    ("an ID-like number", r"\b\d{6,}\b|\b\d{3}[- ]\d{2}[- ]\d{4}\b"),
]


@dataclass
class Finding:
    first: int  # word indexes (inclusive)
    last: int
    reason: str
    text: str


def _spans(words: list[Word]) -> tuple[str, list[tuple[int, int]]]:
    """The transcript as one text, and where each word sits in it (start, end character)."""
    text, spans = "", []
    for w in words:
        t = w.clean
        if text:
            text += " "
        spans.append((len(text), len(text) + len(t)))
        text += t
    return text, spans


def _words_of(spans, a, b):
    inside = [i for i, (s, e) in enumerate(spans) if s < b and e > a]
    return (inside[0], inside[-1]) if inside else None


_NLP: dict[str, Any] = {}
_NLP_LOCK = threading.Lock()


def load_spacy(model_dir: Any = None) -> Any:
    """The English model, loaded once from local files only (None if it is not installed: patterns only then).
    The lock means two threads never load it at once; the result (even None) is kept for every later call."""
    with _NLP_LOCK:
        if "nlp" not in _NLP:
            try:
                from engine.common import no_socket_probe

                no_socket_probe()
                import spacy

                _NLP["nlp"] = spacy.load(str(model_dir) if model_dir else "en_core_web_sm", disable=["lemmatizer"])
            except Exception:
                _NLP["nlp"] = None
        return _NLP["nlp"]


def _is_plate(text: str) -> bool:
    """A number plate has 5 to 9 letters and digits, with at least one of each."""
    core = re.sub(r"[^A-Z0-9]", "", text)
    return 5 <= len(core) <= 9 and any(c.isalpha() for c in core) and any(c.isdigit() for c in core)


def find_sensitive(words: list[Word], language: str = "en", nlp=None) -> list[Finding]:
    """Every sensitive run of words, in order, without overlaps (a longer finding wins)."""
    text, spans = _spans(words)
    found: list[Finding] = []
    if language == "en":
        nlp = nlp if nlp is not None else load_spacy()
        if nlp is not None:
            for ent in nlp(text).ents:
                if ent.label_ in ENTITY_REASONS:
                    hit = _words_of(spans, ent.start_char, ent.end_char)
                    if hit:
                        found.append(Finding(*hit, ENTITY_REASONS[ent.label_], ent.text))
    for reason, pattern in PATTERNS:
        flags = 0 if reason in ("a number plate", "a street address") else re.IGNORECASE
        for m in re.finditer(pattern, text, flags):
            if reason == "a number plate" and not _is_plate(m.group(0)):
                continue
            hit = _words_of(spans, m.start(), m.end())
            if hit:
                found.append(Finding(*hit, reason, m.group(0)))
    # no overlaps: the longest wins, then the first
    found.sort(key=lambda f: (-(f.last - f.first), f.first))
    taken: set[int] = set()
    result = []
    for f in found:
        if not taken & set(range(f.first, f.last + 1)):
            result.append(f)
            taken |= set(range(f.first, f.last + 1))
    return sorted(result, key=lambda f: f.first)


def same_name_everywhere(words: list[Word], finding: Finding) -> list[tuple[int, int]]:
    """ "Redact all of this name": every other place the same words are said (case and punctuation ignored)."""

    def norm(i):
        return re.sub(r"[^\w]", "", words[i].clean.lower())

    target = [norm(i) for i in range(finding.first, finding.last + 1)]
    n = len(target)
    hits = []
    for i in range(len(words) - n + 1):
        if [norm(i + k) for k in range(n)] == target:
            hits.append((i, i + n - 1))
    return hits
