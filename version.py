"""The ONE place the version and the file details live. The app, About, the builds (PyInstaller and Nuitka), the
installer and the release script all read it from here."""

VERSION = "1.3.0"
APP_NAME = "RedactStudio"
COMPANY = "The RedactStudio authors"  # (studio/brand.py AUTHORS: the same words)
COPYRIGHT = "© 2026 The RedactStudio authors"  # (studio/brand.py COPYRIGHT)
DESCRIPTION = "RedactStudio"
FFMPEG_VERSION = "9.0.2"


def ffmpeg_source_note(mac=None):
    """Where ffmpeg's source code is (GPL v3): it ships with every release, next to the installer (Windows) or the
    .dmg files (macOS). mac: None = the system this runs on. On a Mac, build/mac/release_mac.sh puts the bundled
    build's own version line in REDACTSTUDIO_FFMPEG_BUILD."""
    import os
    import sys

    if mac is None:
        mac = sys.platform == "darwin"
    if mac:
        build = os.environ.get("REDACTSTUDIO_FFMPEG_BUILD") or "a static build for Apple silicon"
        return (
            f"SOURCE CODE: ffmpeg (inside RedactStudio.app; {build}) is free software under the GNU GPL. Its "
            f"complete source code is given out with every RedactStudio release for macOS, in the same folder as the "
            f"RedactStudio .dmg files: the FFmpeg source archive, an archive with the sources of the libraries "
            f"built into it, and its build settings (ffmpeg-build-settings.txt). The GPL applies to ffmpeg only, not to "
            f"RedactStudio itself."
        )
    return (
        f"SOURCE CODE: ffmpeg.exe (FFmpeg {FFMPEG_VERSION}, the gyan.dev 'essentials' build) is free software under "
        f"the GNU GPL version 3. Its complete source code is given out with every RedactStudio release, in the same "
        f"folder as the RedactStudio installer: the FFmpeg source archive, an archive with the sources of the "
        f"libraries built into it, and its build settings (ffmpeg-build-settings.txt). The GPL applies to ffmpeg.exe only, not to RedactStudio itself."
    )


def version_tuple():
    """(1, 0, 0, 0): the four numbers Windows file properties use."""
    parts = [int(p) for p in VERSION.split(".")]
    return tuple((parts + [0, 0, 0, 0])[:4])
