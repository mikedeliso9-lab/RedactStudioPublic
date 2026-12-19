"""DEVELOPMENT ONLY (uses the network; the app never does): fetch the captions pack's speech model at a fixed version,
and check every file against its SHA-256 before it is used. The same files on Windows and macOS.

  Whisper MEDIUM in CTranslate2 format (MIT): huggingface.co/Systran/faster-whisper-medium, revision 08e178d4...
  Its licence: LICENSE of github.com/openai/whisper, commit 6e3be77e...

Only the files listed below are written (no download cache, no other file). A file that is already there with the
right checksum is not fetched again. A download goes to <name>.part first and replaces nothing until its size and
checksum are right.

Run:  .venv\\Scripts\\python tools\\fetch_models.py            fetch what is missing or wrong
      .venv\\Scripts\\python tools\\fetch_models.py --check    check only, never the network (build\\release.py runs it)
Exit code 0 when every file is there with the right checksum.
"""

import hashlib
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
WHISPER_REVISION = "08e178d48790749d25932bbc082711ddcfdfbc4f"
WHISPER = f"https://huggingface.co/Systran/faster-whisper-medium/resolve/{WHISPER_REVISION}/"
WHISPER_LICENCE_COMMIT = "6e3be77e1a105e59086e3e21ff5f609fd6fa89a5"

# (file under models/, source URL, size in bytes, SHA-256)
FILES = [
    ("whisper-medium/model.bin", WHISPER + "model.bin", 1527906378,
     "9b45e1009dcc4ab601eff815b61d80e60ce3fd8c74c1a14f4a282258286b51ae"),
    ("whisper-medium/config.json", WHISPER + "config.json", 2257,
     "3622a2ddc41ec0e0fd4e68c13c6830f03b90c38d89aaad184de02c8c642cf807"),
    ("whisper-medium/tokenizer.json", WHISPER + "tokenizer.json", 2203239,
     "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab"),
    ("whisper-medium/vocabulary.txt", WHISPER + "vocabulary.txt", 459861,
     "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913"),
    ("whisper-medium/README.md", WHISPER + "README.md", 2005,
     "a30144a6232423e5e4e9e17952b5a543a506dc0cb9de02fd9d875d7ec40fef83"),
    ("whisper-medium/LICENSE", f"https://raw.githubusercontent.com/openai/whisper/{WHISPER_LICENCE_COMMIT}/LICENSE", 1063,
     "b5d65a59060e68c4ff940e1eddfa6f94b2d68fdf58ed7f4dd57721c997e35e9d"),
]  # fmt: skip
CHUNK = 1 << 20


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def is_right(path, size, digest):
    return path.is_file() and path.stat().st_size == size and sha256_of(path) == digest


def fetch(url, dest, size, digest):
    """Download to dest.part, hashing on the way; dest is replaced only when size and checksum are right."""
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    h, got = hashlib.sha256(), 0
    req = urllib.request.Request(url, headers={"User-Agent": "RedactStudio-dev-models"})
    with urllib.request.urlopen(req, timeout=120) as r, open(part, "wb") as out:
        for block in iter(lambda: r.read(CHUNK), b""):
            out.write(block)
            h.update(block)
            got += len(block)
            if size > 50 * CHUNK and got % (100 * CHUNK) < CHUNK:
                print(f"   {got * 100 // size}%", flush=True)
    if got != size or h.hexdigest() != digest:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"{dest.name}: wrong size or checksum ({got} bytes, sha256 {h.hexdigest()})")
    part.replace(dest)


def main(argv):
    check_only = "--check" in argv
    bad = []
    for name, url, size, digest in FILES:
        dest = MODELS / name
        if is_right(dest, size, digest):
            print(f"ok       {name}")
            continue
        if check_only:
            print(f"{'WRONG' if dest.exists() else 'MISSING':8} {name}")
            bad.append(name)
            continue
        print(f"fetch    {name}  ({size / 1e6:.1f} MB)", flush=True)
        try:
            fetch(url, dest, size, digest)
            print(f"ok       {name}")
        except Exception as e:
            print(f"FAILED   {name}: {e}")
            bad.append(name)
    print()
    print("ALL MODEL FILES ARE RIGHT" if not bad else f"{len(bad)} file(s) missing or wrong: " + ", ".join(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
