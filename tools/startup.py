"""Measure start-up: launches the app N times (developer mode, its own data folder) and reports, from the moment it
was launched: the splash shown, the main window shown, and ready (window + face model loaded).

Run:  python tools/startup.py <app.exe or main.py> [times]
"""

import atexit
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

target = Path(sys.argv[1])
times = int(sys.argv[2]) if len(sys.argv) > 2 else 5
# This run's folder (timings, app data): removed when the script ends
work = Path(tempfile.mkdtemp(prefix="rs_startup_"))
atexit.register(shutil.rmtree, work, ignore_errors=True)
rows = []
for n in range(times):
    out = work / f"t{n}.json"
    env = dict(os.environ, REDACTSTUDIO_DEV="1", REDACTSTUDIO_DATA=str(work / "data"), REDACTSTUDIO_TIMING=str(out))
    cmd = [str(target)] if target.suffix.lower() == ".exe" else [sys.executable, str(target)]
    start = time.time()
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        proc.wait(timeout=60)
    except subprocess.TimeoutExpired:
        proc.kill()
    if not out.exists():
        print("run", n, "gave no timing")
        continue
    mark = json.loads(out.read_text())
    row = {k: mark[k] - start for k in ("splash", "window", "ready") if k in mark}
    rows.append(row)
    print(f"run {n + 1}: " + ", ".join(f"{k} {v:.2f} s" for k, v in row.items()))
    time.sleep(1.0)
for k in ("splash", "window", "ready"):
    vals = [r[k] for r in rows if k in r]
    if vals:
        print(f"{k}: first {vals[0]:.2f} s, median {statistics.median(vals):.2f} s, best {min(vals):.2f} s")
