"""Make a release: run the tests, build RedactStudio (PyInstaller, the recommended build), build the installer, and write
dist/release/ with RedactStudio-<version>-Setup.exe (with the "Captions and speech tools" part, ticked by default),
RedactStudio-<version>-Setup-NoCaptions.exe (about 1.5 GB smaller, no captions), the FFmpeg source archive, a CycloneDX SBOM
(RedactStudio-<version>-sbom.cdx.json), SHA256SUMS.txt and RELEASE-NOTES.txt.

Run:  .venv\\Scripts\\python build\\release.py            (add --skip-tests only to rebuild after a test run)
Needs: Inno Setup 6 (ISCC.exe), ffmpeg.exe (on the PATH, or FFMPEG=<path to ffmpeg.exe>) and
FFMPEG_SOURCE=<the source archive of that exact ffmpeg build>, which is shipped next to the installer (the GPL needs
the source to go out with the program), and FFMPEG_LIBS_SOURCE=<one archive with the sources of the libraries built
into it (x264 and the others)>, shipped next to it; the build settings (ffmpeg -buildconf) are written there too.
ffmpeg.exe must be the gyan.dev ESSENTIALS build the notices name. The release stops at once if either archive is
missing, or if the captions
model (models\\whisper-medium, fetched by tools\\fetch_models.py) is missing or not the pinned version.
"""

import datetime
import hashlib
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import version  # noqa: E402

sys.path.insert(0, str(ROOT / "tools"))
import lock  # noqa: E402

PY = sys.executable
APP = ROOT / "dist" / "RedactStudio"
APP_NO_CAPTIONS = ROOT / "dist" / "nocaptions" / "RedactStudio"
CAPTIONS_MODEL = ROOT / "models" / "whisper-medium"
OUT = ROOT / "dist" / "release"
ISCC_PLACES = [
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
    Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
    Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
]


def step(text):
    print(f"\n== {text}", flush=True)


def run(cmd, **kw):
    subprocess.run([str(c) for c in cmd], cwd=ROOT, check=True, **kw)


def starts(app, name):
    """The built app must start: the developer self-test (REDACTSTUDIO_DEV, its own data folder) opens the bundled
    sample video, saves a picture of the window and quits. A build that can't load its window stops the release."""
    import json
    import tempfile

    with tempfile.TemporaryDirectory(prefix="rs_release_") as tmp:
        state = Path(tmp) / "state.json"
        env = {**os.environ, "REDACTSTUDIO_DEV": "1", "REDACTSTUDIO_DATA": tmp, "REDACTSTUDIO_SHOT_MS": "8000",
               "REDACTSTUDIO_SHOT": str(Path(tmp) / "shot.png"), "REDACTSTUDIO_STATE": str(state)}  # fmt: skip
        sample = app / "_internal" / "assets" / "samples" / "sample_video.mp4"
        try:
            subprocess.run([str(app / "RedactStudio.exe"), str(sample)], env=env, timeout=120)
        except subprocess.TimeoutExpired:
            pass
        if not state.exists():
            sys.exit(f"The built app ({name}) did not start. Nothing was released.")
        got = json.loads(state.read_text(encoding="utf-8"))
        if got.get("docs") != ["sample_video.mp4"]:
            sys.exit(f"The built app ({name}) started but did not open the sample video: {got}")
        print(f"started: {got}")


def sign(files):
    """CODE SIGNING HOOK (empty on purpose). This is where the exe and the installer will be signed once the project has a
    code-signing certificate, for example with signtool:
        signtool sign /fd SHA256 /tr <timestamp server> /td SHA256 /f <certificate> <file>
    It must run BEFORE the checksums are written. Nothing is signed now."""
    return


def cuda_pack():
    """The installer part "Faster captions on NVIDIA graphics": NVIDIA's CUDA libraries for the speech model (from the
    pinned pip packages in requirements-gpu.txt) and their licence texts, in one folder."""
    import site

    out = ROOT / "build" / "cuda-pack"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    wanted = ("cublas64_", "cublasLt64_", "nvrtc", "cudnn")
    found = 0
    for root in site.getsitepackages():
        nv = Path(root) / "nvidia"
        for dll in sorted(nv.glob("*/bin/*.dll")):
            if dll.name.startswith(wanted):
                shutil.copy2(dll, out / dll.name)
                found += 1
        for lic in sorted(Path(root).glob("nvidia_*.dist-info/licenses/License.txt")):
            shutil.copy2(lic, out / f"{lic.parent.parent.name.split('-')[0]}-License.txt")
    if not (out / "cublas64_12.dll").exists() or not (out / "cudnn64_9.dll").exists():
        sys.exit(
            r"NVIDIA's CUDA libraries are missing. Run: .venv\Scripts\python -m pip install -r requirements-gpu.txt"
        )
    print(f"CUDA libraries for the installer: {found} files, "
          f"{sum(f.stat().st_size for f in out.iterdir()) / 2**30:.2f} GB")  # fmt: skip
    return out


def find_sample_video():
    sample = ROOT / "assets" / "samples" / "sample_video.mp4"
    if not sample.is_file():
        sys.exit(
            f"The release needs {sample}: the app's sample video (it is not in git, so it is not in a clone). "
            "Put the file there, then run this again."
        )
    return sample


def find_iscc():
    found = shutil.which("ISCC") or next((str(p) for p in ISCC_PLACES if p.exists()), None)
    if not found:
        sys.exit("Inno Setup 6 (ISCC.exe) was not found. Install it, then run this again.")
    return found


def find_ffmpeg():
    exe = os.environ.get("FFMPEG") or shutil.which("ffmpeg")
    if not exe or not Path(exe).exists():
        sys.exit(
            "ffmpeg.exe was not found. Put it on the PATH or set FFMPEG=<path to ffmpeg.exe>, then run this again."
        )
    # The notices and the shipped source archive name one exact FFmpeg: the bundled program must be that one
    first = subprocess.run([exe, "-hide_banner", "-version"], capture_output=True, text=True).stdout.split("\n")[0]
    if not first.startswith(f"ffmpeg version {version.FFMPEG_VERSION}") or "essentials" not in first:
        sys.exit(
            f"{exe} is not the FFmpeg {version.FFMPEG_VERSION} essentials build (it says: {first.strip() or 'nothing'}). "
            "Set FFMPEG=<that ffmpeg.exe> (the 'full' build is a different program), use the build "
            "the notices and FFMPEG_SOURCE describe, or update version.FFMPEG_VERSION and the source archive."
        )
    return Path(exe).resolve()


def changelog(ver):
    lines, inside = [], False
    for line in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            inside = line[3:].strip() == ver
            continue
        if inside:
            lines.append(line.replace("**", ""))
    return "\n".join(lines).strip()


def find_ffmpeg_source():
    source = os.environ.get("FFMPEG_SOURCE")
    if not source:
        sys.exit(
            "FFMPEG_SOURCE is not set. The release must ship the source code of the bundled ffmpeg.exe "
            f"(FFmpeg {version.FFMPEG_VERSION}, gyan.dev essentials build). Download that build's source archive "
            "once, keep it, and set FFMPEG_SOURCE=<path to the archive>, then run this again."
        )
    if not Path(source).is_file():
        sys.exit(f"FFMPEG_SOURCE is set, but there is no file at {source}. Check the path, then run this again.")
    return Path(source).resolve()


def find_ffmpeg_libs_source():
    """The GPL wants the COMPLETE source of ffmpeg.exe: also the libraries built into it (DECISIONS 2026-11-16)."""
    source = os.environ.get("FFMPEG_LIBS_SOURCE")
    if not source:
        sys.exit(
            "FFMPEG_LIBS_SOURCE is not set. The release must also ship the source code of the libraries built into "
            "ffmpeg.exe (x264 and the others; ffmpeg -buildconf lists them). Collect them once into one archive, "
            "keep it, and set FFMPEG_LIBS_SOURCE=<path to the archive>, then run this again."
        )
    if not Path(source).is_file():
        sys.exit(f"FFMPEG_LIBS_SOURCE is set, but there is no file at {source}. Check the path, then run this again.")
    return Path(source).resolve()


def main():
    ver = version.VERSION
    ffmpeg_source = find_ffmpeg_source()  # checked first, before anything slow
    ffmpeg_libs = find_ffmpeg_libs_source()
    ffmpeg_exe = find_ffmpeg()  # (the tools too: a missing one stops here, not after the slow checks)
    iscc = find_iscc()
    find_sample_video()
    step("The build's files: only the app's own in assets/, fonts/, studio/qml/ (tools/build_preflight.py)")
    run([PY, "tools/build_preflight.py"])
    step("The captions model: every file there, with its pinned checksum (tools/fetch_models.py --check)")
    if subprocess.run([PY, "tools/fetch_models.py", "--check"], cwd=ROOT).returncode != 0:
        sys.exit(f"The captions model ({CAPTIONS_MODEL}) is missing or wrong. Run: python tools/fetch_models.py")
    if "--skip-tests" not in sys.argv:
        step("Every check: format, lint, types, all tests, zero network (tools/check.py)")
        run([PY, "-u", "tools/check.py"])  # stops here if anything fails
    step("The packages: exactly the versions that were tested (requirements-lock.txt, tools/lock.py)")
    lock_problems = lock.check(str(ROOT / "requirements-lock.txt"))
    if lock_problems:
        sys.exit(
            "The installed packages are not the tested versions:\n  "
            + "\n  ".join(lock_problems)
            + "\nInstall exactly these versions, or regenerate the lock after testing: "
            ".venv\\Scripts\\python tools\\lock.py write"
        )
    step("Installer pictures")
    run([PY, "tools/installer_art.py"])
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    setups = []
    for captions in (True, False):
        name = "with captions" if captions else "without captions"
        step(f"Build (PyInstaller), {name}")
        env = {**os.environ, "REDACTSTUDIO_NO_CAPTIONS": "0" if captions else "1"}
        # Each build's own notices (the build and its installer both carry THIRD-PARTY-NOTICES.txt): no caption
        # libraries in the one without captions
        run([PY, "tools/notices.py"], env=env)
        app = APP if captions else APP_NO_CAPTIONS
        work = ROOT / "build" / ("RedactStudio" if captions else "RedactStudio-nocaptions")
        run([PY, "-m", "PyInstaller", "--noconfirm", "--distpath", app.parent, "--workpath", work,
             "RedactStudio.spec"], env=env)  # fmt: skip
        shutil.copy2(ffmpeg_exe, app / "ffmpeg.exe")
        step(f"Start the built app once, {name}")
        starts(app, name)
        sign([app / "RedactStudio.exe"])
        step(f"Installer (Inno Setup), {name}")
        extra = [f"/DCaptions={CAPTIONS_MODEL}"] if captions else []
        cuda = captions and os.environ.get("REDACTSTUDIO_CUDA") == "1"  # (only on purpose: NVIDIA's terms)
        if cuda:  # its own file name, so it never overwrites the normal installer (installer: "-Setup-NVIDIA")
            extra.append(f"/DCuda={cuda_pack()}")
        run([iscc, "/Q", f"/DRoot={ROOT}", f"/DSourceDir={app}", f"/DOutDir={OUT}", f"/DAppVersion={ver}",
             *extra, ROOT / "build" / "installer" / "RedactStudio.iss"])  # fmt: skip
        tag = "-NVIDIA" if cuda else ("" if captions else "-NoCaptions")
        setup = OUT / f"RedactStudio-{ver}-Setup{tag}.exe"
        sign([setup])
        setups.append(setup)
        print(f"{setup.name}: {setup.stat().st_size / 2**20:.0f} MB")
    setup, setup_small = setups
    run([PY, "tools/notices.py"])  # (the project's own copy: the full one again)
    shutil.copy2(ffmpeg_source, OUT / ffmpeg_source.name)
    shutil.copy2(ffmpeg_libs, OUT / ffmpeg_libs.name)
    conf = subprocess.run([ffmpeg_exe, "-hide_banner", "-buildconf"], capture_output=True, text=True, check=True)
    (OUT / "ffmpeg-build-settings.txt").write_text(conf.stdout, encoding="utf-8")

    step("Software bill of materials (CycloneDX)")
    run([PY, "tools/sbom.py", OUT / f"RedactStudio-{ver}-sbom.cdx.json"])

    step("Release notes and checksums")
    today = datetime.date.today().isoformat()
    notes = f"""RedactStudio {ver}
{"=" * (13 + len(ver))}
Released {today}. {version.COPYRIGHT}

WHAT'S IN THIS RELEASE
{changelog(ver)}

INSTALL
Run {setup.name}. Choose "Install for me only" (no administrator needed) or "for all users".
"Captions and speech tools (about 1.5 GB)" is ticked; untick it to install without captions.
{setup_small.name} is the smaller download without captions.
Saved photos go to Pictures\\RedactStudio, videos to Videos\\RedactStudio; nothing is uploaded, ever.
This test build is not code-signed: Windows may show "Windows protected your PC". Click "More info", then
"Run anyway" (only for a file you got from the RedactStudio project page and whose checksum matches, see below).

CHECK THE DOWNLOAD (recommended)
SHA256SUMS.txt lists the SHA-256 checksum of every file in this release. In PowerShell, in the folder with the files:
    Get-FileHash .\\{setup.name} -Algorithm SHA256
The "Hash" it prints must be exactly the same as the line for {setup.name} in SHA256SUMS.txt.
If it is different, do not run the file: it is not the file the RedactStudio project released.

Licences: THIRD-PARTY-NOTICES.txt is shown during installation and installed next to the app.

UNINSTALL
Windows Settings > Apps > RedactStudio > Uninstall removes the app and its settings. Saved photos and videos
(Pictures\\RedactStudio, Videos\\RedactStudio) are kept unless "Also delete my saved photos and videos" is ticked
on the uninstaller's first screen (it is not ticked by default). A silent uninstall never deletes them.

{textwrap.fill(version.ffmpeg_source_note(), 116)}
In this release: {ffmpeg_source.name} (FFmpeg), {ffmpeg_libs.name} (the libraries), ffmpeg-build-settings.txt
"""
    (OUT / "RELEASE-NOTES.txt").write_text(notes, encoding="utf-8")
    sums = []
    for path in sorted(p for p in OUT.iterdir() if p.is_file() and p.name != "SHA256SUMS.txt"):
        with open(path, "rb") as f:  # (read in pieces: installers can be gigabytes)
            digest = hashlib.file_digest(f, "sha256").hexdigest().upper()
        sums.append(f"{digest}  {path.name}")
    (OUT / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8")
    print("\n".join(sums))
    print(f"\nRelease ready in {OUT}")


if __name__ == "__main__":
    main()
