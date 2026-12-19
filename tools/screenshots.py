"""Design review: every screen and state (tools/shoot.py "all") at 100%, 150% and 200% screen scaling, with synthetic
media, plus one contact sheet per scale. Developer mode only (screen-capture protection is off for these runs).

Run:  .venv\\Scripts\\python tools\\screenshots.py [out folder, default design-review]
Writes  <out>/<scale>/<name>.png  and  <out>/contact_<scale>.png
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
SCALES = ("1", "1.5", "2")


def media_folder():
    import make_test_media

    folder = Path(tempfile.mkdtemp(prefix="rs_review_media_"))
    make_test_media.make(folder)
    return folder


def contact_sheet(shots, out, columns=4, tile_w=640):
    tiles = []
    for path in shots:
        img = cv2.imread(str(path))
        if img is None:
            continue
        h, w = img.shape[:2]
        th = round(h * tile_w / w)
        small = cv2.resize(img, (tile_w, th), interpolation=cv2.INTER_AREA)
        label = np.zeros((34, tile_w, 3), np.uint8)
        cv2.putText(label, path.stem, (10, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (221, 240, 255), 1, cv2.LINE_AA)
        tiles.append(np.vstack([label, small]))
    if not tiles:
        return
    height = max(t.shape[0] for t in tiles)
    tiles = [np.vstack([t, np.zeros((height - t.shape[0], tile_w, 3), np.uint8)]) for t in tiles]
    while len(tiles) % columns:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[i : i + columns]) for i in range(0, len(tiles), columns)]
    cv2.imwrite(str(out), np.vstack(rows))


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "design-review"
    media = media_folder()
    for scale in SCALES:
        folder = out / f"scale_{scale.replace('.', '_')}"
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("*.png"):
            old.unlink()
        env = dict(os.environ, QT_SCALE_FACTOR=scale, REDACTSTUDIO_TUTORIAL="1", REDACTSTUDIO_ANIMATIONS="0",
                   REDACTSTUDIO_DATA=str(Path(tempfile.mkdtemp(prefix="rs_review_data_"))))  # fmt: skip
        # Qt's offscreen platform as a 1920 x 1080 screen: pictures don't depend on the real display (with the
        # display off or the screen locked Windows draws nothing, and timers / animations stop). The config path
        # must be relative: a drive letter's colon would end the platform argument.
        config = out / "_offscreen.json"
        config.write_text(
            '{"screens": [{"name": "Review", "x": 0, "y": 0, "width": 1920, "height": 1080, "logicalDpi": 96, '
            '"logicalBaseDpi": 96, "dpr": 1.0}]}'
        )
        env["QT_QPA_PLATFORM"] = "offscreen:configfile=" + os.path.relpath(config, ROOT).replace(os.sep, "/")
        subprocess.run([sys.executable, str(ROOT / "tools" / "shoot.py"), "all", str(folder), str(media)], env=env,
                       check=False, timeout=600, cwd=ROOT)  # fmt: skip
        shots = sorted(folder.glob("a*.png"))
        contact_sheet(shots, out / f"contact_{scale.replace('.', '_')}.png")
        print(f"scale {scale}: {len(shots)} screenshots, contact sheet contact_{scale.replace('.', '_')}.png")


if __name__ == "__main__":
    main()
