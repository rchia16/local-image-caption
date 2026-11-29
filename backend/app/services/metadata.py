import io
import math
import os
import stat
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 64 * 1024 * 1024
METADATA_VERSION = 1
Image.MAX_IMAGE_PIXELS = 40_000_000
EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".heif"}
IMAGE_FORMATS = ["JPEG", "PNG"]

try:
    from pillow_heif import register_heif_opener
except ImportError:
    pass
else:
    register_heif_opener()
    IMAGE_FORMATS.append("HEIF")


class FileIssue(Exception):
    pass


@contextmanager
def open_source(root: Path, relative: str):
    path = PurePosixPath(relative)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise FileIssue("unsafe_path")
    with ExitStack() as stack:
        flags = os.O_NOFOLLOW | os.O_RDONLY
        directory = os.open(root, flags | os.O_DIRECTORY)
        stack.callback(os.close, directory)
        for part in path.parts[:-1]:
            directory = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
            stack.callback(os.close, directory)
        fd = os.open(path.name, flags | os.O_NONBLOCK, dir_fd=directory)
        f = stack.enter_context(os.fdopen(fd, "rb"))
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise FileIssue("unsafe_path")
        if info.st_size > MAX_BYTES:
            raise FileIssue("file_too_large")
        yield f, info


def _read_time(exif):
    tags = exif.get_ifd(34665)
    try:
        wall = datetime.strptime(tags.get(36867) or exif.get(36867), "%Y:%m:%d %H:%M:%S")
    except (TypeError, ValueError):
        return None, None, None
    offset = tags.get(36881) or exif.get(36881)
    try:
        if len(offset) != 6 or offset[0] not in "+-" or offset[3] != ":":
            raise ValueError
        hours, minutes = int(offset[1:3]), int(offset[4:6])
        if not (0 <= hours <= 14 and 0 <= minutes <= 59 and hours * 60 + minutes <= 840):
            raise ValueError
        delta = (hours * 60 + minutes) * (-1 if offset[0] == "-" else 1)
        instant = wall.replace(tzinfo=timezone(timedelta(minutes=delta))).astimezone(timezone.utc)
        return wall.isoformat(), instant.isoformat(), delta
    except (TypeError, ValueError, OverflowError):
        return wall.isoformat(), None, None


def _coordinate(gps, direction_tag, value_tag, directions, limit):
    try:
        direction = gps[direction_tag]
        if isinstance(direction, bytes):
            direction = direction.decode("ascii")
        degrees, minutes, seconds = map(float, gps[value_tag])
        if (
            direction not in directions or not 0 <= degrees <= limit
            or not 0 <= minutes < 60 or not 0 <= seconds < 60
        ):
            return None
        value = degrees + minutes / 60 + seconds / 3600
        if math.isfinite(value) and value <= limit:
            return value * (-1 if direction == directions[1] else 1)
    except (KeyError, TypeError, ValueError, ZeroDivisionError, OverflowError):
        pass
    return None


def extract(f: BinaryIO) -> dict:
    try:
        with Image.open(f, formats=IMAGE_FORMATS) as image:
            if image.width * image.height > Image.MAX_IMAGE_PIXELS:
                raise FileIssue("image_too_large")
            try:
                exif = image.getexif()
                local, utc, offset = _read_time(exif)
                orientation = exif.get(274)
                gps = exif.get_ifd(34853)
                lat = _coordinate(gps, 1, 2, "NS", 90)
                lon = _coordinate(gps, 3, 4, "EW", 180)
            except (OSError, SyntaxError, TypeError, ValueError, ZeroDivisionError):
                local = utc = offset = orientation = lat = lon = None
            preview = ImageOps.exif_transpose(image).convert("RGB")
            preview.thumbnail((960, 960))
            preview.info.clear()
            buf = io.BytesIO()
            preview.save(buf, format="JPEG", quality=82)
    except UnidentifiedImageError as exc:
        raise FileIssue("unreadable_image") from exc
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise FileIssue("invalid_or_oversized_image") from exc
    return {
        "local_time": local, "utc_time": utc, "offset_minutes": offset,
        "latitude": lat if lon is not None else None, "longitude": lon if lat is not None else None,
        "orientation": orientation if isinstance(orientation, int) and 1 <= orientation <= 8 else None,
        "thumbnail": buf.getvalue(), "metadata_version": METADATA_VERSION,
    }
