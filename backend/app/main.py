import json
import os
import sys
from collections import Counter
from uuid import uuid4

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware

from app.auth import protect
from app.config import Settings, settings_from_env
from app.db import Database
from app.schemas import (
    Answer,
    CaptionEdit,
    ContextPatch,
    Empty,
    MovePhotos,
    Names,
    OpaqueID,
    Tags,
)
from app.services import captions, events, people, questions
from app.services.events import ReviewIssue
from app.services.importer import enqueue
from app.synthetic import manifest_for

MESSAGES = {
    "not_authorised": "This account cannot access the private review.",
    "origin_denied": "This browser origin is not permitted.",
    "host_denied": "This host is not configured for the service.",
    "write_origin_required": "Use the authorised review interface to save changes.",
    "invalid_request": "Check the submitted fields and try again.",
    "stale_revision": "This event changed. Reload it before saving.",
    "context_conflict": "The events have conflicting saved answers. Resolve the answers before merging.",
    "worker_error": "The service could not finish this request.",
    "invalid_answer": "Enter an answer, or choose Skip / Not sure.",
    "references_changed": "The two reference folders could not be confirmed.",
    "names_not_confirmed": "Confirm the two display names before tagging photos.",
    "split_requires_remaining_photo": "Leave at least one photo in the original event.",
    "event_size_limit": "The destination event would contain more than 500 photos.",
}


def error(status: int, code: str):
    return JSONResponse(
        {"code": code, "message": MESSAGES.get(code, "The request could not be completed."),
         "request_id": uuid4().hex},
        status_code=status,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                 "Referrer-Policy": "no-referrer"},
    )


async def sanitise_errors(request, call_next):
    try:
        return await call_next(request)
    except Exception:
        return error(500, "worker_error")


def create_app(settings: Settings) -> FastAPI:
    manifest = manifest_for(settings)
    db = Database(settings.data_root)
    db.migrate()
    app = FastAPI(
        title="Partner Evidence Builder", version="0.1.0", openapi_url="/api/v1/openapi.json",
        docs_url=None, redoc_url=None,
        middleware=[Middleware(BaseHTTPMiddleware, dispatch=sanitise_errors)],
    )
    protect(app, settings, error)

    @app.exception_handler(ReviewIssue)
    async def review_handler(_request: Request, exc: ReviewIssue):
        return error(exc.status, exc.code)

    @app.exception_handler(RequestValidationError)
    async def validate_handler(_request: Request, _exc: RequestValidationError):
        return error(422, "invalid_request")

    @app.exception_handler(HTTPException)
    async def http_handler(_request: Request, exc: HTTPException):
        return error(exc.status_code, "not_found" if exc.status_code == 404 else "invalid_request")

    @app.get("/api/v1/health")
    def health():
        return {"status": "ok", "synthetic": manifest is not None}

    @app.get("/api/v1/setup")
    def setup():
        references, warnings = people.discover(settings, manifest)
        with db.connect() as conn:
            current = people.confirmed_people(conn)
        return {"references": references, "warnings": warnings, "people": current}

    @app.patch("/api/v1/setup")
    def confirm_names(body: Names):
        references, _ = people.discover(settings, manifest)
        if len(references) != 2 or body.names[0].casefold() == body.names[1].casefold():
            raise ReviewIssue("references_changed", 422)
        with db.connect(write=True) as conn:
            old = {row["slot"]: row for row in people.confirmed_people(conn)}
            if any(
                ref["slot"] in old and old[ref["slot"]]["folder_label"] != ref["label"]
                for ref in references
            ):
                raise ReviewIssue("references_changed")
            conn.executemany("""
                INSERT INTO people(slot,folder_label,display_name) VALUES (?,?,?)
                ON CONFLICT(slot) DO UPDATE SET display_name=excluded.display_name
            """, [(ref["slot"], ref["label"], name) for ref, name in zip(references, body.names, strict=True)])
            for ref, name in zip(references, body.names, strict=True):
                if ref["slot"] in old and old[ref["slot"]]["display_name"] != name:
                    conn.execute("""
                        UPDATE events SET revision=revision+1 WHERE id IN (
                            SELECT p.event_id FROM photos p JOIN person_tags t ON t.photo_id=p.id
                            WHERE t.slot=? AND t.status='confirmed'
                        )
                    """, (ref["slot"],))
            return {"people": people.confirmed_people(conn)}

    @app.post("/api/v1/jobs/scan", status_code=202)
    @app.post("/api/v1/jobs/process", status_code=202)
    def scan(_body: Empty):
        with db.connect(write=True) as conn:
            return {"id": enqueue(conn)}

    def job(conn, job_id):
        row = conn.execute("SELECT id,state,total,error_code FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise ReviewIssue("job_not_found", 404)
        items = list(conn.execute("""
            SELECT status,error_code,COUNT(*) AS count FROM job_items WHERE job_id=? GROUP BY status,error_code
        """, (job_id,)))
        errors = Counter({item["error_code"]: item["count"] for item in items if item["error_code"]})
        recent = conn.execute("""
            SELECT p.id AS photo_id, p.local_time, j.error_code,
                   CASE WHEN j.status='ok' THEN o.payload END AS payload
            FROM job_items j JOIN photos p ON p.id=j.photo_id
            LEFT JOIN observations o ON o.photo_id=p.id
            WHERE j.job_id=? AND j.photo_id IS NOT NULL
            ORDER BY j.rowid DESC LIMIT 6
        """, (job_id,))
        outputs = {}
        for item in recent:
            if item["photo_id"] in outputs:
                continue
            entry = dict(item)
            payload = entry.pop("payload")
            entry["observation"] = json.loads(payload) if payload else None
            outputs[item["photo_id"]] = entry
        return dict(row) | {
            "processed": sum(item["count"] for item in items),
            "errors": dict(errors), "recent_outputs": list(outputs.values()),
        }

    @app.get("/api/v1/jobs/latest")
    def latest_job():
        with db.connect() as conn:
            row = conn.execute("SELECT id FROM jobs ORDER BY rowid DESC LIMIT 1").fetchone()
            return job(conn, row["id"]) if row else None

    @app.get("/api/v1/jobs/{job_id}")
    def job_status(job_id: OpaqueID):
        with db.connect() as conn:
            return job(conn, job_id)

    @app.get("/api/v1/jobs/{job_id}/errors")
    def job_errors(job_id: OpaqueID, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)):
        with db.connect() as conn:
            if not conn.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone():
                raise ReviewIssue("job_not_found", 404)
            rows = conn.execute("""
                SELECT relative_path,error_code FROM job_items
                WHERE job_id=? AND status='error' ORDER BY relative_path LIMIT ? OFFSET ?
            """, (job_id, limit + 1, offset)).fetchall()
        items = [{
            "path": os.fsdecode(row["relative_path"]).encode("utf-8", "replace").decode("utf-8"),
            "code": row["error_code"],
        } for row in rows[:limit]]
        return {"items": items, "next_offset": offset + limit if len(rows) > limit else None}

    @app.get("/api/v1/events")
    def list_events(offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100)):
        with db.connect() as conn:
            result = events.timeline(conn, offset, limit + 1)
            return {"items": result[:limit], "next_offset": offset + limit if len(result) > limit else None}

    @app.get("/api/v1/events/{event_id}")
    def event_detail(event_id: OpaqueID):
        with db.connect() as conn:
            event = conn.execute("SELECT id,revision,manual FROM events WHERE id=?", (event_id,)).fetchone()
            if not event:
                raise ReviewIssue("event_not_found", 404)
            photos = conn.execute("""
                SELECT p.id,p.local_time,p.utc_time,p.offset_minutes,p.latitude,p.longitude,p.orientation,p.size,
                       o.payload,o.status AS observation_status,o.error_code,c.edited_text
                FROM photos p LEFT JOIN observations o ON o.photo_id=p.id
                LEFT JOIN captions c ON c.photo_id=p.id WHERE p.event_id=?
                ORDER BY p.local_time IS NULL,p.local_time,p.id
            """, (event_id,)).fetchall()
            context = events.read_context(conn, event_id)
            tags = {}
            for row in conn.execute("""
                SELECT t.photo_id,t.slot,t.status,n.display_name FROM person_tags t
                JOIN photos p ON p.id=t.photo_id JOIN people n ON n.slot=t.slot WHERE p.event_id=?
                ORDER BY t.slot
            """, (event_id,)):
                tags.setdefault(row["photo_id"], []).append(dict(row))
            result = []
            for row in photos:
                entry = dict(row)
                image_tags = tags.get(row["id"], [])
                entry["tags"] = image_tags
                entry["observation"] = json.loads(entry.pop("payload")) if row["payload"] else None
                entry.pop("payload", None)
                entry["caption"] = entry.pop("edited_text")
                entry["draft"] = captions.draft(
                    context, [tag["display_name"] for tag in image_tags if tag["status"] == "confirmed"],
                )
                result.append(entry)
            return dict(event) | {
                "photos": result, "context": context,
                "questions": questions.questions_for(conn, event_id, photos, context, settings.event_radius_metres),
            }

    @app.get("/api/v1/questions")
    def review_queue(limit: int = Query(30, ge=1, le=100)):
        with db.connect() as conn:
            return {"items": [dict(row) for row in conn.execute("""
                SELECT q.id,q.event_id,q.field FROM questions q JOIN events e ON e.id=q.event_id
                WHERE q.status='open' AND EXISTS (SELECT 1 FROM photos p WHERE p.event_id=e.id)
                ORDER BY (SELECT MIN(p.local_time) FROM photos p WHERE p.event_id=e.id) NULLS LAST,
                         q.event_id, q.field DESC LIMIT ?
            """, (limit,))]}

    @app.post("/api/v1/questions/{question_id}/answer")
    def answer(question_id: OpaqueID, body: Answer, request: Request):
        if (body.action == "confirm") != (body.value is not None):
            raise ReviewIssue("invalid_answer", 422)
        with db.connect(write=True) as conn:
            row = conn.execute("SELECT event_id,field FROM questions WHERE id=?", (question_id,)).fetchone()
            if not row:
                raise ReviewIssue("question_not_found", 404)
            event_id = row["event_id"]
            events.check_revision(conn, event_id, body.revision)
            revision = body.revision + 1
            status = {"confirm": "confirmed", "skip": "unknown", "reopen": "reopened"}[body.action]
            events.edit_context(conn, event_id, row["field"], body.value, status, revision, request.state.actor)
            conn.execute("UPDATE events SET revision=? WHERE id=?", (revision,event_id))
            return {"id": event_id, "revision": revision}

    @app.patch("/api/v1/events/{event_id}/context")
    def patch_context(event_id: OpaqueID, body: ContextPatch, request: Request):
        with db.connect(write=True) as conn:
            events.check_revision(conn, event_id, body.revision)
            revision = body.revision + 1
            for field, value in body.values.items():
                events.edit_context(conn, event_id, field, value, "confirmed" if value else "unknown", revision, request.state.actor)
            conn.execute("UPDATE events SET revision=? WHERE id=?", (revision,event_id))
            return {"id": event_id, "revision": revision}

    @app.post("/api/v1/events/move")
    def move(body: MovePhotos, request: Request):
        with db.connect(write=True) as conn:
            return {"id": events.move(conn, body, request.state.actor)}

    def photo_event(conn, photo_id):
        row = conn.execute("SELECT event_id FROM photos WHERE id=?", (photo_id,)).fetchone()
        if not row or row["event_id"] is None:
            raise ReviewIssue("photo_not_found", 404)
        return row["event_id"]

    @app.patch("/api/v1/photos/{photo_id}/tags")
    def tag_photo(photo_id: OpaqueID, body: Tags):
        with db.connect(write=True) as conn:
            event_id = photo_event(conn, photo_id)
            events.check_revision(conn, event_id, body.revision)
            if len(people.confirmed_people(conn)) != 2:
                raise ReviewIssue("names_not_confirmed", 422)
            conn.executemany("""
                INSERT INTO person_tags(photo_id,slot,status) VALUES (?,?,?)
                ON CONFLICT(photo_id,slot) DO UPDATE SET status=excluded.status
            """, [(photo_id, int(slot), status) for slot, status in body.slots.items()])
            conn.execute("UPDATE events SET revision=revision+1 WHERE id=?", (event_id,))
            return {"id": event_id, "revision": body.revision + 1}

    @app.patch("/api/v1/photos/{photo_id}/caption")
    def edit_caption(photo_id: OpaqueID, body: CaptionEdit):
        with db.connect(write=True) as conn:
            event_id = photo_event(conn, photo_id)
            events.check_revision(conn, event_id, body.revision)
            if body.text is None:
                conn.execute("DELETE FROM captions WHERE photo_id=?", (photo_id,))
            else:
                conn.execute("""
                    INSERT INTO captions(photo_id,edited_text) VALUES (?,?)
                    ON CONFLICT(photo_id) DO UPDATE SET edited_text=excluded.edited_text
                """, (photo_id, body.text))
            conn.execute("UPDATE events SET revision=revision+1 WHERE id=?", (event_id,))
            return {"id": event_id, "revision": body.revision + 1}

    @app.get("/api/v1/photos/{photo_id}/thumbnail", responses={200: {"content": {"image/jpeg": {}}}})
    def thumbnail(photo_id: OpaqueID):
        with db.connect() as conn:
            row = conn.execute("SELECT thumbnail FROM photos WHERE id=?", (photo_id,)).fetchone()
            if not row:
                raise ReviewIssue("photo_not_found", 404)
            return Response(row["thumbnail"], media_type="image/jpeg")

    if (settings.frontend / "index.html").is_file():
        @app.get("/", include_in_schema=False)
        def shell():
            return FileResponse(settings.frontend / "index.html", headers={"Cache-Control": "no-cache"})

        if (settings.frontend / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=settings.frontend / "assets"), name="assets")

    return app


def main():
    import uvicorn

    os.umask(0o077)
    try:
        settings = settings_from_env()
        app = create_app(settings)
    except Exception:
        sys.exit("API setup failed. Check the private configuration and state permissions.")
    uvicorn.run(app, host=settings.bind_host, port=settings.port, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
