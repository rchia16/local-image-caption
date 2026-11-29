import json
from datetime import datetime, timedelta
from math import asin, cos, radians, sin, sqrt

from app.config import Settings
from app.db import new_id
from app.schemas import MovePhotos

FIELDS = ("place", "activity")
EVENT_LIMIT = 500


class ReviewIssue(Exception):
    def __init__(self, code: str, status: int = 409):
        self.code = code
        self.status = status


def _observation(photo) -> dict:
    return json.loads(photo["payload"]) if photo["payload"] else {}


def _distance(first, second):
    coords = [row[key] for row in (first, second) for key in ("latitude", "longitude")]
    if None in coords:
        return None
    lat_a, lon_a, lat_b, lon_b = map(radians, coords)
    a = sin((lat_b - lat_a) / 2) ** 2 + cos(lat_a) * cos(lat_b) * sin((lon_b - lon_a) / 2) ** 2
    return 12_742_000 * asin(sqrt(min(1.0, a)))


def _venue(photo):
    observation = _observation(photo)
    value = observation.get("specific_location_suggestion")
    candidate = _normalised(value)
    clues = observation.get("visible_signage", []) + observation.get("visible_landmarks", [])
    if candidate and any(candidate in _normalised(clue) for clue in clues):
        return value
    return None


def _normalised(text):
    return text.strip().casefold() if text else None


def _compatible(photo, peer, settings):
    local = datetime.fromisoformat(photo["local_time"])
    peer_local = datetime.fromisoformat(peer["local_time"])
    if local.date() != peer_local.date():
        return False
    bound = timedelta(minutes=settings.event_gap_minutes)
    if abs(local - peer_local) > bound:
        return False
    if photo["utc_time"] and peer["utc_time"]:
        if abs(datetime.fromisoformat(photo["utc_time"]) - datetime.fromisoformat(peer["utc_time"])) > bound:
            return False
    distance = _distance(photo, peer)
    if distance is not None and distance > settings.event_radius_metres:
        return False
    first, second = _normalised(_venue(photo)), _normalised(_venue(peer))
    return not (first and second and first != second)


def _create(conn, manual=False):
    event_id = new_id()
    conn.execute("INSERT INTO events(id, manual) VALUES (?, ?)", (event_id, manual))
    conn.executemany(
        "INSERT INTO questions(id, event_id, field, status) VALUES (?,?,?,'open')",
        [(new_id(), event_id, field) for field in FIELDS],
    )
    return event_id


def group_pending(conn, settings: Settings, limit=128):
    pending = conn.execute("""
        SELECT p.id,p.local_time,p.utc_time,p.latitude,p.longitude,o.payload
        FROM photos p LEFT JOIN observations o ON o.photo_id=p.id
        WHERE p.event_id IS NULL ORDER BY p.local_time IS NULL, p.local_time, p.id LIMIT ?
    """, (limit,)).fetchall()
    for photo in pending:
        event_id = None
        if photo["local_time"]:
            day = photo["local_time"][:10]
            lower, upper = day + "T00:00:00", day + "T23:59:59"
            candidates = conn.execute("""
                SELECT e.id, MIN(ABS(julianday(p.local_time)-julianday(?))) AS distance
                FROM events e JOIN photos p ON p.event_id=e.id
                WHERE e.manual=0 AND p.local_time BETWEEN ? AND ?
                AND NOT EXISTS (SELECT 1 FROM context_values c WHERE c.event_id=e.id)
                AND NOT EXISTS (SELECT 1 FROM person_tags t JOIN photos tagged
                    ON tagged.id=t.photo_id WHERE tagged.event_id=e.id)
                AND NOT EXISTS (SELECT 1 FROM captions c JOIN photos edited
                    ON edited.id=c.photo_id WHERE edited.event_id=e.id)
                GROUP BY e.id ORDER BY distance, e.id
            """, (photo["local_time"], lower, upper)).fetchall()
            for candidate in candidates:
                peers = conn.execute("""
                    SELECT p.local_time,p.utc_time,p.latitude,p.longitude,o.payload
                    FROM photos p LEFT JOIN observations o ON o.photo_id=p.id
                    WHERE p.event_id=? LIMIT ?
                """, (candidate["id"], EVENT_LIMIT)).fetchall()
                if len(peers) < EVENT_LIMIT and all(_compatible(photo, peer, settings) for peer in peers):
                    event_id = candidate["id"]
                    break
        event_id = event_id or _create(conn)
        conn.execute("UPDATE photos SET event_id=? WHERE id=?", (event_id, photo["id"]))
        conn.execute("UPDATE events SET revision=revision+1 WHERE id=?", (event_id,))
    return len(pending)


def check_revision(conn, event_id, expected):
    row = conn.execute("SELECT revision FROM events WHERE id=?", (event_id,)).fetchone()
    if not row:
        raise ReviewIssue("event_not_found", 404)
    if row["revision"] != expected:
        raise ReviewIssue("stale_revision")


def edit_context(conn, event_id, field, value, status, revision, actor):
    source = "user_confirmed" if status == "confirmed" else "unknown"
    old = conn.execute("""
        SELECT value FROM context_values WHERE event_id=? AND field=? AND status='confirmed'
    """, (event_id, field)).fetchone()
    if (old[0] if old else None) != (value if status == "confirmed" else None):
        conn.execute("DELETE FROM pair_approvals WHERE photo_id IN (SELECT id FROM photos WHERE event_id=?)",
                     (event_id,))
    conn.execute("""
        INSERT INTO context_values(event_id, field, value, source, status, revision)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(event_id,field) DO UPDATE SET value=excluded.value, source=excluded.source,
            status=excluded.status, revision=excluded.revision
    """, (event_id, field, value, source, status, revision))
    conn.execute("""
        INSERT INTO context_audit(event_id,field,value,source,status,revision,actor) VALUES (?,?,?,?,?,?,?)
    """, (event_id, field, value, source, status, revision, actor))
    if field in FIELDS:
        question_status = {"confirmed": "answered", "unknown": "skipped", "reopened": "open"}[status]
        conn.execute(
            "UPDATE questions SET status=? WHERE event_id=? AND field=?",
            (question_status, event_id, field),
        )


def move(conn, body: MovePhotos, actor: str):
    check_revision(conn, body.source_id, body.source_revision)
    if body.source_id == body.target_id or (body.target_id is None) != (body.target_revision is None):
        raise ReviewIssue("invalid_move", 422)
    wanted = set(body.photo_ids)
    owned = {row["id"] for row in conn.execute("SELECT id FROM photos WHERE event_id=?", (body.source_id,))}
    if not wanted <= owned:
        raise ReviewIssue("stale_membership")
    target = body.target_id
    if target:
        check_revision(conn, target, body.target_revision)
        target_count = conn.execute("SELECT COUNT(*) FROM photos WHERE event_id=?", (target,)).fetchone()[0]
        if target_count + len(wanted) > EVENT_LIMIT:
            raise ReviewIssue("event_size_limit", 422)
        if wanted == owned:
            existing = {row["field"]: row for row in read_context(conn, target)}
            for entry in read_context(conn, body.source_id):
                if entry["status"] == "reopened":
                    continue
                field = entry["field"]
                old = existing.get(field)
                if old and old["status"] != "reopened":
                    if (old["status"], old["value"]) != (entry["status"], entry["value"]):
                        raise ReviewIssue("context_conflict")
                else:
                    edit_context(
                        conn, target, field, entry["value"], entry["status"],
                        body.target_revision + 1, actor,
                    )
    elif wanted == owned:
        raise ReviewIssue("split_requires_remaining_photo", 422)
    else:
        target = _create(conn, manual=True)
    conn.executemany("UPDATE photos SET event_id=? WHERE id=?", [(target, photo_id) for photo_id in wanted])
    conn.executemany("DELETE FROM pair_approvals WHERE photo_id=?", [(photo_id,) for photo_id in wanted])
    conn.execute(
        "UPDATE events SET revision=revision+1, manual=1 WHERE id IN (?,?)",
        (body.source_id, target),
    )
    return target


def read_context(conn, event_id):
    return [
        dict(row) for row in conn.execute(
            "SELECT field, value, source, status, revision FROM context_values WHERE event_id=? ORDER BY field",
            (event_id,),
        )
    ]


def timeline(conn, offset, limit):
    return [dict(row) for row in conn.execute("""
        SELECT e.id,e.revision,e.manual,MIN(COALESCE(p.manual_capture_date,p.local_time)) AS date,
               COUNT(p.id) AS count,
               (SELECT COUNT(*) FROM questions q WHERE q.event_id=e.id AND q.status='open') AS open_questions,
               MIN(p.id) AS thumbnail_id
        FROM events e JOIN photos p ON p.event_id=e.id
        GROUP BY e.id ORDER BY date IS NULL, date, e.id LIMIT ? OFFSET ?
    """, (limit, offset))]


def caption_neighbours(conn, photo_id):
    row = conn.execute("""
        WITH event_dates AS (
            SELECT event_id,MIN(COALESCE(manual_capture_date,local_time)) AS event_date
            FROM photos WHERE event_id IS NOT NULL GROUP BY event_id
        ),
        ordered AS (
            SELECT p.id,
                LAG(p.id) OVER caption_order AS previous_id,
                LAG(p.event_id) OVER caption_order AS previous_event,
                LEAD(p.id) OVER caption_order AS next_id,
                LEAD(p.event_id) OVER caption_order AS next_event
            FROM photos p JOIN event_dates d ON d.event_id=p.event_id
            WINDOW caption_order AS (
                ORDER BY d.event_date NULLS LAST,p.event_id,
                    COALESCE(p.manual_capture_date,substr(p.local_time,1,10)) NULLS LAST,
                    p.local_time NULLS LAST,p.id
            )
        )
        SELECT previous_id,previous_event,next_id,next_event FROM ordered WHERE id=?
    """, (photo_id,)).fetchone()
    if not row:
        raise ReviewIssue("photo_not_found", 404)
    return {
        direction: (
            {"photo_id": row[f"{direction}_id"], "event_id": row[f"{direction}_event"]}
            if row[f"{direction}_id"] else None
        )
        for direction in ("previous", "next")
    }
