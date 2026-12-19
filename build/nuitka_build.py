"""Build RedactStudio with Nuitka (a folder build, like PyInstaller's): compiles the app's Python to C. The version and
file details come from version.py.

Run:  .venv\\Scripts\\python build\\nuitka_build.py        (makes dist\\nuitka\\RedactStudio\\RedactStudio.exe)
Nuitka may download its own C compiler the first time (that is the only download).
"""

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import version  # noqa: E402

OUT = ROOT / "dist" / "nuitka"


def main():
    if subprocess.run([sys.executable, str(ROOT / "tools" / "build_preflight.py")], cwd=ROOT).returncode != 0:
        sys.exit("Build stopped: see the list above.")  # (assets/, fonts/, studio/qml/ are copied whole)
    numbers = ".".join(str(n) for n in version.version_tuple())
    cmd = [
        sys.executable,
        "-m",
        "nuitka",
        "main.py",
        "--standalone",
        "--assume-yes-for-downloads",
        "--enable-plugin=pyside6",
        "--include-qt-plugins=qml",
        "--windows-console-mode=disable",
        f"--windows-icon-from-ico={ROOT / 'assets' / 'RedactStudio.ico'}",
        f"--company-name={version.COMPANY}",
        f"--product-name={version.APP_NAME}",
        f"--file-description={version.DESCRIPTION}",
        f"--copyright={version.COPYRIGHT}",
        f"--file-version={numbers}",
        f"--product-version={numbers}",
        "--output-filename=RedactStudio.exe",
        f"--output-dir={OUT}",
        "--include-data-files=face_detection_yunet_2023mar.onnx=face_detection_yunet_2023mar.onnx",
        "--include-data-files=face_recognition_sface_2021dec.onnx=face_recognition_sface_2021dec.onnx",
        "--include-data-dir=assets=assets",
        "--include-data-dir=fonts=fonts",
        "--include-data-dir=studio/qml=studio/qml",
        "--include-data-files=THIRD-PARTY-NOTICES.txt=THIRD-PARTY-NOTICES.txt",
        "--include-data-files=LICENSE=LICENSE",
        "--include-data-files=LICENSE-EXCEPTION.txt=LICENSE-EXCEPTION.txt",
        "--include-data-files=CHANGELOG.md=CHANGELOG.md",
        "--include-module=version",
        # Never part of the Qt app
        "--nofollow-import-to=tkinter,customtkinter,gui,tests,tools,benchmarks,matplotlib,scipy,pandas,IPython,av",
        "--noinclude-qt-translations",
        "--remove-output",
    ]
    print(" ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)
    built = OUT / "main.dist"
    final = OUT / "RedactStudio"
    if final.exists():
        shutil.rmtree(final)
    built.rename(final)
    print("built", final)


if __name__ == "__main__":
    main()
