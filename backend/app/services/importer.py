import hashlib
import os
import time
from pathlib import Path

from app.db import new_id
from app.services.events import ReviewIssue, group_pending
from app.services.metadata import (
    EXTENSIONS,
    MAX_BYTES,
    METADATA_VERSION,
    FileIssue,
    extract,
    open_source,
)
from app.services.vision import VisionIssue, model_slot

SCAN_LIMIT = 50_000


def _db_path(relative):
    try:
        relative.encode("utf-8")
        return relative
    except UnicodeEncodeError:
        return os.fsencode(relative)


def enqueue(conn, target_photo_id=None):
    row = conn.execute("""
        SELECT id,target_photo_id FROM jobs WHERE state IN ('queued','running')
    """).fetchone()
    if row:
        if row["target_photo_id"] != target_photo_id:
            raise ReviewIssue("scan_busy")
        return row["id"]
    job_id = new_id()
    conn.execute("INSERT INTO jobs(id,state,total,target_photo_id) VALUES (?,'queued',?,?)",
                 (job_id, int(target_photo_id is not None), target_photo_id))
    return job_id


def _files(root, manifest):
    if manifest is not None:
        yield from sorted(path.removeprefix("photos/") for path in manifest if path.startswith("photos/"))
        return

    def fail(exc):
        raise exc

    for directory, subfolders, files in os.walk(root, followlinks=False, onerror=fail):
        here = Path(directory)
        subfolders[:] = sorted(
            folder for folder in subfolders
            if not folder.startswith(".") and not (here / folder).is_symlink()
        )
        for name in sorted(files):
            if not name.startswith("."):
                yield (here / name).relative_to(root).as_posix()


def _digest(f):
    digest = hashlib.sha256()
    size = 0
    while chunk := f.read(512 * 1024):
        size += len(chunk)
        if size > MAX_BYTES:
            raise FileIssue("file_too_large")
        digest.update(chunk)
    return digest.hexdigest(), size


def _index(settings, db, relative, manifest):
    if Path(relative).suffix.lower() not in EXTENSIONS:
        raise FileIssue("unsupported_format")
    with open_source(settings.photos_root, relative) as (f, info):
        digest, size = _digest(f)
        if size != info.st_size or os.fstat(f.fileno()).st_mtime_ns != info.st_mtime_ns:
            raise FileIssue("source_changed_during_scan")
        if manifest is not None and digest != manifest.get(f"photos/{relative}"):
            raise FileIssue("synthetic_file_mismatch")
        with db.connect() as conn:
            row = conn.execute("SELECT id, metadata_version FROM photos WHERE sha256=?", (digest,)).fetchone()
        photo_id = row["id"] if row else new_id()
        metadata = None
        if not row or row["metadata_version"] != METADATA_VERSION:
            f.seek(0)
            metadata = extract(f)
            if os.fstat(f.fileno()).st_mtime_ns != info.st_mtime_ns:
                raise FileIssue("source_changed_during_scan")
        with db.connect(write=True) as conn:
            if metadata:
                conn.execute("""
                    INSERT INTO photos(id,sha256,size,local_time,utc_time,offset_minutes,latitude,
                      longitude,orientation,thumbnail,metadata_version)
                    VALUES (:id,:sha256,:size,:local_time,:utc_time,:offset_minutes,:latitude,
                      :longitude,:orientation,:thumbnail,:metadata_version)
                    ON CONFLICT(sha256) DO UPDATE SET local_time=excluded.local_time,
                      utc_time=excluded.utc_time,offset_minutes=excluded.offset_minutes,
                      latitude=excluded.latitude,longitude=excluded.longitude,
                      orientation=excluded.orientation,thumbnail=excluded.thumbnail,
                      metadata_version=excluded.metadata_version
                """, metadata | {"id": photo_id, "sha256": digest, "size": size})
                if row:
                    conn.execute("DELETE FROM pair_approvals WHERE photo_id=?", (photo_id,))
            conn.execute("""
                INSERT INTO photo_sources(relative_path, photo_id) VALUES (?, ?)
                ON CONFLICT(relative_path) DO UPDATE SET photo_id=excluded.photo_id
            """, (_db_path(relative), photo_id))
    return photo_id


def _observe(settings, vision, thumbnail):
    with model_slot(settings.data_root, wait=True):
        return vision.observe(thumbnail).model_dump_json()


def _read_rescan_source(settings, sources, expected_hash, manifest):
    failure = "source_unavailable"
    for source in sources:
        relative = os.fsdecode(source)
        try:
            with open_source(settings.photos_root, relative) as (file, info):
                digest, size = _digest(file)
                if digest != expected_hash or (
                    manifest is not None and digest != manifest.get(f"photos/{relative}")
                ):
                    failure = "source_changed_use_scan"
                    continue
                file.seek(0)
                metadata = extract(file)
                if size != info.st_size or os.fstat(file.fileno()).st_mtime_ns != info.st_mtime_ns:
                    failure = "source_changed_use_scan"
                    continue
                return source, metadata
        except FileIssue as exc:
            failure = str(exc)
        except OSError:
            continue
    raise FileIssue(failure)


def _rescan_photo(settings, db, manifest, vision, job_id, photo_id):
    with db.connect() as conn:
        if conn.execute("SELECT 1 FROM job_items WHERE job_id=?", (job_id,)).fetchone():
            return
        photo = conn.execute("""
            SELECT id,sha256,local_time,utc_time,offset_minutes,latitude,longitude,orientation,
                   thumbnail,metadata_version FROM photos WHERE id=?
        """, (photo_id,)).fetchone()
        sources = [row[0] for row in conn.execute("""
            SELECT relative_path FROM photo_sources WHERE photo_id=? ORDER BY relative_path
        """, (photo_id,))]
    source, metadata = _read_rescan_source(settings, sources, photo["sha256"], manifest)
    code = None
    try:
        vision.ready()
        payload = _observe(settings, vision, metadata["thumbnail"])
    except VisionIssue as exc:
        code = str(exc)
    with db.connect(write=True) as conn:
        changed = any(photo[key] != value for key, value in metadata.items())
        if changed:
            conn.execute("""
                UPDATE photos SET local_time=:local_time,utc_time=:utc_time,
                    offset_minutes=:offset_minutes,latitude=:latitude,longitude=:longitude,
                    orientation=:orientation,thumbnail=:thumbnail,metadata_version=:metadata_version
                WHERE id=:id
            """, metadata | {"id": photo_id})
            conn.execute("DELETE FROM pair_approvals WHERE photo_id=?", (photo_id,))
        if not code:
            conn.execute("""
                INSERT INTO observations(photo_id,version,status,payload,error_code) VALUES (?,?,'ok',?,NULL)
                ON CONFLICT(photo_id) DO UPDATE SET version=excluded.version,status='ok',
                    payload=excluded.payload,error_code=NULL
            """, (photo_id, f"{vision.version}:preview-{METADATA_VERSION}", payload))
        if changed or not code:
            conn.execute("""
                UPDATE events SET revision=revision+1 WHERE id=(SELECT event_id FROM photos WHERE id=?)
            """, (photo_id,))
        conn.execute("""
            INSERT INTO job_items(job_id,relative_path,status,error_code,photo_id) VALUES (?,?,?,?,?)
        """, (job_id, source, "error" if code else "ok", code, photo_id))


def _process(settings, db, manifest, vision, job_id):
    with db.connect() as conn:
        done = {os.fsdecode(row[0]) for row in conn.execute(
            "SELECT relative_path FROM job_items WHERE job_id=?", (job_id,),
        )}
    listing = []
    for relative in _files(settings.photos_root, manifest):
        if len(listing) >= SCAN_LIMIT:
            raise FileIssue("scan_limit")
        listing.append(relative)
    with db.connect(write=True) as conn:
        conn.execute("UPDATE jobs SET total=? WHERE id=?", (len(set(listing) | done), job_id))

    readiness_error = None
    readiness_checked = False
    attempted = {}
    observation_version = f"{vision.version}:preview-{METADATA_VERSION}"
    for relative in listing:
        if relative in done:
            continue
        code = None
        photo_id = None
        try:
            photo_id = _index(settings, db, relative, manifest)
            if photo_id in attempted:
                code = attempted[photo_id]
            else:
                with db.connect() as conn:
                    observation = conn.execute(
                        "SELECT version,status,error_code FROM observations WHERE photo_id=?", (photo_id,),
                    ).fetchone()
                    thumbnail = conn.execute("SELECT thumbnail FROM photos WHERE id=?", (photo_id,)).fetchone()[0]
                    attempted_already = conn.execute("""
                        SELECT 1 FROM job_items j JOIN photo_sources s ON s.relative_path=j.relative_path
                        WHERE j.job_id=? AND s.photo_id=? LIMIT 1
                    """, (job_id, photo_id)).fetchone()
                if observation and observation["version"] == observation_version and observation["status"] == "ok":
                    code = None
                elif attempted_already and observation and observation["version"] == observation_version:
                    code = observation["error_code"]
                else:
                    payload = None
                    try:
                        if not readiness_checked:
                            readiness_checked = True
                            try:
                                vision.ready()
                            except VisionIssue as exc:
                                readiness_error = str(exc)
                        if readiness_error:
                            raise VisionIssue(readiness_error)
                        payload = _observe(settings, vision, thumbnail)
                    except VisionIssue as exc:
                        code = str(exc)
                    with db.connect(write=True) as conn:
                        conn.execute("""
                            INSERT INTO observations(photo_id,version,status,payload,error_code)
                            VALUES (?,?,?,?,?) ON CONFLICT(photo_id) DO UPDATE SET version=excluded.version,
                            status=excluded.status,payload=excluded.payload,error_code=excluded.error_code
                        """, (photo_id, observation_version, "error" if code else "ok", payload, code))
                        conn.execute("""
                            UPDATE events SET revision=revision+1
                            WHERE id=(SELECT event_id FROM photos WHERE id=?)
                        """, (photo_id,))
                attempted[photo_id] = code
        except FileIssue as exc:
            code = str(exc)
        except OSError:
            code = "source_unavailable"
        with db.connect(write=True) as conn:
            conn.execute(
                "INSERT INTO job_items(job_id,relative_path,status,error_code,photo_id) VALUES (?,?,?,?,?)",
                (job_id, _db_path(relative), "error" if code else "ok", code, photo_id),
            )

    while True:
        with db.connect(write=True) as conn:
            if not group_pending(conn, settings):
                break


def run_next(settings, db, manifest, vision):
    with db.connect(write=True) as conn:
        row = conn.execute("""
            SELECT id,target_photo_id FROM jobs WHERE state IN ('queued','running') ORDER BY created_at,id LIMIT 1
        """).fetchone()
        if not row:
            return False
        job_id = row["id"]
        conn.execute("UPDATE jobs SET state='running' WHERE id=?", (job_id,))
    try:
        if row["target_photo_id"]:
            _rescan_photo(settings, db, manifest, vision, job_id, row["target_photo_id"])
        else:
            _process(settings, db, manifest, vision, job_id)
    except (FileIssue, OSError) as exc:
        state, code = "failed", str(exc) if isinstance(exc, FileIssue) else "scan_unavailable"
    else:
        state, code = "complete", None
    with db.connect(write=True) as conn:
        conn.execute("UPDATE jobs SET state=?,error_code=? WHERE id=?", (state, code, job_id))
    return True


def work_forever(settings, db, manifest, vision):
    while True:
        if not run_next(settings, db, manifest, vision):
            time.sleep(0.5)
