# -*- mode: python ; coding: utf-8 -*-
# RedactStudio (Qt interface). Build:  .venv\Scripts\python -m PyInstaller --noconfirm RedactStudio.spec
# Only the Qt parts the app uses are kept, to keep the download small. Nothing that can reach the internet
# beyond what Qt Quick itself needs (QtNetwork is required by QtQml; the app refuses every request).

import sys
from pathlib import Path

sys.path.insert(0, str(Path(SPECPATH)))
sys.path.insert(0, str(Path(SPECPATH) / 'tools'))
import build_preflight  # noqa: E402
import version  # noqa: E402  (the one place the version lives)

if build_preflight.main() != 0:  # assets/, fonts/ and studio/qml/ are copied whole: only the app's own files
    raise SystemExit('Build stopped: see the list above.')
from PyInstaller.utils.win32.versioninfo import (  # noqa: E402
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)

VERSION_INFO = VSVersionInfo(
    ffi=FixedFileInfo(filevers=version.version_tuple(), prodvers=version.version_tuple(), mask=0x3F, flags=0x0,
                      OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("CompanyName", version.COMPANY),
            StringStruct("FileDescription", version.DESCRIPTION),
            StringStruct("FileVersion", version.VERSION),
            StringStruct("InternalName", version.APP_NAME),
            StringStruct("LegalCopyright", version.COPYRIGHT),
            StringStruct("OriginalFilename", "RedactStudio.exe"),
            StringStruct("ProductName", version.APP_NAME),
            StringStruct("ProductVersion", version.VERSION),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

datas = [
    ('face_detection_yunet_2023mar.onnx', '.'),
    ('face_recognition_sface_2021dec.onnx', '.'),
    ('assets', 'assets'),
    ('fonts', 'fonts'),
    ('studio/qml', 'studio/qml'),
    ('THIRD-PARTY-NOTICES.txt', '.'),
    ('LICENSE', '.'),
    ('LICENSE-EXCEPTION.txt', '.'),
    ('CHANGELOG.md', '.'),
]

# The captions pack's libraries (speech recognition, names and places). The model itself (models\whisper-medium,
# about 1.5 GB) is not in the build: build/release.py adds it as the installer's "Captions and speech tools" part.
# REDACTSTUDIO_NO_CAPTIONS=1 builds without these libraries (the smaller download without captions).
import os  # noqa: E402

from PyInstaller.utils.hooks import collect_all  # noqa: E402

CAPTIONS = os.environ.get('REDACTSTUDIO_NO_CAPTIONS') != '1'
binaries, hiddenimports = [], []
# HEIC / HEIF (pi-heif): imported inside a function, its libheif / libde265 libraries in a folder of their own
_d, _b, _h = collect_all('pi_heif')
datas += _d
binaries += _b
hiddenimports += _h
if CAPTIONS:
    for package in ('faster_whisper', 'ctranslate2', 'onnxruntime', 'tokenizers', 'spacy', 'thinc', 'blis',
                    'en_core_web_sm', 'srsly', 'cymem', 'preshed', 'murmurhash', 'catalogue', 'confection',
                    'spacy_legacy', 'spacy_loggers', 'wasabi', 'weasel', 'pydantic', 'pydantic_core'):
        d, b, h = collect_all(package)
        datas += d
        binaries += b
        hiddenimports += h

# Python modules the app never uses
excludes = [
    'tkinter', 'customtkinter', 'darkdetect',
    'PySide6.QtWidgets', 'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'PySide6.QtWebEngineQuick',
    'PySide6.QtMultimedia', 'PySide6.QtSql', 'PySide6.QtTest', 'PySide6.QtDesigner', 'PySide6.QtHelp',
    'PySide6.QtPdf', 'PySide6.QtPrintSupport', 'PySide6.QtSvg', 'PySide6.QtXml',  # (QtOpenGL is needed by QtQuick)
    'PySide6.QtOpenGLWidgets', 'PySide6.QtQuickWidgets', 'PySide6.QtUiTools', 'PySide6.QtConcurrent',
    'PySide6.QtDBus', 'PySide6.QtQuickTest', 'PySide6.QtQuick3D', 'PySide6.QtCharts',
    'matplotlib', 'scipy', 'pandas', 'IPython',
    'av',  # PyAV: never called (sound is decoded with FFmpeg; engine/transcribe.without_pyav stands in for it)
] + ([] if CAPTIONS else ['faster_whisper', 'ctranslate2', 'onnxruntime', 'tokenizers', 'spacy', 'thinc',
                          'en_core_web_sm'])

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=['PySide6.QtQuick', 'PySide6.QtQml', 'PySide6.QtNetwork'] + hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

# Qt files the app does not need (QML modules, styles, plugins, translations, the software OpenGL fallback)
DROP = [
    'qml/QtQuick/VirtualKeyboard', 'qml/QtQuick/Pdf', 'qml/QtQuick/Particles', 'qml/QtQuick/Timeline',
    'qml/QtQuick/VectorImage', 'qml/QtQuick/Scene2D', 'qml/QtQuick/Scene3D', 'qml/QtQuick/LocalStorage',
    'qml/QtQuick/NativeStyle', 'qml/QtQuick/tooling', 'qml/QtTest', 'qml/Qt/labs/lottieqt', 'qml/Qt/labs/wavefrontmesh',
    'qml/Qt/labs/sharedimage', 'qml/Qt/labs/StyleKit', 'qml/Qt/labs/synchronizer',
    'qml/QtQuick/Controls/Material', 'qml/QtQuick/Controls/Universal', 'qml/QtQuick/Controls/Fusion',
    'qml/QtQuick/Controls/Imagine', 'qml/QtQuick/Controls/FluentWinUI3', 'qml/QtQuick/Controls/Windows',
    'translations', 'plugins/sqldrivers', 'plugins/designer', 'plugins/qmltooling', 'plugins/qmllint',
    'plugins/tls',
    'opengl32sw.dll', 'Qt6WebEngine', 'Qt6Pdf', 'Qt6Designer', 'Qt6Multimedia', 'Qt6Sql', 'Qt6Test',
    'Qt6QuickTest', 'Qt6Help', 'Qt6Lottie', 'Qt6QuickParticles', 'Qt6QuickTimeline', 'Qt6QmlLocalStorage',
    'Qt6VirtualKeyboard', 'Qt6QuickVectorImage', 'Qt6LabsWavefrontMesh', 'Qt6LabsSharedImage', 'Qt6LabsStyleKit',
    'Qt6QuickControls2Material', 'Qt6QuickControls2Universal', 'Qt6QuickControls2Fusion', 'Qt6QuickControls2Imagine',
    'Qt6QuickControls2FluentWinUI3', 'Qt6QuickControls2WindowsStyleImpl', 'Qt6Widgets', 'Qt6OpenGLWidgets',
    'Qt6PrintSupport', 'Qt6QuickWidgets', 'Qt6DesignerComponents', 'Qt6UiTools',
    # sounddevice's PortAudio: only the 64-bit build is used; the ASIO builds (Steinberg's SDK, its own
    # licence) are never loaded unless SD_ENABLE_ASIO is set, so they are not shipped
    'libportaudio32bit', 'libportaudioarm64', '-asio.dll',
    # NVIDIA's CUDA libraries (requirements-gpu.txt, about 1.3 GB) never go into the app itself: the installer's
    # optional part "Faster captions on NVIDIA graphics" puts them in _internal/cuda (build/release.py)
    'nvidia/', 'cublas', 'cudnn', 'nvrtc', 'cudart', 'nvjitlink', 'cufft', 'curand', 'cusparse', 'cusolver',
]
# Folder names that are Qt's own: matched only under PySide6/ (another package may have its own "translations")
QT_FOLDERS = ('qml/', 'translations', 'plugins/')


def keep(entry):
    name = entry[0].replace('\\', '/').lower()  # (Windows: names are not case-sensitive)
    for part in DROP:
        part = part.lower()
        if part.startswith(QT_FOLDERS):
            if 'pyside6/' + part in name:
                return False
        elif part in name:
            return False
    return True


a.datas = [d for d in a.datas if keep(d)]
a.binaries = [b for b in a.binaries if keep(b)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='RedactStudio',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets\\RedactStudio.ico'],
    version=VERSION_INFO,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='RedactStudio',
)
