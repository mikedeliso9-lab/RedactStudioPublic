"""DEVELOPMENT ONLY (uses the network; the app never does): fetch the caption font families from the official Google
Fonts GitHub repository (github.com/google/fonts) with their licence files, into fonts/<family>/, and write
fonts/SOURCES.txt with the source URL and SHA-256 of every file.

Only the files listed in FILES are fetched, each one checked against its pinned SHA-256 before anything is written
(a changed file stops the run, nothing is written). The URL names the main branch; the hash is what pins the content.
Files are written under a temporary name and renamed when complete. Adding a font: add its files and hashes to FILES.

Run:  .venv\\Scripts\\python tools\\get_fonts.py
"""

import hashlib
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "fonts"
RAW = "https://raw.githubusercontent.com/google/fonts/main/"
FAMILIES = {  # folder in google/fonts -> the family name the app shows
    "ofl/montserrat": "Montserrat",
    "ofl/oswald": "Oswald",
    "ofl/bebasneue": "Bebas Neue",
    "ofl/anton": "Anton",
    "ofl/archivoblack": "Archivo Black",
    "ofl/playfairdisplay": "Playfair Display",
    "ofl/merriweather": "Merriweather",
    "apache/robotoslab": "Roboto Slab",
    "ofl/spacemono": "Space Mono",
    "ofl/jetbrainsmono": "JetBrains Mono",
    "apache/permanentmarker": "Permanent Marker",
    "ofl/caveat": "Caveat",
    "ofl/bangers": "Bangers",
    "ofl/lobster": "Lobster",
    "ofl/nunito": "Nunito",  # the app's own typeface (studio/brand.py)
}
LICENCES = {"OFL.txt", "LICENSE.txt"}
# Every file: repo path -> SHA-256 of the bytes fetched (fonts/SOURCES.txt). Checked before a file is written.
FILES: dict[str, str] = {
    "ofl/montserrat/Montserrat-Italic[wght].ttf": "51607f316bc020e59f03cbf51543eecffbea501c0b31d73e5b82927c5cca442c",
    "ofl/montserrat/Montserrat[wght].ttf": "0f7b311b2f3279e4eef9b2f968bcdbab6e28f4daeb1f049f4f278a902bcd82f7",
    "ofl/montserrat/OFL.txt": "8b7141c03fa4f8d44e6345d5d4931709290f0f67875e452e95ac1fd3a027802e",
    "ofl/oswald/OFL.txt": "0fd731a904b729a4e02eaf5e8ebd06783edd9abe400e8882760160230675b652",
    "ofl/oswald/Oswald[wght].ttf": "5b38c246e255a12f5712d640d56bcced0472466fc68983d2d0410ec0457c2817",
    "ofl/bebasneue/BebasNeue-Regular.ttf": "08e4623805102d819f58601e46e345648846075e363b2ceb23313c2d1c83ec73",
    "ofl/bebasneue/OFL.txt": "72082f6cb4d04be2ecf7cc7d9e1e7d73787f0af8a5a278a47cade70c16b78341",
    "ofl/anton/Anton-Regular.ttf": "a4ba3a92350ebb031da0cb47630ac49eb265082ca1bc0450442f4a83ab947cab",
    "ofl/anton/OFL.txt": "ee67e6ee22790b7929f1a3769ca2801d565c64b5a9096942c1adf5596de9c9e4",
    "ofl/archivoblack/ArchivoBlack-Regular.ttf": "dd9a89a019b4849f66ab75455fe7bdf931311042cbb0f0f97acc061539703180",
    "ofl/archivoblack/OFL.txt": "3173acd82f8c6159b5b1037b539fcbd4edff68e65c2ea8b9412b5a5ca97b08ff",
    "ofl/playfairdisplay/OFL.txt": "566be814f8e96e93dfa16101331557eb6b5467e9e03f627c0910fe93ca12300e",
    "ofl/playfairdisplay/PlayfairDisplay-Italic[wght].ttf": "a5e26dc5e2e77fb2803a0bf02fd4f81ee136ec8dea863ccdb0c59a263b21378b",
    "ofl/playfairdisplay/PlayfairDisplay[wght].ttf": "c40f2293766a503bc70cce9e512ef844a4ccb7cbcde792fe2ea31d191917d8d6",
    "ofl/merriweather/Merriweather-Italic[opsz,wdth,wght].ttf": "f68a8f4989258679e4fbaf50aa42400132b5373c2d9d2514ba82ef6e85947a0b",
    "ofl/merriweather/Merriweather[opsz,wdth,wght].ttf": "d0ed0e359e396af7ad05e73dffd11a3a4c326ea0d0283c56bd9361cb2cc86a96",
    "ofl/merriweather/OFL.txt": "715bd349bfa6116f99e351e1548321dcfa25b91df65502d22ca8d624557697d2",
    "apache/robotoslab/LICENSE.txt": "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
    "apache/robotoslab/RobotoSlab[wght].ttf": "786ae192477447d33c6672c3055fba7cbfe45184c9a79e77a14f15716ca05b16",
    "ofl/spacemono/OFL.txt": "8e4ee42b2553e1e01504e61cb0d46d148cd8c9e5eacaa3622a7df2d4f2955b9f",
    "ofl/spacemono/SpaceMono-Bold.ttf": "405e73d41afb7e5906efce206a326af5c956f38e255f35421c260e861e599c59",
    "ofl/spacemono/SpaceMono-BoldItalic.ttf": "cdcc95eddee312879a9728494e595f591cb159f3f276d79bc58673dec7e57138",
    "ofl/spacemono/SpaceMono-Italic.ttf": "eca264c8690a91fe837d19a6badf2d88961610c4c8aafcb196526192a9f258c5",
    "ofl/spacemono/SpaceMono-Regular.ttf": "95837e182baeeada83368f7748db28357f0a1b75c6b84ff7065b5edf933c8e18",
    "ofl/jetbrainsmono/JetBrainsMono-Italic[wght].ttf": "85ae2a5cd3f56baf1ce1c21a851322c58e3d8fbe8e8ad4a4d090a820dd7fe558",
    "ofl/jetbrainsmono/JetBrainsMono[wght].ttf": "48715a42ec242c21e9f02692891e147d022299a52e48d5e413e1a942193ffeda",
    "ofl/jetbrainsmono/OFL.txt": "b2fe5e8987594e9ffd1d2ca52a2f5d73eb8335243893c5d6254b5ad69269591d",
    "apache/permanentmarker/LICENSE.txt": "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
    "apache/permanentmarker/PermanentMarker-Regular.ttf": "28f82c8a7943cb8e9d599f8554da1d4fc75dbcf69b9885ad6c0611d20c6946c5",
    "ofl/caveat/Caveat[wght].ttf": "0bdb6b660482d31531b3945849fba5916b3ef8695da7024a9e6b9ee3c4157988",
    "ofl/caveat/OFL.txt": "1f9d81d094273d82f3898a1ee8b598a717d050ecbf5ff7bede105b704880157b",
    "ofl/bangers/Bangers-Regular.ttf": "4160a7311de9342674cce9160cde9fcbb30f48190397d86ff1b70b455af65824",
    "ofl/bangers/OFL.txt": "630dd5a307c0657b094d324e069b390edf90182fe5003639e06c02a0e5769af7",
    "ofl/lobster/Lobster-Regular.ttf": "d6568e697fd50cedc0be04d8aae4127fe95add607e7bff954ca88604be80c205",
    "ofl/lobster/OFL.txt": "88aece7d90f2bb7049719f11619a560af22af3451af141f12aa4f46bb157a99b",
    "ofl/nunito/Nunito[wght].ttf": "bb55a5ca5c2042335b3991af27c4d0705d0ef41cac6164ac737fd8f2a1e85207",
    "ofl/nunito/Nunito-Italic[wght].ttf": "b520cc871868b0acfca1beda875df7f4a44ebce914f8a89f83977fc9c09529c8",
    "ofl/nunito/OFL.txt": "580df76c95a1ec5ab878ceb25bb3d85c6a076804e9c970c8c6972aea775fdf65",
}


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "RedactStudio-dev-fonts"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data: bytes = r.read()
        return data


def write_atomic(dest: Path, data: bytes) -> None:
    """Write data to a temporary name next to dest, then rename it: dest is never left half-written."""
    tmp = dest.with_name(dest.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, dest)


def main() -> None:
    # Every family needs its licence file in the list (a font without one is not usable)
    for folder, family in FAMILIES.items():
        names = [repo_path.rsplit("/", 1)[1] for repo_path in FILES if repo_path.startswith(folder + "/")]
        if not names or not any(n in LICENCES for n in names):
            sys.exit(f"{family}: no licence file in FILES; not usable")
    # Fetch and check everything first: when one file differs, nothing is written
    fetched: dict[str, bytes] = {}
    for repo_path, pinned in FILES.items():
        data = get(RAW + urllib.parse.quote(repo_path, safe="/"))
        got = hashlib.sha256(data).hexdigest()
        if got != pinned:
            sys.exit(f"{repo_path}: SHA-256 is {got}, not the pinned {pinned}. Nothing was written.")
        fetched[repo_path] = data
    lines = ["Caption fonts, fetched from the official Google Fonts repository (development only).", ""]
    for repo_path, data in fetched.items():
        folder, name = repo_path.rsplit("/", 1)
        family = FAMILIES[folder]
        dest = FONTS / folder.split("/")[1]
        dest.mkdir(parents=True, exist_ok=True)
        write_atomic(dest / name, data)
        lines.append(f"{family}\t{repo_path}\t{len(data)} bytes\tsha256 {FILES[repo_path]}")
        print(f"{family}: {name}")
    write_atomic(FONTS / "SOURCES.txt", ("\n".join(lines) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
