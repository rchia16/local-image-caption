import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw
from PIL.TiffImagePlugin import IFDRational

from app.config import REPO, Settings

MARKER = "synthetic-files-v1.json"


def initialise(root: Path):
    root = root.resolve()
    if root.is_relative_to(REPO) or REPO.is_relative_to(root):
        raise ValueError("Choose a directory outside the repository")
    root.mkdir(mode=0o700)
    files = {
        "photos/scene-1.jpg": "2025:02:14 12:00:00",
        "photos/scene-2.jpg": "2025:02:14 12:12:00",
        "photos/scene-3.jpg": "2025:02:21 12:00:00",
        "photos/undated.png": None,
        "references/Example A/sample.jpg": None,
        "references/Example B/sample.jpg": None,
    }
    manifest = {}
    for index, (relative, captured) in enumerate(files.items()):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        image = Image.new("RGB", (640, 420), ("#174853", "#235663", "#364556")[index % 3])
        draw = ImageDraw.Draw(image)
        draw.rectangle((100, 248, 540, 275), fill="#ffcc88")
        draw.ellipse((160 + 8 * index, 117, 240 + 8 * index, 197), fill="#6dcabd")
        draw.ellipse((350, 117, 430, 197), fill="#d5e198")
        draw.text((22, 22), f"SYNTHETIC SCENE {index + 1}", fill="white")
        exif = Image.Exif()
        if captured:
            exif[34665] = {36867: captured, 36881: "+11:00"}
            exif[34853] = {
                1: "N", 2: tuple(IFDRational(v) for v in (0, 30, 0)),
                3: "E", 4: tuple(IFDRational(v) for v in (0, 30, 0)),
            }
        if index == 1:
            exif[274] = 6
        image.save(path, exif=exif)
        manifest[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    (root / MARKER).write_text(json.dumps(manifest), encoding="utf-8")


def manifest_for(settings: Settings) -> dict[str, str] | None:
    if settings.mode != "synthetic":
        return None
    root = settings.photos_root.parent
    marker = root / MARKER
    if (
        settings.photos_root != root / "photos" or settings.references_root != root / "references"
        or settings.data_root != root / "state" or settings.reference_paths
        or marker.is_symlink() or not marker.is_file() or marker.stat().st_size > 32_768
    ):
        raise ValueError("Synthetic mode requires generated fixture roots")
    records = json.loads(marker.read_text(encoding="utf-8"))
    if not isinstance(records, dict) or any(
        not isinstance(value, str) or len(value) != 64 for value in records.values()
    ):
        raise ValueError("Invalid synthetic manifest")
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    initialise(parser.parse_args().root)
