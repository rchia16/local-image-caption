CREATE TABLE pair_approvals (
    photo_id TEXT PRIMARY KEY REFERENCES photos(id),
    caption TEXT NOT NULL,
    approved_by TEXT NOT NULL,
    approved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
