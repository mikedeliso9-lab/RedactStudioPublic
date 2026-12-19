"""Software bill of materials (CycloneDX 1.6 JSON) for what RedactStudio ships: the Python packages pinned in
requirements.txt, requirements-captions.txt and requirements-gpu.txt (made by cyclonedx-py), plus what they pull in at
run time (shiboken6) and the parts that are not Python packages (the Python runtime, FFmpeg, the face model, the
spaCy English model, the Whisper speech model, the font, the Microsoft VC++ runtime). The package index is asked for
each package's licence details (cyclonedx-py's requirements mode works that way: a developer tool, like pip-audit).
The app itself never does.

Run:  .venv\\Scripts\\python tools\\sbom.py <out.json>        (build\\release.py runs it)
"""

import importlib
import importlib.metadata as md
import json
import platform
import re
import ssl
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import fetch_models  # noqa: E402

import version  # noqa: E402

REQ_FILES = ("requirements.txt", "requirements-captions.txt", "requirements-gpu.txt")
SPACY_MODEL = re.compile(r"^en_core_web_sm @ (?P<url>\S+?)#sha256=(?P<sha>[0-9a-f]{64})\s*$", re.MULTILINE)


def openssl_version() -> str:
    """The OpenSSL that cryptography (AES-256-GCM for projects and recovery files) is built with. Python's own ssl
    module can be another OpenSSL (this Python's ssl reports 3.x while cryptography ships 4.x), so ssl is only the
    fallback."""
    try:
        binding = importlib.import_module("cryptography.hazmat.bindings.openssl.binding")
        found = binding.Binding()
        text = found.ffi.string(found.lib.OpenSSL_version(0)).decode("ascii", "replace")
    except Exception:  # cryptography missing or its binding changed: fall back to the ssl module
        text = ssl.OPENSSL_VERSION
    match = re.search(r"OpenSSL (\d+\.\d+\.\d+[a-z]?)", text)
    return match.group(1) if match else "unknown"


def spacy_model() -> dict[str, Any]:
    """The spaCy English model (a web address in requirements-captions.txt, pinned by its SHA-256)."""
    text = (ROOT / "requirements-captions.txt").read_text(encoding="utf-8")
    match = SPACY_MODEL.search(text)
    if match is None:
        raise SystemExit("requirements-captions.txt: the en_core_web_sm line with its #sha256= is missing")
    found = re.search(r"en_core_web_sm-(\d+\.\d+\.\d+)-", match["url"])
    ver = found.group(1) if found else "unknown"
    return {
        "type": "library",
        "name": "en_core_web_sm",
        "version": ver,
        "purl": f"pkg:pypi/en-core-web-sm@{ver}",
        "hashes": [{"alg": "SHA-256", "content": match["sha"]}],
        "licenses": [{"license": {"id": "MIT"}}],
        "description": "The spaCy English model: names and places in captions (engine/sensitive.py)",
    }


def requirements_text() -> str:
    """requirements.txt, the captions pack and the GPU pack as one requirements file for cyclonedx-py (the spaCy model
    line is left out: it is a web address, and spacy_model() lists it), plus PyInstaller from requirements-build.txt
    (its start-up code is inside RedactStudio.exe; the other build tools ship nothing)."""
    lines: list[str] = []
    for name in REQ_FILES:
        for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
            if not line.startswith("en_core_web_sm @"):
                lines.append(line)
    for line in (ROOT / "requirements-build.txt").read_text(encoding="utf-8").splitlines():
        if line.lower().startswith("pyinstaller=="):
            lines.append(line)
    return "\n".join(lines) + "\n"


def extra_components() -> list[dict[str, Any]]:
    py = platform.python_version()
    ssl_ver = openssl_version()
    return [
        {
            "type": "library",
            "name": "shiboken6",
            "version": md.version("shiboken6"),
            "purl": f"pkg:pypi/shiboken6@{md.version('shiboken6')}",
            "licenses": [{"license": {"name": "LGPL-3.0-only"}}],
            "description": "Needed by PySide6 at run time",
        },
        {
            "type": "platform",
            "name": "CPython",
            "version": py,
            "purl": f"pkg:generic/python@{py}",
            "licenses": [{"license": {"id": "PSF-2.0"}}],
            "description": "The Python runtime bundled by PyInstaller",
        },
        {
            "type": "application",
            "name": "FFmpeg",
            "version": version.FFMPEG_VERSION,
            "purl": f"pkg:generic/ffmpeg@{version.FFMPEG_VERSION}",
            "licenses": [{"license": {"id": "GPL-3.0-or-later"}}],
            "description": "ffmpeg.exe, the gyan.dev essentials build; a separate program; its source ships with the release",
        },
        {
            "type": "library",
            "name": "OpenSSL",
            "version": ssl_ver,
            "purl": f"pkg:generic/openssl@{ssl_ver}",
            "licenses": [{"license": {"id": "Apache-2.0"}}],
            "description": "Built into cryptography (AES-256-GCM for projects and recovery files)",
        },
        {
            "type": "machine-learning-model",
            "name": "YuNet face detector",
            "version": "2023mar",
            "purl": "pkg:generic/opencv-zoo/face_detection_yunet@2023mar",
            "licenses": [{"license": {"id": "MIT"}}],
            "description": "face_detection_yunet_2023mar.onnx",
        },
        {
            "type": "machine-learning-model",
            "name": "SFace face recognition model",
            "version": "2021dec",
            "purl": "pkg:generic/opencv-zoo/face_recognition_sface@2021dec",
            "licenses": [{"license": {"id": "Apache-2.0"}}],
            "description": "face_recognition_sface_2021dec.onnx (Same person? suggestions, on this computer only)",
        },
        {
            "type": "data",
            "name": "Nunito",
            "version": "3.x",
            "purl": "pkg:generic/nunito-font",
            "licenses": [{"license": {"id": "OFL-1.1"}}],
            "description": "The typeface (fonts/nunito)",
        },
        {
            "type": "data",
            "name": "Noto Emoji",
            "version": "3f09871afd5de7289104b2feb6192f5c196af32a",
            "purl": "pkg:github/googlefonts/noto-emoji@3f09871afd5de7289104b2feb6192f5c196af32a",
            "licenses": [{"license": {"id": "Apache-2.0"}}],
            "description": "The sticker covers (assets/stickers)",
        },
        {
            "type": "library",
            "name": "Microsoft Visual C++ runtime",
            "purl": "pkg:generic/microsoft/vcruntime",
            "licenses": [{"license": {"name": "Microsoft Visual C++ Redistributable licence"}}],
            "description": "vcruntime140*.dll, bundled by Python / PyInstaller",
        },
        spacy_model(),
        {
            "type": "machine-learning-model",
            "name": "Whisper medium (CTranslate2 format)",
            "version": fetch_models.WHISPER_REVISION[:12],
            "purl": f"pkg:generic/systran-faster-whisper-medium@{fetch_models.WHISPER_REVISION}",
            "licenses": [{"license": {"id": "MIT"}}],
            "description": "Speech recognition for captions (models/whisper-medium, fetched by tools/fetch_models.py)",
        },
    ]


def main(out: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        req = Path(tmp) / "requirements.txt"
        req.write_text(requirements_text(), encoding="utf-8")
        raw = Path(tmp) / "python.json"
        # the cyclonedx-py of this Python (python -m), so it is found on Windows and macOS alike
        subprocess.run(
            [sys.executable, "-m", "cyclonedx_py", "requirements", str(req), "--of", "JSON", "-o", str(raw)],
            check=True,
        )
        bom = json.loads(raw.read_text(encoding="utf-8"))
    bom.setdefault("components", []).extend(extra_components())
    meta = bom.setdefault("metadata", {})
    meta["component"] = {
        "type": "application",
        "name": version.APP_NAME,
        "version": version.VERSION,
        "supplier": {"name": version.COMPANY},
        "copyright": version.COPYRIGHT,
    }
    Path(out).write_text(json.dumps(bom, indent=2), encoding="utf-8")
    names = [f"{c['name']} {c.get('version', '')}".strip() for c in bom["components"]]
    print(f"wrote {Path(out).name}: {len(names)} components: {', '.join(names)}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "sbom.cdx.json")
