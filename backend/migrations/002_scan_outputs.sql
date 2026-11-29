ALTER TABLE job_items ADD COLUMN photo_id TEXT REFERENCES photos(id);
CREATE INDEX scan_photo_outputs ON job_items(job_id) WHERE photo_id IS NOT NULL;
