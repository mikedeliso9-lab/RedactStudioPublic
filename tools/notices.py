"""Write THIRD-PARTY-NOTICES.txt: every component bundled with RedactStudio, its licence, and the full licence texts,
taken from the installed packages (nothing is downloaded). Run again whenever a bundled component changes.

Run:  .venv\\Scripts\\python tools\\notices.py
"""

import importlib.metadata as md
import lzma
import os
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import version  # noqa: E402

SITE = Path(str(md.distribution("numpy").locate_file("")))
PYTHON_LICENSE = next(  # Windows: next to python.exe; macOS (python.org): in lib/python3.x
    (
        p
        for p in (
            Path(sys.base_prefix) / "LICENSE.txt",
            Path(sys.base_prefix) / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "LICENSE.txt",
        )
        if p.exists()
    ),
    Path(sys.base_prefix) / "LICENSE.txt",
)


MAC = sys.platform == "darwin"  # run by build/mac/release_mac.sh on a Mac: the Mac build's own wording


GPL3_HEADER = "Version 3, 29 June 2007"


def ffmpeg_exe() -> Path | None:
    """The ffmpeg that build/release.py bundles, found in the same order: FFMPEG=<path> if set, else the one on the
    PATH. On Windows it must be FFmpeg version.FFMPEG_VERSION (release.py checks the same), so the notices describe
    the program that ships. None when there is no ffmpeg here."""
    exe = os.environ.get("FFMPEG") or shutil.which("ffmpeg")
    if not exe:
        return None
    if not Path(exe).exists():
        sys.exit(f"FFMPEG is set, but there is no file at {exe}. Check the path, then run this again.")
    path = Path(exe).resolve()
    if not MAC:
        try:
            run = subprocess.run(
                [str(path), "-hide_banner", "-version"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except OSError as err:
            sys.exit(f"{path} could not be run ({err}). Use the FFmpeg build that release.py bundles.")
        first = run.stdout.split("\n")[0]
        if not first.startswith(f"ffmpeg version {version.FFMPEG_VERSION}"):
            sys.exit(
                f"{path} is not FFmpeg {version.FFMPEG_VERSION} (it says: {first.strip() or 'nothing'}). Use the build "
                "build/release.py bundles, or update version.FFMPEG_VERSION and the source archive."
            )
    return path


def is_gpl3(body: str) -> bool:
    """True for the GNU GPL version 3 text itself (not the LGPL, which only mentions it)."""
    return body[:200].startswith("GNU GENERAL PUBLIC LICENSE") and GPL3_HEADER in body[:400]


def gpl3_in_archive(path: Path) -> str | None:
    """COPYING.GPLv3 from the FFmpeg source archive (zip, or tar with any compression). Read in memory: nothing is
    unpacked, nothing is run."""
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as zf:
                for name in zf.namelist():
                    if name.split("/")[-1] == "COPYING.GPLv3":
                        body = zf.read(name).decode("utf-8", errors="replace").strip()
                        if is_gpl3(body):
                            return body
            return None
        with tarfile.open(path, "r:*") as tf:
            for member in tf.getmembers():
                if member.isfile() and member.name.split("/")[-1] == "COPYING.GPLv3":
                    handle = tf.extractfile(member)
                    if handle is None:
                        continue
                    body = handle.read().decode("utf-8", errors="replace").strip()
                    if is_gpl3(body):
                        return body
    except (OSError, tarfile.TarError, zipfile.BadZipFile, EOFError, lzma.LZMAError):
        return None
    return None


def gpl3_text(exe: Path | None) -> str:
    """The full text of the GNU GPL version 3 (FFmpeg is GPL v3; the LGPL entry refers to it too). It is taken from a
    copy on this computer, never downloaded: first the FFmpeg source archive (FFMPEG_SOURCE, as build/release.py
    passes it), then a COPYING / LICENSE file next to the ffmpeg in use. Stops when neither has the text."""
    source = os.environ.get("FFMPEG_SOURCE")
    if source and Path(source).is_file():
        found = gpl3_in_archive(Path(source))
        if found:
            return found
    if exe is not None:
        for folder in (exe.parent, exe.parent.parent):
            for name in ("COPYING.GPLv3", "LICENSE", "COPYING"):
                candidate = folder / name
                if candidate.is_file() and is_gpl3(text(candidate)):
                    return text(candidate)
    sys.exit(
        "No copy of the GNU GPL version 3 text was found, and the notices never download it. Set "
        "FFMPEG_SOURCE=<the FFmpeg source archive> (it holds COPYING.GPLv3), or put ffmpeg.exe in a build folder "
        "with its LICENSE file, then run this again."
    )


def text(path):
    return Path(path).read_text(encoding="utf-8", errors="replace").strip()


def ver(name):
    return md.version(name)


MIT = """Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE."""


def components():
    cv2_dir = SITE / "cv2"
    opencv_info = SITE / f"opencv_python-{ver('opencv-python')}.dist-info"
    numpy_info = SITE / f"numpy-{ver('numpy')}.dist-info" / "licenses"
    pillow_info = SITE / f"pillow-{ver('pillow')}.dist-info" / "licenses"
    pyi_info = SITE / f"pyinstaller-{ver('pyinstaller')}.dist-info" / "licenses"
    third = cv2_dir / "LICENSE-3RD-PARTY.txt"
    # The LGPL v3 text (OpenCV ships it); the GPL v3 text (from a copy on this computer: gpl3_text)
    exe = ffmpeg_exe()
    lines = third.read_text(encoding="utf-8", errors="replace").splitlines()
    start = (
        next(n for n, line in enumerate(lines) if "Version 3, 29 June 2007" in line and "LESSER" in lines[n - 1]) - 1
    )
    stop = next(
        (
            n
            for n in range(start + 5, len(lines))
            if lines[n].strip().startswith("------") or "LICENSE" in lines[n] and n > start + 160
        ),
        len(lines),
    )
    lgpl3 = "\n".join(lines[start:stop]).strip()
    gpl3 = gpl3_text(exe)
    return [
        {
            "name": f"Qt {ver('PySide6-Essentials')} (Qt for Python: PySide6 and Shiboken6)",
            "licence": "GNU LGPL version 3 (chosen from LGPL-3.0 / GPL-2.0 / GPL-3.0)",
            "notice": (
                "Copyright (C) The Qt Company Ltd. and other contributors. RedactStudio uses Qt under the LGPL v3. "
                "The Qt libraries are included unchanged as separate files ("
                + (
                    "the Qt frameworks, the plugins and the QML modules inside RedactStudio.app"
                    if MAC
                    else "the Qt6*.dll files, the plugins and the QML modules in the _internal\\PySide6 folder"
                )
                + "), and RedactStudio loads them at run time. You may "
                "replace them with your own build of Qt / PySide6 of the same version (6.11): put your files in "
                "place of these with the same names. Qt's source code: https://download.qt.io/ and "
                "https://code.qt.io/. The full texts of the LGPL v3 and the GPL v3 (which the LGPL builds on) are "
                "below."
            ),
            "texts": [
                ("GNU LESSER GENERAL PUBLIC LICENSE, version 3", lgpl3),
                ("GNU GENERAL PUBLIC LICENSE, version 3", gpl3),
            ],
        },
        {
            "name": f"Python {sys.version.split()[0]} (the runtime inside RedactStudio, with the libraries it ships: "
            "OpenSSL, libffi, expat, bzip2, xz, zlib and others)",
            "licence": "Python Software Foundation License (and the licences of its bundled libraries, below)",
            "notice": "Copyright (c) 2001 Python Software Foundation. All rights reserved.",
            "texts": [("Python licence and bundled libraries", text(PYTHON_LICENSE))],
        },
        {
            "name": f"OpenCV {ver('opencv-python')} (opencv-python)",
            "licence": "Apache License 2.0; its own third-party parts (including the FFmpeg libraries in "
            "opencv_videoio_ffmpeg, LGPL) are listed in its third-party licences, below",
            "notice": "Copyright (C) 2000-2026 OpenCV contributors.",
            "texts": [
                ("OpenCV licence (Apache 2.0)", text(opencv_info / "LICENSE.txt")),
                ("OpenCV third-party licences", text(third)),
            ],
        },
        {
            "name": f"NumPy {ver('numpy')}",
            "licence": "BSD 3-Clause (and 0BSD, MIT, Zlib, CC0 for bundled parts)",
            "notice": "Copyright (c) 2005-2026, NumPy Developers.",
            "texts": [("NumPy licence", text(numpy_info / "LICENSE.txt"))]
            + [(f"NumPy: {p.name}", text(p)) for p in sorted((numpy_info / "numpy").rglob("*")) if p.is_file()],
        },
        {
            "name": f"Pillow {ver('pillow')}",
            "licence": "MIT-CMU (the Python Imaging Library licence)",
            "notice": "Copyright (c) 1997-2011 by Secret Labs AB, (c) 1995-2011 by Fredrik Lundh and contributors, "
            "(c) 2010 by Jeffrey A. Clark and contributors.",
            "texts": [("Pillow licence", text(pillow_info / "LICENSE"))],
        },
        {
            "name": f"cryptography {ver('cryptography')} (encrypts projects and recovery files: AES-256-GCM), with "
            f"the OpenSSL library built into it",
            "licence": "Apache License 2.0 or BSD 3-Clause (the user's choice); OpenSSL: Apache License 2.0",
            "notice": "Copyright (c) Individual contributors to the cryptography project (pyca). OpenSSL: Copyright "
            "(c) 1998-2026 The OpenSSL Project Authors.",
            "texts": [
                (
                    f"cryptography: {name}",
                    text(SITE / f"cryptography-{ver('cryptography')}.dist-info" / "licenses" / name),
                )
                for name in ("LICENSE", "LICENSE.APACHE", "LICENSE.BSD")
            ],
        },
        {
            "name": f"cffi {ver('cffi')} (needed by cryptography)",
            "licence": "MIT No Attribution (MIT-0)",
            "notice": "Copyright (c) Armin Rigo, Maciej Fijalkowski and the cffi contributors.",
            "texts": [("cffi licence", text(SITE / f"cffi-{ver('cffi')}.dist-info" / "licenses" / "LICENSE"))],
        },
        {
            "name": f"pi-heif {ver('pi-heif')} (reads HEIC / HEIF photos), with libheif and libde265",
            "licence": "BSD 3-Clause (pi-heif); GNU LGPL version 3 (libheif, libde265); GCC Runtime Library Exception "
            "(libgcc, libstdc++); MIT / ZPL (winpthreads)",
            "notice": "pi-heif: Copyright (c) 2021-2023, Pillow-Heif contributors. libheif and libde265: by Dirk Farin, "
            "struktur AG and contributors (see their source). "
            "Decode only: no HEVC or AV1 encoder is included. libheif and libde265 are included unchanged as separate "
            "files (libheif-*.dll, libde265-*.dll"
            + (" in the app's Frameworks" if MAC else " in the _internal folder")
            + ") and loaded at run time; you may replace them with your own builds of the same versions (libheif "
            "1.23, libde265 1.1). Source code: https://github.com/strukturag/libheif and "
            "https://github.com/strukturag/libde265. The LGPL v3 text is in the Qt entry above.",
            "texts": [
                ("pi-heif licence", text(SITE / f"pi_heif-{ver('pi-heif')}.dist-info" / "licenses" / "LICENSE.txt"))
            ],
        },
        {
            "name": f"sounddevice {ver('sounddevice')} (plays the sound while a video plays), with PortAudio",
            "licence": "MIT License (sounddevice); MIT-style licence (PortAudio)",
            "notice": "sounddevice: Copyright (c) 2015-2025 Matthias Geier. PortAudio: Copyright (c) 1999-2011 Ross "
            "Bencina and Phil Burk. Only PortAudio's default host APIs are shipped (MME, DirectSound, WDM/KS, "
            "WASAPI on Windows; Core Audio on macOS); the ASIO builds are not included.",
            "texts": [
                (
                    "sounddevice licence",
                    text(SITE / f"sounddevice-{ver('sounddevice')}.dist-info" / "licenses" / "LICENSE"),
                ),
                (
                    "PortAudio licence",
                    "Permission is hereby granted, free of charge, to any person obtaining a copy of this software and "
                    'associated documentation files (the "Software"), to deal in the Software without restriction, '
                    "including without limitation the rights to use, copy, modify, merge, publish, distribute, "
                    "sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is "
                    "furnished to do so, subject to the following conditions:\n\nThe above copyright notice and this "
                    "permission notice shall be included in all copies or substantial portions of the Software.\n\n"
                    'THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING '
                    "BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND "
                    "NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, "
                    "DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, "
                    "OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.\n\n"
                    "The text above constitutes the entire PortAudio license; however, the PortAudio community also "
                    "makes the following non-binding requests: Any person wishing to distribute modifications to the "
                    "Software is requested to send the modifications to the original developer so that they can be "
                    "incorporated into the canonical version. It is also requested that these non-binding requests "
                    "be included along with the license above.",
                ),
            ],
        },
        {
            "name": f"pycparser {ver('pycparser')} (needed by cffi)",
            "licence": "BSD 3-Clause",
            "notice": "Copyright (c) Eli Bendersky.",
            "texts": [
                ("pycparser licence", text(SITE / f"pycparser-{ver('pycparser')}.dist-info" / "licenses" / "LICENSE"))
            ],
        },
        {
            "name": "YuNet face detection model (face_detection_yunet_2023mar.onnx), from the OpenCV Model Zoo",
            "licence": "MIT License (as published with the model in the OpenCV Model Zoo, models/face_detection_yunet)",
            "notice": "Copyright (c) 2020 Shiqi Yu <shiqi.yu@gmail.com> (the LICENSE file of "
            "opencv_zoo/models/face_detection_yunet).",
            "texts": [("MIT License", MIT)],
        },
        {
            "name": "SFace face recognition model (face_recognition_sface_2021dec.onnx), from the OpenCV Model Zoo "
            "(used on this computer only, to suggest faces that may be one person)",
            "licence": "Apache License 2.0 (as published with the model in the OpenCV Model Zoo, "
            "models/face_recognition_sface, commit 48b10fa505aeb51fbd127fc60a5c660040e823b7)",
            "notice": "SFace: Sigmoid-Constrained Hypersphere Loss for Robust Face Recognition (Zhong et al., 2021), "
            "as published in the OpenCV Model Zoo.",
            "texts": [("Apache License 2.0", text(ROOT / "face_recognition_sface_LICENSE.txt"))],
        },
        {
            "name": "Nunito typeface (fonts\\nunito\\Nunito[wght].ttf, Nunito-Italic[wght].ttf), the app's lettering",
            "licence": "SIL Open Font License 1.1",
            "notice": "Copyright 2014 The Nunito Project Authors (github.com/googlefonts/nunito).",
            "texts": [("SIL Open Font License 1.1", text(ROOT / "fonts" / "nunito" / "OFL.txt"))],
        },
        {
            "name": "Noto Emoji pictures (assets\\stickers\\emoji_u*.png), the sticker covers",
            "licence": "Apache License 2.0 (the images, per the Noto Emoji project's README); the project's fonts are "
            "under the SIL Open Font License 1.1, whose text is included as well",
            "notice": "Copyright 2013 Google LLC. From github.com/googlefonts/noto-emoji (2D/png/512), commit "
            "3f09871afd5de7289104b2feb6192f5c196af32a; unchanged (resized on screen).",
            "texts": [
                ("Apache License 2.0", text(ROOT / "assets" / "stickers" / "LICENSE-Apache-2.0.txt")),
                ("SIL Open Font License 1.1", text(ROOT / "assets" / "stickers" / "LICENSE-OFL.txt")),
            ],
        },
        {
            "name": 'Sample photo and video (assets\\samples\\sample_photo.jpg, sample_video.mp4), for "Try a sample"',
            "licence": "Pexels License (www.pexels.com/license): free to use and change, no credit required",
            "notice": '"A family sitting on brown field" and "Family eating together", from Pexels; made smaller, '
            "their own hidden data replaced with clearly fake hidden data. Credited with thanks.",
            "texts": [("Where the sample media comes from", text(ROOT / "assets" / "samples" / "SOURCES.txt"))],
        },
        {
            "name": f"FFmpeg {version.FFMPEG_VERSION} (ffmpeg.exe, the gyan.dev 'essentials' build; a separate "
            "program RedactStudio runs to add the sound back and to clean videos)",
            "licence": "GNU GPL version 3 (this build is configured with --enable-gpl --enable-version3)",
            "notice": (
                "Copyright (c) 2000-2026 the FFmpeg developers. ffmpeg.exe is a separate program, shipped next to "
                "RedactStudio.exe and run as its own process.\n\n   " + version.ffmpeg_source_note(mac=False)
            ),
            "texts": [("GNU GENERAL PUBLIC LICENSE, version 3", gpl3)],
        }
        if not MAC
        else {
            "name": "FFmpeg (ffmpeg, a static build for Apple silicon; a separate program RedactStudio runs to add "
            "the sound back and to clean videos)",
            "licence": "GNU GPL (the build's own configuration is in its source archive)",
            "notice": (
                "Copyright (c) 2000-2026 the FFmpeg developers. ffmpeg is a separate program inside "
                "RedactStudio.app, run as its own process.\n\n   " + version.ffmpeg_source_note(mac=True)
            ),
            "texts": [("GNU GENERAL PUBLIC LICENSE, version 3", gpl3)],
        },
        {
            "name": f"PyInstaller {ver('pyinstaller')} bootloader (the small program that starts "
            + ("RedactStudio.app" if MAC else "RedactStudio.exe")
            + ")",
            "licence": "GNU GPL version 2 with the PyInstaller bootloader exception (programs built with it may be "
            "given out under any licence)",
            "notice": "Copyright (c) 2010-2026, PyInstaller Development Team.",
            "texts": [("PyInstaller licence", text(pyi_info / "COPYING.txt"))],
        },
    ] + (
        []
        if MAC  # (no Visual C++ runtime on a Mac)
        else [
            {
                "name": "Microsoft Visual C++ runtime (VCRUNTIME140.dll, MSVCP140.dll and related files)",
                "licence": "Microsoft Visual C++ Redistributable licence terms (redistributable files)",
                "notice": "Copyright (c) Microsoft Corporation. Included unchanged, as allowed for redistributable files.",
                "texts": [],
            },
        ]
    )


# The captions pack (requirements-captions.txt): these and everything they need. A component already listed above
# is not listed again.
CAPTION_PACKAGES = ["faster-whisper", "ctranslate2", "tokenizers", "onnxruntime", "huggingface-hub", "spacy",
                    "en-core-web-sm"]  # fmt: skip
ALREADY = {"numpy", "pillow", "opencv-python", "pyside6", "pyside6-essentials", "shiboken6", "pyinstaller",
           "cryptography", "cffi", "pycparser"}  # fmt: skip
# Copyright lines of packages that ship no licence file in their wheel
NO_FILE = {
    "ctranslate2": ("MIT License", "Copyright (c) 2018- SYSTRAN. Copyright (c) 2019- The OpenNMT Authors. (The "
                    "LICENSE file of github.com/OpenNMT/CTranslate2; the wheel has no licence file.)"),
    "tokenizers": ("Apache License 2.0", "Copyright 2020 The HuggingFace Team."),
    "flatbuffers": ("Apache License 2.0", "Copyright 2014 Google Inc."),
}  # fmt: skip
# Licence texts for packages with NO licence file in their wheel. Each entry was read by hand from the package's own
# METADATA (its "License:" line) and must name that licence. A package with no licence file that is not listed here
# stops the notices: it is never given a licence by guess.
NO_FILE_TEXT = {
    "ctranslate2": ("MIT", MIT),  # METADATA of ctranslate2 4.8.4: "License: MIT"
}  # fmt: skip


def key(name):
    return re.sub(r"[-_.]+", "-", name).lower()


NOT_SHIPPED = {"av"}  # PyAV: left out of every build (RedactStudio.spec excludes; engine/transcribe.without_pyav)


def caption_packages():
    """The captions pack's Python packages, with what they need (installed packages only; nothing is downloaded)."""
    found, todo = {}, list(CAPTION_PACKAGES)
    while todo:
        name = todo.pop()
        if key(name) in found or key(name) in ALREADY or key(name) in NOT_SHIPPED:
            continue
        try:
            dist = md.distribution(name)
        except md.PackageNotFoundError:
            continue
        found[key(name)] = dist
        for req in dist.requires or []:
            if "extra ==" not in req:
                todo.append(re.split(r"[ ;<>=!\[(~]", req)[0])
    return [found[k] for k in sorted(found)]


def licence_of(dist):
    m = dist.metadata
    expr = m.get("License-Expression")
    if expr:
        return expr
    classes = [c.split("::")[-1].strip() for c in m.get_all("Classifier") or [] if c.startswith("License ::")]
    short = (m.get("License") or "").strip()
    return "; ".join(classes) or (short if short and len(short) < 80 else "see the licence text below")


def captions_pack():
    """The components of the captions pack (only when it is installed here, and not for a build without captions:
    REDACTSTUDIO_NO_CAPTIONS=1, as RedactStudio.spec)."""
    model = ROOT / "models" / "whisper-medium"
    if os.environ.get("REDACTSTUDIO_NO_CAPTIONS") == "1" or not (model / "model.bin").exists():
        return []
    hf = md.distribution("huggingface-hub")
    assert hf.files is not None
    apache = text(Path(str(hf.locate_file(""))) / next(
        str(f) for f in hf.files if f.name.upper().startswith("LICENSE")))  # fmt: skip
    items = [
        {
            "name": "Whisper medium speech recognition model (OpenAI), converted for CTranslate2 "
            "(models\\whisper-medium; captions pack)",
            "licence": "MIT License",
            "notice": "Copyright (c) 2022 OpenAI. The model runs on this computer only.",
            "texts": [("Whisper licence", text(model / "LICENSE"))],
        },
        {
            "name": "Silero VAD voice activity model (silero_vad_v6.onnx, inside faster-whisper; captions pack)",
            "licence": "MIT License",
            "notice": "Copyright (c) 2020-present Silero Team.",
            "texts": [("MIT License", MIT)],
        },
    ]
    for dist in caption_packages():
        name = dist.metadata["Name"]
        files = [f for f in dist.files or [] if re.search(r"(LICEN[CS]E|COPYING|NOTICE)", f.name, re.I)]
        texts = [(f"{name}: {f.name}", text(dist.locate_file(f))) for f in files]
        lic, notice = NO_FILE.get(key(name), (licence_of(dist), ""))
        if not texts and "Apache" in lic:
            texts = [("Apache License 2.0", apache)]
        if not texts and key(name) in NO_FILE_TEXT and NO_FILE_TEXT[key(name)][0] in lic:
            texts = [(f"{NO_FILE_TEXT[key(name)][0]} licence", NO_FILE_TEXT[key(name)][1])]
        if not texts:
            sys.exit(
                f"No licence text for {name} {dist.version}: its package has no licence file. Read its licence from "
                "its METADATA, add it to NO_FILE_TEXT in tools/notices.py, then run this again."
            )
        what = "the English model for names and places" if key(name) == "en-core-web-sm" else "captions pack"
        items.append({"name": f"{name} {dist.version} ({what})", "licence": lic, "notice": notice, "texts": texts})
    return items


def font_items() -> list[dict[str, object]]:
    """The bundled fonts in fonts/ (always bundled by RedactStudio.spec, with or without the captions pack).
    Nunito (the app's own lettering) has its notice in components(), so it is not listed again here."""
    items: list[dict[str, object]] = []
    fonts = ROOT / "fonts"
    for folder in sorted(p for p in fonts.iterdir() if p.is_dir()):
        if folder.name == "nunito":
            continue
        lic_file = next((folder / n for n in ("OFL.txt", "LICENSE.txt") if (folder / n).exists()), None)
        if lic_file is None:
            continue
        faces = ", ".join(sorted(f.name for f in folder.glob("*.ttf")))
        first = next((ln for ln in text(lic_file).splitlines() if "Copyright" in ln), "")
        items.append({
            "name": f"Caption font: {faces} (fonts\\{folder.name})",
            "licence": "SIL Open Font License 1.1" if lic_file.name == "OFL.txt" else "Apache License 2.0",
            "notice": first.strip().rstrip(".") + ". From the Google Fonts repository (fonts\\SOURCES.txt lists each file "
            "with its checksum).",
            "texts": [(lic_file.name, text(lic_file))],
        })  # fmt: skip
    return items


def nvidia_part():
    """NVIDIA's CUDA libraries: only when the installer carries the optional part "Faster captions on NVIDIA graphics"
    (build/release.py with REDACTSTUDIO_CUDA=1, a decision on NVIDIA's terms)."""
    if os.environ.get("REDACTSTUDIO_CUDA") != "1" or os.environ.get("REDACTSTUDIO_NO_CAPTIONS") == "1":
        return []
    items = []
    for pkg, what in [("nvidia-cublas-cu12", "cuBLAS"), ("nvidia-cudnn-cu12", "cuDNN"),
                      ("nvidia-cuda-nvrtc-cu12", "NVRTC")]:  # fmt: skip
        dist = md.distribution(pkg)
        assert dist.files is not None
        lic = next(f for f in dist.files if f.name == "License.txt")
        items.append({
            "name": f"NVIDIA {what} {dist.version} (optional part \"Faster captions on NVIDIA graphics\", _internal\\cuda)",
            "licence": "NVIDIA proprietary licence (redistributable runtime files; see the text below)",
            "notice": "Copyright (c) NVIDIA Corporation. Included unchanged, only for RedactStudio's captions.",
            "texts": [(f"NVIDIA {what} licence", text(dist.locate_file(lic)))],
        })  # fmt: skip
    return items


def main():
    items = components() + captions_pack() + font_items() + nvidia_part()
    out = [
        f"{version.APP_NAME} {version.VERSION}: THIRD-PARTY NOTICES",
        "=" * 60,
        "",
        f"{version.APP_NAME} is {version.COPYRIGHT}",
        "It includes the following components, each under its own licence. Full licence texts follow the list.",
        "",
    ]
    for n, c in enumerate(items, 1):
        out += [f"{n}. {c['name']}", f"   Licence: {c['licence']}", f"   {c['notice']}", ""]
    for n, c in enumerate(items, 1):
        for title, body in c["texts"]:
            out += ["", "-" * 100, f"[{n}] {c['name']}", f"    {title}", "-" * 100, "", body, ""]
    path = ROOT / "THIRD-PARTY-NOTICES.txt"
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"wrote {path.name}: {len(items)} components, {path.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
