# -*- mode: python ; coding: utf-8 -*-
# RedactStudio for macOS (Apple silicon, arm64): RedactStudio.app. WRITTEN ON WINDOWS, NOT YET RUN ON A MAC: docs/BUILDING-MAC.md.
# Build (on a Mac, from the project folder; build/mac/release_mac.sh does this):
#   FFMPEG=<static arm64 ffmpeg> .venv/bin/python -m PyInstaller --noconfirm build/mac/RedactStudio-mac.spec
# The same app as RedactStudio.spec (Windows): the same files, the same Qt parts dropped (by their macOS names).
# REDACTSTUDIO_NO_CAPTIONS=1 builds without the captions pack. With it, the speech model (models/whisper-medium,
# checked by tools/fetch_models.py) goes INTO the app: a Mac app has no installer to add it later.
# Nothing is signed here; PyInstaller only gives the app the ad-hoc signature Apple silicon needs to start it at all
# (no identity, no notarization: docs/BUILDING-MAC.md).

import os
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
import version  # noqa: E402  (the one place the version lives)
from studio import brand  # noqa: E402  (the app's identifiers)

if sys.platform != 'darwin':
    raise SystemExit('RedactStudio-mac.spec builds on macOS only (Windows: RedactStudio.spec)')

import build_preflight  # noqa: E402

if build_preflight.main() != 0:  # assets/, fonts/ and studio/qml/ are copied whole: only the app's own files
    raise SystemExit('Build stopped: see the list above.')

# The app icon: macOS wants an .icns. assets/RedactStudio.icns if one is added there; otherwise
# build/mac/release_mac.sh makes dist/mac-icon/RedactStudio.icns from assets/logo.png before this runs.
ICON = ROOT / 'assets' / 'RedactStudio.icns'
if not ICON.is_file():
    ICON = ROOT / 'dist' / 'mac-icon' / 'RedactStudio.icns'
if not ICON.is_file():
    raise SystemExit('No app icon: run build/mac/release_mac.sh (it makes dist/mac-icon/RedactStudio.icns)')

datas = [
    (str(ROOT / 'face_detection_yunet_2023mar.onnx'), '.'),
    (str(ROOT / 'face_recognition_sface_2021dec.onnx'), '.'),
    (str(ROOT / 'assets'), 'assets'),
    (str(ROOT / 'fonts'), 'fonts'),
    (str(ROOT / 'studio' / 'qml'), 'studio/qml'),
    (str(ROOT / 'THIRD-PARTY-NOTICES.txt'), '.'),
    (str(ROOT / 'LICENSE'), '.'),
    (str(ROOT / 'LICENSE-EXCEPTION.txt'), '.'),
    (str(ROOT / 'CHANGELOG.md'), '.'),
]

# FFmpeg: a separate program (GPL), next to the app's own files (engine.common.find_ffmpeg looks there)
FFMPEG = os.environ.get('FFMPEG')
if not FFMPEG or not Path(FFMPEG).is_file():
    raise SystemExit('Set FFMPEG=<path to the static arm64 ffmpeg> (docs/BUILDING-MAC.md: FFmpeg)')
binaries = [(FFMPEG, '.')]
hiddenimports = []

from PyInstaller.utils.hooks import collect_all  # noqa: E402

CAPTIONS = os.environ.get('REDACTSTUDIO_NO_CAPTIONS') != '1'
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
    # The speech model: only its own files, each checked against its pinned SHA-256 first
    import fetch_models  # noqa: E402

    for name, _url, size, digest in fetch_models.FILES:
        path = fetch_models.MODELS / name
        if not fetch_models.is_right(path, size, digest):
            raise SystemExit(f'{path} is missing or wrong: run  .venv/bin/python tools/fetch_models.py')
        datas.append((str(path), str(Path('models') / Path(name).parent)))

excludes = [
    'tkinter', 'customtkinter', 'darkdetect',
    'PySide6.QtWidgets', 'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'PySide6.QtWebEngineQuick',
    'PySide6.QtMultimedia', 'PySide6.QtSql', 'PySide6.QtTest', 'PySide6.QtDesigner', 'PySide6.QtHelp',
    'PySide6.QtPdf', 'PySide6.QtPrintSupport', 'PySide6.QtSvg', 'PySide6.QtXml',  # (QtOpenGL is needed by QtQuick)
    'PySide6.QtOpenGLWidgets', 'PySide6.QtQuickWidgets', 'PySide6.QtUiTools', 'PySide6.QtConcurrent',
    'PySide6.QtDBus', 'PySide6.QtQuickTest', 'PySide6.QtQuick3D', 'PySide6.QtCharts',
    'matplotlib', 'scipy', 'pandas', 'IPython',
    'studio.native',  # Windows only (taskbar, jump list); studio/platform/mac.py is used instead
] + ([] if CAPTIONS else ['faster_whisper', 'ctranslate2', 'onnxruntime', 'tokenizers', 'spacy', 'thinc',
                          'en_core_web_sm', 'av'])

a = Analysis(
    [str(ROOT / 'main.py')],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=['PySide6.QtQuick', 'PySide6.QtQml', 'PySide6.QtNetwork', 'studio.platform.mac'] + hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

# Qt files the app does not need. QML modules as on Windows; Qt libraries by their macOS names (QtPdf.framework).
# Kept: QtQuick.Controls.Basic, Qt.labs.platform (the menu bar), QtOpenGL, the cocoa platform plugin.
DROP = [
    'qml/QtQuick/VirtualKeyboard', 'qml/QtQuick/Pdf', 'qml/QtQuick/Particles', 'qml/QtQuick/Timeline',
    'qml/QtQuick/VectorImage', 'qml/QtQuick/Scene2D', 'qml/QtQuick/Scene3D', 'qml/QtQuick/LocalStorage',
    'qml/QtQuick/NativeStyle', 'qml/QtQuick/tooling', 'qml/QtTest', 'qml/Qt/labs/lottieqt', 'qml/Qt/labs/wavefrontmesh',
    'qml/Qt/labs/sharedimage', 'qml/Qt/labs/StyleKit', 'qml/Qt/labs/synchronizer',
    'qml/QtQuick/Controls/Material', 'qml/QtQuick/Controls/Universal', 'qml/QtQuick/Controls/Fusion',
    'qml/QtQuick/Controls/Imagine', 'qml/QtQuick/Controls/FluentWinUI3', 'qml/QtQuick/Controls/Windows',
    'qml/QtQuick/Controls/macOS', 'qml/QtQuick/Controls/iOS',
    'translations', 'plugins/sqldrivers', 'plugins/designer', 'plugins/qmltooling', 'plugins/qmllint',
    'plugins/tls',
    'QtWebEngine', 'QtPdf.framework', 'QtDesigner', 'QtMultimedia', 'QtSql.framework', 'QtTest.framework',
    'QtQuickTest', 'QtHelp.framework', 'QtLottie', 'QtQuickParticles', 'QtQuickTimeline', 'QtQmlLocalStorage',
    'QtVirtualKeyboard', 'QtQuickVectorImage', 'QtLabsWavefrontMesh', 'QtLabsSharedImage', 'QtLabsStyleKit',
    'QtQuickControls2Material', 'QtQuickControls2Universal', 'QtQuickControls2Fusion', 'QtQuickControls2Imagine',
    'QtQuickControls2FluentWinUI3', 'QtQuickControls2IOSStyleImpl', 'QtQuickControls2MacOSStyleImpl',
    'QtOpenGLWidgets', 'QtPrintSupport', 'QtQuickWidgets', 'QtUiTools',
]
# QtWidgets.framework is NOT dropped: Qt.labs.platform may load it for its fallback; check on the first Mac build


def keep(entry):
    name = entry[0].replace('\\', '/')
    return not any(part in name for part in DROP)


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
    argv_emulation=False,  # files from Finder arrive as Qt FileOpen events (studio.instance.Application)
    target_arch='arm64',
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(ICON)],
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

# Photos and videos the app opens: listed for Finder's "Open With" and for dropping on the Dock icon. Rank
# "Alternate": RedactStudio is offered, never made the default app for these files.
PHOTOS = ['public.jpeg', 'public.png', 'com.microsoft.bmp', 'org.webmproject.webp', 'public.heic', 'public.heif']
VIDEOS = ['public.mpeg-4', 'com.apple.quicktime-movie', 'public.avi', 'org.matroska.mkv', 'com.apple.m4v-video']

app = BUNDLE(
    coll,
    name='RedactStudio.app',
    icon=str(ICON),
    bundle_identifier=brand.MAC_BUNDLE_ID,
    version=version.VERSION,
    info_plist={
        'CFBundleName': version.APP_NAME,
        'CFBundleDisplayName': version.APP_NAME,
        'CFBundleShortVersionString': version.VERSION,
        'CFBundleVersion': version.VERSION,
        'NSHumanReadableCopyright': version.COPYRIGHT,
        'LSMinimumSystemVersion': '14.0',  # onnxruntime 1.31 (captions) needs it; tools/mac_wheels.py
        'LSArchitecturePriority': ['arm64'],
        'LSApplicationCategoryType': 'public.app-category.photography',
        'NSHighResolutionCapable': True,
        'NSRequiresAquaSystemAppearance': False,
        'CFBundleDocumentTypes': [
            {'CFBundleTypeName': 'Photo', 'CFBundleTypeRole': 'Editor', 'LSHandlerRank': 'Alternate',
             'LSItemContentTypes': PHOTOS},
            {'CFBundleTypeName': 'Video', 'CFBundleTypeRole': 'Editor', 'LSHandlerRank': 'Alternate',
             'LSItemContentTypes': VIDEOS},
        ],
    },
)
