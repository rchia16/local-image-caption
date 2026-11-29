import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader

import app.db as database_module
from app import preflight
from app.config import Settings
from app.db import Database, new_id
from app.main import create_app
from app.services.importer import run_next
from app.services.metadata import FileIssue, open_source
from app.services.vision import LocalVision, MockVision, VisionIssue
from app.synthetic import MARKER, initialise, manifest_for

ORIGIN = "http://127.0.0.1:8510"
WRITE = {"Origin": ORIGIN, "X-Evidence-Request": "review"}


@pytest.fixture
def settings(tmp_path):
    root = tmp_path / "example"
    initialise(root)
    return Settings(
        mode="synthetic", data_root=root / "state", photos_root=root / "photos",
        references_root=root / "references", auth_mode="dev", origins={ORIGIN},
    )


def client(settings, *, peer=("127.0.0.1", 50000), base=ORIGIN):
    return TestClient(create_app(settings), base_url=base, client=peer)


def scan(api, settings, vision=None):
    response = api.post("/api/v1/jobs/scan", headers=WRITE, json={})
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    worker_pass(settings, vision)
    return api.get(f"/api/v1/jobs/{job_id}").json()


def worker_pass(settings, vision=None):
    db = Database(settings.data_root)
    db.migrate()
    assert run_next(settings, db, manifest_for(settings), vision or MockVision())


def timeline(api):
    return api.get("/api/v1/events").json()["items"]


def event(api, event_id):
    response = api.get(f"/api/v1/events/{event_id}")
    assert response.status_code == 200, response.text
    return response.json()


def answer(api, detail, field, action, value=None):
    prompt = next(q for q in detail["questions"] if q["field"] == field)
    return api.post(f"/api/v1/questions/{prompt['id']}/answer", json={
        "action": action, "revision": detail["revision"], "value": value,
    }, headers=WRITE)


def test_import_review_restart_and_caption(settings):
    api = client(settings)
    hashes = {path: hashlib.sha256(path.read_bytes()).digest() for path in settings.photos_root.iterdir()}
    result = scan(api, settings)
    assert (result["state"], result["processed"], result["errors"]) == ("complete", 4, {})
    first, later, undated = timeline(api)
    assert (first["count"], later["count"], undated["count"]) == (2, 1, 1)
    assert undated["date"] is None
    first_event = event(api, first["id"])
    assert {q["field"] for q in first_event["questions"] if q["status"] == "open"} == {"place", "activity"}
    first_photo, rotated = first_event["photos"]
    assert first_photo["latitude"] == first_photo["longitude"] == 0.5
    assert first_photo["offset_minutes"] == 660
    assert first_photo["utc_time"] == "2025-02-14T01:00:00+00:00"
    assert rotated["orientation"] == 6
    assert first_photo["caption"] is None and first_photo["draft"] is None
    thumbnail = api.get(f"/api/v1/photos/{rotated['id']}/thumbnail")
    assert thumbnail.headers["cache-control"] == "no-store"
    with Image.open(io.BytesIO(thumbnail.content)) as image:
        assert image.width < image.height and not image.getexif()
    undated_photo = event(api, undated["id"])["photos"][0]
    assert undated_photo["local_time"] is undated_photo["latitude"] is undated_photo["longitude"] is None

    assert answer(api, first_event, "place", "confirm", "Example Cafe").status_code == 200
    stale = answer(api, first_event, "activity", "confirm", "Stale edit")
    assert stale.status_code == 409 and stale.json()["code"] == "stale_revision"
    current = event(api, first["id"])
    assert answer(api, current, "activity", "skip").status_code == 200
    assert scan(api, settings)["state"] == "complete"
    reopened = event(api, first["id"])
    assert {q["field"]: q["status"] for q in reopened["questions"]} == {"place": "answered", "activity": "skipped"}
    assert answer(api, reopened, "activity", "reopen").status_code == 200
    assert answer(api, event(api, first["id"]), "activity", "confirm", "Lunch together").status_code == 200

    resumed_api = client(settings)
    assert scan(resumed_api, settings)["state"] == "complete"
    same = event(resumed_api, first["id"])
    assert same["revision"] > first_event["revision"]
    assert [q["id"] for q in same["questions"]] == [q["id"] for q in first_event["questions"]]
    assert all(q["status"] == "answered" for q in same["questions"])
    assert {photo["draft"] for photo in same["photos"]} == {"Lunch together — Example Cafe"}
    assert all(q["status"] == "open" for q in event(resumed_api, later["id"])["questions"])
    assert len(timeline(resumed_api)) == 3
    assert hashes == {path: hashlib.sha256(path.read_bytes()).digest() for path in settings.photos_root.iterdir()}


def test_duplicates_unsupported_symlink_and_interrupted_job(settings):
    marker = settings.photos_root.parent / MARKER
    records = json.loads(marker.read_text())
    data = (settings.photos_root / "scene-1.jpg").read_bytes()
    for name in ("copy.jpg", "escape.jpg", "unsupported.txt", "broken.jpg"):
        path = settings.photos_root / name
        if name == "escape.jpg":
            path.symlink_to(settings.photos_root / "scene-1.jpg")
        else:
            path.write_bytes(data if name == "copy.jpg" else b"not an image")
        records[f"photos/{name}"] = records["photos/scene-1.jpg"] if name.endswith("jpg") and name != "broken.jpg" else hashlib.sha256(b"not an image").hexdigest()
    marker.write_text(json.dumps(records))

    api = client(settings)
    request = lambda: api.post("/api/v1/jobs/scan", headers=WRITE, json={}).json()["id"]  # noqa: E731
    job_id = request()
    assert request() == job_id
    db = Database(settings.data_root)
    with db.connect(write=True) as conn:
        conn.execute("UPDATE jobs SET state='running' WHERE id=?", (job_id,))
        conn.execute("INSERT INTO job_items(job_id,relative_path,status,error_code) VALUES (?,?,'error','unsupported_format')",
                     (job_id, "unsupported.txt"))
    worker_pass(settings)
    result = api.get(f"/api/v1/jobs/{job_id}").json()
    assert result["processed"] == 8
    assert result["errors"] == {"unsupported_format": 1, "source_unavailable": 1, "unreadable_image": 1}
    error_page = api.get(f"/api/v1/jobs/{job_id}/errors?limit=1").json()
    assert error_page == {
        "items": [{"path": "broken.jpg", "code": "unreadable_image"}], "next_offset": 1,
    }
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0] == 4
        assert conn.execute("SELECT COUNT(*) FROM photo_sources").fetchone()[0] == 5
    with pytest.raises(FileIssue, match="unsafe_path"):
        with open_source(settings.photos_root, "../elsewhere.jpg"):
            pass


def test_manual_grouping_tags_and_caption_survive_rescan(settings):
    api = client(settings)
    assert len(api.get("/api/v1/setup").json()["references"]) == 2
    assert api.patch("/api/v1/setup", json={"names": ["Fictional A", "Fictional B"]}, headers=WRITE).status_code == 200
    scan(api, settings)
    source, later, _ = timeline(api)
    detail = event(api, source["id"])
    photo = detail["photos"][0]
    response = api.post("/api/v1/events/move", headers=WRITE, json={
        "source_id": source["id"], "source_revision": source["revision"], "photo_ids": [photo["id"]],
    })
    assert response.status_code == 200, response.text
    split_id = response.json()["id"]
    split = event(api, split_id)
    assert split["manual"] and len(split["photos"]) == 1
    assert api.patch(f"/api/v1/photos/{photo['id']}/tags", headers=WRITE, json={
        "revision": split["revision"], "slots": {"1": "confirmed", "2": "unknown"},
    }).status_code == 200
    split = event(api, split_id)
    assert split["photos"][0]["draft"] == "Fictional A"
    assert api.patch(f"/api/v1/photos/{photo['id']}/caption", headers=WRITE, json={
        "revision": split["revision"], "text": "My wording",
    }).status_code == 200
    assert answer(api, event(api, split_id), "place", "confirm", "First place").status_code == 200
    assert answer(api, event(api, later["id"]), "place", "confirm", "A different place").status_code == 200
    request = {
        "source_id": split_id, "source_revision": event(api, split_id)["revision"],
        "target_id": later["id"], "target_revision": event(api, later["id"])["revision"],
        "photo_ids": [photo["id"]],
    }
    response = api.post("/api/v1/events/move", headers=WRITE, json=request)
    assert response.status_code == 409 and response.json()["code"] == "context_conflict"
    scan(api, settings)
    persisted = event(api, split_id)
    assert persisted["manual"] and persisted["photos"][0]["caption"] == "My wording"
    assert persisted["context"][0]["value"] == "First place"


def test_visual_clues_and_gps_conflict(settings):
    class SignedVision(MockVision):
        version = "signed-fixture"
        def observe(self, jpeg):
            return super().observe(jpeg).model_copy(update={
                "visible_signage": ["Example Cafe"], "specific_location_suggestion": "Example Cafe",
            })

    api = client(settings)
    scan(api, settings, SignedVision())
    first = timeline(api)[0]
    detail = event(api, first["id"])
    place = next(q for q in detail["questions"] if q["field"] == "place")
    assert place["suggestion"]["source"] == "vlm_suggested"
    assert all(photo["draft"] is None for photo in detail["photos"])
    db = Database(settings.data_root)
    with db.connect(write=True) as conn:
        conn.execute("UPDATE photos SET latitude=1 WHERE id=?", (detail["photos"][1]["id"],))
    conflict = next(q for q in event(api, first["id"])["questions"] if q["field"] == "place")
    assert conflict["suggestion"] is None and conflict["conflict"]
    assert conflict["status"] == "open"


def test_model_offline_leaves_manual_review(settings):
    def offline(request):
        raise httpx.ConnectError("private diagnostics", request=request)

    api = client(settings)
    vision = LocalVision("http://127.0.0.1:8001/v1", "fixture", httpx.MockTransport(offline))
    result = scan(api, settings, vision)
    assert result["errors"] == {"model_unavailable": 4}
    assert len(result["recent_outputs"]) == 4
    assert all(p["observation"] is None and p["error_code"] == "model_unavailable" for p in result["recent_outputs"])
    photos = event(api, timeline(api)[0]["id"])["photos"]
    assert all(p["observation"] is None and p["error_code"] == "model_unavailable" for p in photos)


def test_scan_outputs_are_available_before_event_grouping(settings):
    api = client(settings)
    job_id = api.post("/api/v1/jobs/scan", headers=WRITE, json={}).json()["id"]
    path = f"/api/v1/jobs/{job_id}"
    assert api.get(path).json()["recent_outputs"] == []
    checked_in_progress = False

    class ReviewingVision(MockVision):
        def observe(self, jpeg):
            nonlocal checked_in_progress
            if not checked_in_progress:
                response = api.get(path)
                current = response.json()
                if current["processed"] == 1:
                    assert response.headers["cache-control"] == "no-store"
                    assert current["state"] == "running"
                    assert timeline(api) == []
                    output, = current["recent_outputs"]
                    assert output["observation"]["visible_activity"] == "Sitting beside a table"
                    assert output["error_code"] is None
                    assert api.get(f"/api/v1/photos/{output['photo_id']}/thumbnail").status_code == 200
                    checked_in_progress = True
            return super().observe(jpeg)

    worker_pass(settings, ReviewingVision())
    assert checked_in_progress
    done = api.get(path).json()
    assert done["state"] == "complete" and len(done["recent_outputs"]) == 4


def test_scan_outputs_migration_preserves_existing_job(settings, tmp_path, monkeypatch):
    old_migrations = tmp_path / "old-migrations"
    old_migrations.mkdir()
    migrations = database_module.MIGRATIONS
    first = migrations / "001_initial.sql"
    (old_migrations / first.name).write_text(first.read_text())
    monkeypatch.setattr(database_module, "MIGRATIONS", old_migrations)
    db = Database(settings.data_root)
    db.migrate()
    job_id = new_id()
    with db.connect(write=True) as conn:
        conn.execute("INSERT INTO jobs(id,state,total) VALUES (?,'complete',1)", (job_id,))
        conn.execute("INSERT INTO job_items(job_id,relative_path,status) VALUES (?,'fixture.jpg','ok')", (job_id,))

    monkeypatch.setattr(database_module, "MIGRATIONS", migrations)
    response = client(settings).get(f"/api/v1/jobs/{job_id}").json()
    assert response["processed"] == 1 and response["state"] == "complete"
    assert response["recent_outputs"] == []


def test_manual_capture_date_updates_timeline_and_draft_without_changing_exif(settings):
    api = client(settings)
    scan(api, settings)
    known, _, undated = timeline(api)
    missing = event(api, undated["id"])["photos"][0]
    path = f"/api/v1/photos/{missing['id']}/capture-date"
    body = {"revision": undated["revision"], "capture_date": "2025-02-01"}
    assert api.patch(path, headers=WRITE, json=body | {"capture_date": "2025-02-29"}).status_code == 422
    assert api.patch(path, headers=WRITE, json=body | {"capture_date": 1738368000}).status_code == 422
    assert api.patch(path, json=body).status_code == 403
    assert api.patch(path, headers=WRITE, json=body).status_code == 200
    assert api.patch(path, headers=WRITE, json=body).status_code == 409
    response = timeline(api)[0]
    assert (response["id"], response["date"]) == (undated["id"], "2025-02-01")
    assert api.get("/api/v1/questions").json()["items"][0]["event_id"] == undated["id"]
    current = event(api, undated["id"])
    photo = current["photos"][0]
    assert photo["manual_capture_date"] == "2025-02-01"
    assert photo["local_time"] is photo["utc_time"] is photo["offset_minutes"] is None
    assert photo["draft"] == "1 February 2025"
    known_photo = event(api, known["id"])["photos"][0]
    rejected = api.patch(f"/api/v1/photos/{known_photo['id']}/capture-date", headers=WRITE, json=body | {
        "revision": known["revision"],
    })
    assert rejected.status_code == 409 and rejected.json()["code"] == "capture_date_known"
    assert api.patch(f"/api/v1/photos/{photo['id']}/caption", headers=WRITE, json={
        "revision": current["revision"], "text": "My saved caption",
    }).status_code == 200
    reopened = client(settings)
    scan(reopened, settings)
    current = event(reopened, undated["id"])
    assert current["photos"][0]["caption"] == "My saved caption"
    assert current["photos"][0]["manual_capture_date"] == "2025-02-01"
    assert reopened.patch(path, headers=WRITE, json={
        "revision": current["revision"], "capture_date": None,
    }).status_code == 200
    assert timeline(reopened)[-1]["id"] == undated["id"]
    assert event(reopened, undated["id"])["photos"][0]["draft"] is None


def test_caption_wording_uses_selected_examples_without_adding_their_facts(settings, monkeypatch):
    api = client(settings)
    scan(api, settings)
    first, later, _ = timeline(api)
    detail = event(api, first["id"])
    example, target = detail["photos"]
    assert api.patch(f"/api/v1/events/{first['id']}/context", headers=WRITE, json={
        "revision": detail["revision"], "values": {"activity": "Lunch together", "place": "Example Cafe"},
    }).status_code == 200
    path = f"/api/v1/photos/{target['id']}/caption-wording"
    rev = event(api, first["id"])["revision"]
    result = api.post(path, headers=WRITE, json={"revision": rev})
    assert result.status_code == 422 and result.json()["code"] == "caption_example_required"
    chosen_example = "Reviewed example at Fictional Pier"
    assert api.patch(f"/api/v1/photos/{example['id']}/caption", headers=WRITE, json={
        "revision": rev, "text": chosen_example, "use_as_example": True,
    }).status_code == 200
    extra = event(api, later["id"])
    assert api.patch(f"/api/v1/photos/{extra['photos'][0]['id']}/caption", headers=WRITE, json={
        "revision": extra["revision"], "text": "An unselected edit",
    }).status_code == 200
    detail = event(api, first["id"])
    assert detail["photos"][0]["use_as_example"] is True

    def choose(_self, options, examples):
        assert examples == [chosen_example]
        assert all("Fictional Pier" not in option for option in options)
        return options.index("Lunch together at Example Cafe.")

    monkeypatch.setattr(MockVision, "choose_caption", choose)
    result = api.post(path, headers=WRITE, json={"revision": detail["revision"]})
    assert result.status_code == 200, result.text
    assert result.json() == {"text": "Lunch together at Example Cafe.", "examples_used": 1}
    assert event(api, first["id"])["photos"][1]["caption"] is None
    api.post("/api/v1/jobs/scan", headers=WRITE, json={})
    assert api.post(path, headers=WRITE, json={"revision": detail["revision"]}).json()["code"] == "model_busy"


def test_local_caption_model_accepts_only_an_option_index():
    supplied = []

    def respond(request):
        messages = json.loads(request.content)["messages"]
        supplied.append(json.loads(messages[1]["content"]))
        response = '{"option": 1}' if len(supplied) == 1 else '{"text": "An invented caption"}'
        return httpx.Response(200, json={"choices": [{"message": {"content": response}}]})

    vision = LocalVision("http://127.0.0.1:8001/v1", "fixture", httpx.MockTransport(respond))
    assert vision.choose_caption(["Option A", "Option B"], ["Reviewed sample"]) == 1
    assert supplied[0] == {
        "reviewed_examples": ["Reviewed sample"], "options": {"0": "Option A", "1": "Option B"},
    }
    with pytest.raises(VisionIssue, match="invalid_model_response"):
        vision.choose_caption(["Option A", "Option B"], ["Reviewed sample"])


def test_zip_download_requires_explicit_selection_and_current_approval(settings):
    api = client(settings)
    scan(api, settings)
    first = timeline(api)[0]
    event_id = first["id"]
    detail = event(api, event_id)
    first_photo, second_photo = detail["photos"]
    export = "/api/v1/exports/pairs"
    photo_ids = [first_photo["id"], second_photo["id"]]

    def save(photo_id, text):
        revision = event(api, event_id)["revision"]
        return api.patch(f"/api/v1/photos/{photo_id}/caption", headers=WRITE, json={
            "revision": revision, "text": text,
        })

    def approve(photo_id, approved=True):
        revision = event(api, event_id)["revision"]
        return api.patch(f"/api/v1/photos/{photo_id}/pair-approval", headers=WRITE, json={
            "revision": revision, "approved": approved,
        })

    def selection(ids):
        return {"event_id": event_id, "revision": event(api, event_id)["revision"], "photo_ids": ids}

    assert approve(photo_ids[0]).status_code == 422
    assert save(photo_ids[0], "A reviewed caption.").status_code == 200
    assert api.post(export, headers=WRITE, json=selection(photo_ids[:1])).status_code == 409
    assert approve(photo_ids[0]).status_code == 200
    assert save(photo_ids[1], "A different caption.").status_code == 200
    assert api.post(export, headers=WRITE, json=selection(photo_ids)).status_code == 409
    assert approve(photo_ids[1]).status_code == 200
    assert api.post(export, headers=WRITE, json=selection([])).status_code == 422
    assert api.post(export, json=selection(photo_ids)).status_code == 403
    assert api.post(export, headers=WRITE, json=selection(photo_ids) | {"revision": 0}).status_code == 409

    resumed = client(settings)
    download = resumed.post(export, headers=WRITE, json=selection(photo_ids[:1]))
    assert download.status_code == 200 and download.headers["content-type"] == "application/zip"
    assert download.headers["cache-control"] == "no-store"
    with ZipFile(io.BytesIO(download.content)) as archive:
        assert archive.namelist() == ["photo-001.jpg", "photo-001.txt"]
        assert archive.read("photo-001.txt") == b"A reviewed caption.\n"
        with Image.open(io.BytesIO(archive.read("photo-001.jpg"))) as preview:
            assert preview.format == "JPEG" and not preview.getexif()
    both = resumed.post(export, headers=WRITE, json=selection(photo_ids[::-1]))
    with ZipFile(io.BytesIO(both.content)) as archive:
        assert archive.read("photo-001.txt") == b"A reviewed caption.\n"
        assert archive.read("photo-002.txt") == b"A different caption.\n"

    assert save(photo_ids[1], "Updated second caption.").status_code == 200
    current = event(api, event_id)
    assert current["photos"][0]["approved_caption"] == "A reviewed caption."
    assert current["photos"][1]["approved_caption"] is None
    assert answer(api, current, "place", "confirm", "Example hall").status_code == 200
    assert resumed.post(export, headers=WRITE, json=selection(photo_ids[:1])).status_code == 409
    assert approve(photo_ids[0]).status_code == 200
    assert approve(photo_ids[0], approved=False).status_code == 200
    assert resumed.post(export, headers=WRITE, json=selection(photo_ids[:1])).status_code == 409


def test_pdf_uses_current_approvals_and_sorts_dates_across_events(settings):
    api = client(settings)
    scan(api, settings)
    events_in_order = timeline(api)
    selected = []
    for summary, caption in zip(events_in_order, ("Café <reviewed> & approved.", "Later event.", "Manual-date event."), strict=True):
        current = event(api, summary["id"])
        photo_id = current["photos"][0]["id"]
        base = f"/api/v1/photos/{photo_id}"
        revision = current["revision"]
        if summary["date"] is None:
            result = api.patch(base + "/capture-date", headers=WRITE, json={
                "revision": revision, "capture_date": "2025-02-01",
            })
            assert result.status_code == 200, result.text
            revision = result.json()["revision"]
        saved = api.patch(base + "/caption", headers=WRITE, json={"revision": revision, "text": caption})
        approved = api.patch(base + "/pair-approval", headers=WRITE, json={
            "revision": saved.json()["revision"], "approved": True,
        })
        assert approved.status_code == 200
        photo = event(api, summary["id"])["photos"][0]
        selected.append({"photo_id": photo_id, "approval_token": photo["approval_token"]})

    route = "/api/v1/exports/pdf"
    response = api.post(route, headers=WRITE, json={"photos": [selected[1], selected[0], selected[2]]})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "no-store"
    pages = PdfReader(io.BytesIO(response.content)).pages
    assert len(pages) == 3
    for page, text in zip(pages, ["Manual-date event.", "Café <reviewed> & approved.", "Later event."], strict=True):
        assert text in page.extract_text()
        assert len(page.images) == 1

    manual_photo = selected[-1]["photo_id"]
    last_event = events_in_order[-1]["id"]
    cleared = api.patch(f"/api/v1/photos/{manual_photo}/capture-date", headers=WRITE, json={
        "revision": event(api, last_event)["revision"], "capture_date": None,
    })
    assert cleared.status_code == 200
    assert api.post(route, headers=WRITE, json={"photos": selected}).status_code == 409
    assert api.patch(f"/api/v1/photos/{manual_photo}/pair-approval", headers=WRITE, json={
        "revision": cleared.json()["revision"], "approved": True,
    }).status_code == 200
    selected[-1]["approval_token"] = event(api, last_event)["photos"][0]["approval_token"]
    response = api.post(route, headers=WRITE, json={"photos": selected})
    pages = PdfReader(io.BytesIO(response.content)).pages
    assert "Capture date unknown" in pages[-1].extract_text()
    assert api.post(route, json={"photos": selected}).status_code == 403


def test_single_photo_rescan_forces_one_observation_and_preserves_manual_work(settings):
    api = client(settings)
    scan(api, settings)
    first = timeline(api)[0]
    detail = event(api, first["id"])
    photo_id, other_id = (photo["id"] for photo in detail["photos"])
    base = f"/api/v1/photos/{photo_id}"
    saved = api.patch(base + "/caption", headers=WRITE, json={
        "revision": detail["revision"], "text": "Manually reviewed",
    })
    approved = api.patch(base + "/pair-approval", headers=WRITE, json={
        "revision": saved.json()["revision"], "approved": True,
    })
    assert approved.status_code == 200
    approved_token = event(api, first["id"])["photos"][0]["approval_token"]

    class CountingVision(MockVision):
        calls = 0

        def observe(self, jpeg):
            self.calls += 1
            return super().observe(jpeg).model_copy(update={"scene": "Re-scanned synthetic scene"})

    vision = CountingVision()
    scan(api, settings, vision)
    assert vision.calls == 0
    queued = api.post(base + "/rescan", headers=WRITE, json={})
    assert queued.status_code == 202
    assert api.post(base + "/rescan", headers=WRITE, json={}).json() == queued.json()
    assert api.post("/api/v1/jobs/scan", headers=WRITE, json={}).json()["code"] == "scan_busy"
    job_path = f"/api/v1/jobs/{queued.json()['id']}"
    assert api.get(job_path).json()["target_photo_id"] == photo_id
    worker_pass(settings, vision)
    assert vision.calls == 1
    result = api.get(job_path).json()
    assert result["total"] == result["processed"] == 1 and not result["errors"]
    updated, untouched = event(api, first["id"])["photos"]
    assert updated["observation"]["scene"] == "Re-scanned synthetic scene"
    assert updated["caption"] == updated["approved_caption"] == "Manually reviewed"
    assert updated["approval_token"] == approved_token
    assert untouched["id"] == other_id and untouched["observation"]["scene"] == "Illustrated indoor setting"

    class UnavailableVision(MockVision):
        def observe(self, jpeg):
            raise VisionIssue("model_timeout")

    retry = api.post(base + "/rescan", headers=WRITE, json={}).json()["id"]
    worker_pass(settings, UnavailableVision())
    assert api.get(f"/api/v1/jobs/{retry}").json()["errors"] == {"model_timeout": 1}
    assert event(api, first["id"])["photos"][0]["observation"]["scene"] == "Re-scanned synthetic scene"

    source = settings.photos_root / "scene-1.jpg"
    source.write_bytes(b"different synthetic file")
    invalid = api.post(base + "/rescan", headers=WRITE, json={}).json()["id"]
    worker_pass(settings, vision)
    status = api.get(f"/api/v1/jobs/{invalid}").json()
    assert status["state"] == "failed" and status["error_code"] == "source_changed_use_scan"
    assert source.read_bytes() == b"different synthetic file"
    assert vision.calls == 1


def test_caption_neighbours_follow_review_order_across_events(settings):
    api = client(settings)
    scan(api, settings)
    first, later, undated = timeline(api)
    first_photo, second_photo = event(api, first["id"])["photos"]
    later_photo = event(api, later["id"])["photos"][0]
    undated_photo = event(api, undated["id"])["photos"][0]

    def neighbours(photo):
        return api.get(f"/api/v1/photos/{photo['id']}/caption-neighbours").json()

    assert neighbours(first_photo) == {
        "previous": None, "next": {"photo_id": second_photo["id"], "event_id": first["id"]},
    }
    assert neighbours(second_photo)["next"] == {"photo_id": later_photo["id"], "event_id": later["id"]}
    assert neighbours(later_photo)["previous"] == {"photo_id": second_photo["id"], "event_id": first["id"]}
    assert neighbours(undated_photo) == {
        "previous": {"photo_id": later_photo["id"], "event_id": later["id"]}, "next": None,
    }


def test_combined_caption_approval_and_automatic_pdf_eligibility(settings):
    api = client(settings)
    scan(api, settings)
    first = timeline(api)[0]["id"]
    before = event(api, first)
    photo_id = before["photos"][0]["id"]
    approval = f"/api/v1/photos/{photo_id}/pair-approval"
    preview = "/api/v1/exports/pdf/reviewed"
    body = {
        "revision": before["revision"], "approved": True,
        "edited_caption": {"text": "Caption confirmed in one step.", "use_as_example": True},
    }
    result = api.patch(approval, headers=WRITE, json=body)
    assert result.status_code == 200 and result.json()["approved_caption"] == "Caption confirmed in one step."
    token = result.json()["approval_token"]
    assert api.patch(approval, headers=WRITE, json=body | {
        "edited_caption": {"text": "Stale edit."},
    }).status_code == 409
    saved = event(api, first)["photos"][0]
    assert saved["caption"] == saved["approved_caption"] == "Caption confirmed in one step."
    assert saved["use_as_example"] is True
    assert api.get(preview).json()["photos"] == []

    assert answer(api, event(api, first), "place", "skip").status_code == 200
    assert api.get(preview).json()["total"] == 0
    assert answer(api, event(api, first), "activity", "skip").status_code == 200
    resumed = client(settings)
    ready = resumed.get(preview)
    assert ready.headers["cache-control"] == "no-store"
    assert ready.json()["photos"] == [{
        "photo_id": photo_id, "approval_token": token, "caption": "Caption confirmed in one step.",
        "capture_date": "2025-02-14",
    }]
    selection = {"photos": [{"photo_id": photo_id, "approval_token": token}], "reviewed_only": True}
    assert resumed.post("/api/v1/exports/pdf", headers=WRITE, json=selection).status_code == 200
    assert answer(api, event(api, first), "activity", "reopen").status_code == 200
    assert resumed.get(preview).json()["total"] == 0
    assert resumed.post("/api/v1/exports/pdf", headers=WRITE, json=selection).status_code == 409


def test_reviewed_pdf_preview_lists_every_approved_part(settings):
    api = client(settings)
    scan(api, settings)
    first = timeline(api)[0]["id"]
    db = Database(settings.data_root)
    with db.connect(write=True) as conn:
        prototype = conn.execute("SELECT thumbnail FROM photos LIMIT 1").fetchone()[0]
        conn.execute("UPDATE questions SET status='skipped' WHERE event_id=?", (first,))
        for index in range(51):
            photo_id = new_id()
            conn.execute("""
                INSERT INTO photos(id,sha256,size,event_id,local_time,thumbnail,metadata_version)
                VALUES (?,?,0,?,?,?,1)
            """, (photo_id, new_id(), first, f"2025-02-14T01:{index:02}:00", prototype))
            conn.execute("""
                INSERT INTO pair_approvals(photo_id,caption,approved_by,approval_token)
                VALUES (?,?,?,?)
            """, (photo_id, f"Reviewed caption {index}.", "synthetic-reviewer", new_id()))
    first_page = api.get("/api/v1/exports/pdf/reviewed").json()
    last_page = api.get("/api/v1/exports/pdf/reviewed?offset=50").json()
    assert first_page["total"] == last_page["total"] == 51 and len(first_page["photos"]) == 50
    assert last_page["photos"][0]["caption"] == "Reviewed caption 50."


def test_local_vision_validates_and_retries():
    requests = []
    def respond(request):
        requests.append(request)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "fixture"}]})
        if len(requests) == 2:
            return httpx.Response(200, json={"choices": [{"message": {"content": '{"name":"invented"}'}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": MockVision().observe(b"").model_dump_json()}}]})

    vision = LocalVision("http://127.0.0.1:8001/v1", "fixture", httpx.MockTransport(respond))
    vision.ready()
    assert vision.observe(b"abc").scene == "Illustrated indoor setting"
    assert len(requests) == 3 and requests[-1].url.path == "/v1/chat/completions"
    assert json.loads(requests[-1].content)["messages"][0]["content"][1]["image_url"]["url"] == "data:image/jpeg;base64,YWJj"
    def timeout(request):
        raise httpx.ReadTimeout("private diagnostics", request=request)
    with pytest.raises(VisionIssue, match="model_timeout"):
        LocalVision("http://127.0.0.1:8001/v1", "fixture", httpx.MockTransport(timeout)).observe(b"abc")


def test_auth_preflight_and_private_responses(settings):
    shell, private = "https://shell.example", "https://backend.example:9445"
    prod = Settings(
        mode="production", auth_mode="tailscale_serve", logins={"reviewer@example.invalid"},
        origins={shell, private}, data_root=settings.data_root, photos_root=settings.photos_root,
        references_root=settings.references_root, vlm_model="fixture", consent_confirmed=True,
    )
    authorised = {"Tailscale-User-Login": "reviewer@example.invalid"}
    api = client(prod, base=private)
    path = "/api/v1/health"
    assert api.get(path).status_code == 403
    assert api.get(path, headers={"Tailscale-User-Login": "other@example.invalid"}).status_code == 403
    assert client(prod, base=private, peer=("192.0.2.9", 1234)).get(path, headers=authorised).status_code == 403
    assert api.get(path, headers=authorised | {"Origin": "https://wrong.example"}).status_code == 403
    assert api.get(path, headers=authorised | {"Origin": "null"}).status_code == 403
    assert api.get(path, headers=authorised | {"Host": "wrong.example"}).status_code == 403
    response = api.get(path, headers=authorised | {"Origin": shell})
    assert response.json()["synthetic"] is False
    assert response.headers["access-control-allow-origin"] == shell
    assert response.headers["cache-control"] == "no-store"
    scan_url = "/api/v1/jobs/scan"
    request_headers = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type,x-evidence-request"}
    assert api.options(scan_url, headers=request_headers | {"Origin": shell}).status_code == 200
    assert api.options(scan_url, headers=request_headers | {"Origin": "https://wrong.example"}).status_code == 400
    assert api.post(scan_url, json={}, headers=authorised).status_code == 403
    assert api.post(scan_url, data={"path": "/tmp"}, headers=authorised | {"Origin": shell}).status_code == 403
    good = authorised | {"Origin": private, "X-Evidence-Request": "review"}
    assert api.post(scan_url, headers=good, json={"path": "/tmp"}).status_code == 422
    assert api.post(scan_url, headers=good, json={}).status_code == 202
    assert api.get(f"/api/v1/photos/{new_id()}/thumbnail").status_code == 403


def test_invalid_or_missing_capture_fields_remain_unknown():
    from app.services.metadata import extract

    exif = Image.Exif()
    exif[34665] = {36867: "2025:02:14 09:00:00", 36881: "+19:00"}
    data = io.BytesIO()
    Image.new("RGB", (40, 20)).save(data, "JPEG", exif=exif)
    data.seek(0)
    metadata = extract(data)
    assert metadata["local_time"] == "2025-02-14T09:00:00"
    assert metadata["utc_time"] is metadata["offset_minutes"] is metadata["latitude"] is None


def test_dev_auth_rejects_uninitialised_roots(settings):
    marker: Path = settings.photos_root.parent / MARKER
    marker.unlink()
    with pytest.raises(ValueError, match="fixture roots"):
        create_app(settings)


def test_two_configurable_existing_reference_folders(settings, tmp_path):
    parent = tmp_path / "direct"
    one, two = parent / "Example café", parent / "Example β"
    for path in (one, two):
        path.mkdir(parents=True)
        Image.new("RGB", (16, 12)).save(path / "sample.jpg")
        (path / "bad.jpg").write_bytes(b"synthetic invalid image")
    private = "https://backend.example"
    production = Settings(
        mode="production", auth_mode="tailscale_serve", logins={"reviewer@example.invalid"},
        origins={private}, data_root=settings.data_root, photos_root=settings.photos_root,
        references_root=settings.references_root, reference_paths=(two, one),
        vlm_model="fixture", consent_confirmed=True,
    )
    api = client(production, base=private)
    response = api.get("/api/v1/setup", headers={"Tailscale-User-Login": "reviewer@example.invalid"})
    refs = response.json()["references"]
    assert [(ref["label"], ref["sample_count"], ref["invalid_count"]) for ref in refs] == [
        (two.name, 1, 1), (one.name, 1, 1),
    ]
    assert str(tmp_path) not in response.text


def test_synthetic_heic_preview():
    from app.services.metadata import extract

    original = io.BytesIO()
    Image.new("RGB", (32, 24), "green").save(original, "HEIF")
    original.seek(0)
    with Image.open(io.BytesIO(extract(original)["thumbnail"])) as preview:
        assert preview.format == "JPEG" and preview.size == (32, 24)


def test_model_preflight_runs_without_library_settings(monkeypatch, capsys):
    class SyntheticVision:
        def __init__(self, base_url, model):
            assert (base_url, model) == ("http://127.0.0.1:8001/v1", "fixture")

        def ready(self):
            pass

        def observe(self, jpeg):
            with Image.open(io.BytesIO(jpeg)) as image:
                assert image.format == "JPEG" and image.size == (96, 96)

    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("APP_DATA_ROOT", raising=False)
    monkeypatch.delenv("VLM_BASE_URL", raising=False)
    monkeypatch.setattr(preflight, "LocalVision", SyntheticVision)
    preflight.main(["--model", "fixture"])
    assert "schema-valid response" in capsys.readouterr().out


def test_model_preflight_rejects_non_loopback(monkeypatch):
    def unexpected_connection(*_args):
        pytest.fail("Preflight must reject non-loopback endpoints before connecting")

    monkeypatch.setattr(preflight, "LocalVision", unexpected_connection)
    with pytest.raises(SystemExit) as result:
        preflight.main(["--model", "fixture", "--base-url", "http://example.invalid:8001/v1"])
    assert result.value.code == 2
