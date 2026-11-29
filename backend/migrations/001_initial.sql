CREATE TABLE events (
    id TEXT PRIMARY KEY, revision INTEGER NOT NULL DEFAULT 0,
    manual INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE photos (
    id TEXT PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE, size INTEGER NOT NULL,
    event_id TEXT REFERENCES events(id), local_time TEXT, utc_time TEXT, offset_minutes INTEGER,
    latitude REAL, longitude REAL, orientation INTEGER, thumbnail BLOB NOT NULL,
    metadata_version INTEGER NOT NULL
);
CREATE INDEX photo_event ON photos(event_id);
CREATE INDEX photo_capture_time ON photos(local_time);
CREATE TABLE photo_sources (
    relative_path TEXT PRIMARY KEY, photo_id TEXT NOT NULL REFERENCES photos(id)
);
CREATE TABLE observations (
    photo_id TEXT PRIMARY KEY REFERENCES photos(id), version TEXT NOT NULL,
    status TEXT NOT NULL, payload TEXT, error_code TEXT
);
CREATE TABLE jobs (
    id TEXT PRIMARY KEY, state TEXT NOT NULL, total INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, error_code TEXT
);
CREATE UNIQUE INDEX single_active_scan ON jobs((1)) WHERE state IN ('queued', 'running');
CREATE TABLE job_items (
    job_id TEXT NOT NULL REFERENCES jobs(id), relative_path TEXT NOT NULL,
    status TEXT NOT NULL, error_code TEXT, PRIMARY KEY(job_id, relative_path)
);
CREATE TABLE context_values (
    event_id TEXT NOT NULL REFERENCES events(id), field TEXT NOT NULL,
    value TEXT, source TEXT NOT NULL, status TEXT NOT NULL,
    revision INTEGER NOT NULL, PRIMARY KEY(event_id, field)
);
CREATE TABLE context_audit (
    id INTEGER PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(id),
    field TEXT NOT NULL, value TEXT, source TEXT NOT NULL, status TEXT NOT NULL,
    revision INTEGER NOT NULL, actor TEXT NOT NULL, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE questions (
    id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(id),
    field TEXT NOT NULL, status TEXT NOT NULL, UNIQUE(event_id, field)
);
CREATE TABLE people (
    slot INTEGER PRIMARY KEY CHECK(slot IN (1, 2)), folder_label TEXT NOT NULL,
    display_name TEXT NOT NULL
);
CREATE TABLE person_tags (
    photo_id TEXT NOT NULL REFERENCES photos(id), slot INTEGER NOT NULL REFERENCES people(slot),
    status TEXT NOT NULL, PRIMARY KEY(photo_id, slot)
);
CREATE TABLE captions (
    photo_id TEXT PRIMARY KEY REFERENCES photos(id), edited_text TEXT
);
