import hashlib

from PIL import Image

from app.services.metadata import EXTENSIONS, IMAGE_FORMATS, FileIssue, open_source

MAX_SAMPLES = 200


def discover(settings, manifest):
    unexpected = []
    if settings.reference_paths:
        paths = settings.reference_paths
    else:
        candidates = sorted(
            p for p in settings.references_root.iterdir()
            if not p.name.startswith(".") and not p.is_symlink() and p.is_dir()
        )
        if len(candidates) != 2:
            unexpected.append("expected_two_reference_folders")
            return [], unexpected
        paths = candidates

    result = []
    for slot, root in enumerate(paths, 1):
        count = invalid = 0
        notes = []
        if not root.is_dir():
            notes.append("reference_folder_unavailable")
        else:
            try:
                for index, path in enumerate(root.iterdir()):
                    if index >= MAX_SAMPLES:
                        notes.append("reference_scan_limit")
                        break
                    if path.name.startswith("."):
                        continue
                    if manifest is not None and f"references/{root.name}/{path.name}" not in manifest:
                        invalid += 1
                        continue
                    if path.suffix.lower() not in EXTENSIONS:
                        invalid += 1
                        continue
                    try:
                        with open_source(root, path.name) as (f, _):
                            if manifest is not None:
                                digest = hashlib.file_digest(f, "sha256").hexdigest()
                                if digest != manifest[f"references/{root.name}/{path.name}"]:
                                    raise FileIssue("synthetic_file_mismatch")
                                f.seek(0)
                            with Image.open(f, formats=IMAGE_FORMATS) as image:
                                image.verify()
                        count += 1
                    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, FileIssue):
                        invalid += 1
            except OSError:
                notes.append("reference_folder_unavailable")
        if not count:
            notes.append("no_readable_reference_samples")
        result.append({"slot": slot, "label": root.name, "sample_count": count, "invalid_count": invalid, "warnings": notes})
    return result, unexpected


def confirmed_people(conn):
    return [dict(row) for row in conn.execute("SELECT slot, folder_label, display_name FROM people ORDER BY slot")]
