import hashlib
import io
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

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
