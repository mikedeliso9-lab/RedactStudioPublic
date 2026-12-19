"""The Guide (Help > Guide) is written in ASD-STE100 Simplified Technical English. This checks the basic rules:
sentence length (instructions <= 20 words, descriptions <= 25), no contractions, no -ing words (except approved
nouns such as "warning"), and that the interface names it quotes exist in the app. Only the words the user sees are
checked: the one plain string in each qsTr("...") call of Guide.qml. Comments and code are never read as text, and
a string outside qsTr() is a problem. Exits 1 on any problem (check.py runs it).

Run:  .venv\\Scripts\\python tools\\ste_check.py
"""

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "studio/qml/screens/Guide.qml"
QUOTES = "\"'`"
IMPERATIVE = re.compile(
    r"^(Click|Press|Select|Drag|Drop|Open|Use|Hold|Go|Put|Set|Examine|Right-click|To |If |Under |In |When |While )"
)
CONTRACTION = re.compile(r"\b\w+['’](t|s|re|ll|ve|d)\b")  # straight and curly apostrophes
ALLOWED_ING = {"something", "nothing", "thing", "string", "settings", "ring", "during", "warning"}
# String literals in the Guide that are not text the user reads: the platform test, a punctuation mark after a step
# number, and keys (an icon name, a screen name). Everything else must be inside qsTr().
NOT_TEXT = {
    "mac": 'the platform test (studio.system() === "mac")',
    ".": "the full stop after a step number",
    "info": "an icon name",
    "about": "a screen name (studio.go)",
}


def skip_string(src: str, i: int) -> int:
    """The index just after the string literal that starts at src[i] (the end of the text if it is never closed)."""
    quote = src[i]
    j = i + 1
    while j < len(src) and src[j] != quote:
        j += 2 if src[j] == "\\" else 1
    return min(j + 1, len(src))


def blank_comments(src: str) -> str:
    """The source with every // and /* */ comment turned into spaces (line breaks kept, so positions do not move).
    A "//" or "/*" inside a string literal is text, not a comment."""
    out = list(src)
    i, n = 0, len(src)
    while i < n:
        if src[i] in QUOTES:
            i = skip_string(src, i)
        elif src.startswith("//", i):
            end = src.find("\n", i)
            end = n if end < 0 else end
            out[i:end] = " " * (end - i)
            i = end
        elif src.startswith("/*", i):
            end = src.find("*/", i + 2)
            end = n if end < 0 else end + 2
            out[i:end] = [ch if ch == "\n" else " " for ch in src[i:end]]
            i = end
        else:
            i += 1
    return "".join(out)


def literals(code: str) -> dict[int, int]:
    """Start -> end (just after the closing quote) of every string literal in code (comments already blanked)."""
    found: dict[int, int] = {}
    i = 0
    while i < len(code):
        if code[i] in QUOTES:
            found[i] = skip_string(code, i)
            i = found[i]
        else:
            i += 1
    return found


def unescape(raw: str) -> str:
    """The text a QML string shows: a backslash gives the character after it (\\ and \" are the usual cases)."""
    return re.sub(r"\\(.)", r"\1", raw)


def qml_texts(src: str) -> tuple[list[str], list[str]]:
    """The user-visible texts of one QML file: the one plain string in each qsTr("...") call. Returns (texts,
    problems). Comments are not read. A string literal outside qsTr() is a problem too (it would show untranslated),
    except "mac", the platform test in the Guide."""
    code = blank_comments(src)
    lits = literals(code)
    texts: list[str] = []
    problems: list[str] = []
    used: set[int] = set()
    for m in re.finditer(r"\bqsTr\b", code):
        opening = re.match(r"\s*\(\s*", code[m.end() :])
        snippet = " ".join(code[m.start() : m.start() + 60].split())
        arg = m.end() + opening.end() if opening else -1
        if arg not in lits:
            problems.append(f"qsTr() must hold one plain string: {snippet}")
            continue
        used.add(arg)
        end = lits[arg]
        if end - arg < 2 or code[end - 1] != code[arg]:
            problems.append(f"string not closed: {snippet}")
            continue
        if not re.match(r"\s*\)", code[end:]):
            problems.append(f"qsTr() must hold one plain string (no + or ,): {snippet}")
            continue
        texts.append(unescape(code[arg + 1 : end - 1]))
    for start, end in lits.items():
        line_start = code.rfind("\n", 0, start) + 1
        if start in used or code[line_start:start].lstrip().startswith("import "):
            continue
        if code[start + 1 : end - 1] not in NOT_TEXT:
            problems.append(f"text outside qsTr(): {code[start:end]}")
    return texts, problems


def sentence_problems(item: str) -> list[str]:
    """The STE checks on one user-visible text: length, contractions, -ing words."""
    problems: list[str] = []
    for s in re.split(r"(?<=[.?!])\s+", item.strip()):
        if not s:
            continue
        words = re.findall(r"[A-Za-z][A-Za-z'’\-]*", s)
        limit = 20 if IMPERATIVE.match(s) else 25
        if len(words) > limit:
            problems.append(f"{len(words)} words (max {limit}): {s}")
        if CONTRACTION.search(s):
            problems.append(f"contraction: {s}")
        for w in words:
            if w.lower().endswith("ing") and w.lower() not in ALLOWED_ING:
                problems.append(f"-ing word '{w}': {s}")
    return problems


items, problems = qml_texts(GUIDE.read_text(encoding="utf-8"))
for item in items:
    problems += sentence_problems(item)


def app_corpus() -> str:
    """Every string the app shows, from its source: the QML screens and components (comments not read; the Guide is
    left out, because the Guide must quote names that the app has), the Python sources of the app (studio/*.py, the
    menu commands among them: their string constants), and the installer's wizard lines (comment lines left out)."""
    parts: list[str] = []
    for f in sorted((ROOT / "studio").rglob("*.qml")):
        if f == GUIDE:
            continue
        src = blank_comments(f.read_text(encoding="utf-8"))
        parts += [unescape(src[s + 1 : e - 1]) for s, e in literals(src).items()]
    for f in sorted((ROOT / "studio").rglob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        parts += [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    iss = (ROOT / "build/installer/RedactStudio.iss").read_text(encoding="utf-8")
    parts += [line for line in iss.splitlines() if not line.lstrip().startswith(";")]
    return "\n".join(parts)


# Interface names the Guide quotes (caps words and Settings items). Each must be on screen in the app: a whole-word
# match in app_corpus(), so the Guide cannot pass by quoting a name that only the Guide has.
NAMES = [
    "Sample photo",
    "Sample video",
    "Add area",
    "Analyze video",
    "A click on a face changes",
    "From here",
    "Remove hidden data only",
    "Add files",
    "Add folder",
    "Start queue",
    "Pause queue",
    "Resume queue",
    "Preview",
    "Fit",
    "Navigation",
    "Playback quality",
    "Preview: half quality",
    "Loop this caption",
    "Zoom and move the picture",
    "Notifications",
    "Saved file names",
    "Show saved files in folder",
    "How sure",
    "Find more faces",
    "Save project",
    "Open project",
    "Save project as",
    "Find the file",
    "Restore",
    "Discard",
    "Autosave and recovery",
    "Keep a copy of my work",
    "Analysis speed",
    "Tutorial",
    "Hardened",
    "Also delete my saved photos",
    "Transcript",
    "Make captions",
    "Find automatically",
    "Export captions as",
    "Redact everywhere",
    "OK to keep",
    "Replace the voice with silence",
    "Text style",
    "Pick from the video",
    "Save as my style",
    "Show safe areas",
    "Position & size",
    "Apply to this caption only",
    "Covers a redaction",
]
# The Guide's own section titles count too: a cross-reference ("see Zoom and move the picture") names a title that the
# Guide shows as a heading (the first qsTr of each section).
headings = re.findall(r"qsTr\(\"([^\"]*)\"\)\s*,\s*\[", blank_comments(GUIDE.read_text(encoding="utf-8")))
corpus = app_corpus() + "\n" + "\n".join(headings)
for name in NAMES:
    if not re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", corpus, re.IGNORECASE):
        problems.append(f"not in the app: {name}")


def show(line: str) -> None:
    """Prints a line. A console that cannot show a character gets a backslash escape instead of a crash."""
    enc = sys.stdout.encoding or "utf-8"
    print(line.encode(enc, "backslashreplace").decode(enc))


show(f"{len(items)} Guide items checked, {len(NAMES)} names checked, {len(problems)} problems")
for p in problems:
    show(f"  {p}")
sys.exit(1 if problems else 0)
