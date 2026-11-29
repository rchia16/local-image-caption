ALTER TABLE jobs ADD COLUMN target_photo_id TEXT REFERENCES photos(id);
ALTER TABLE pair_approvals ADD COLUMN approval_token TEXT NOT NULL DEFAULT '';
UPDATE pair_approvals SET approval_token=lower(hex(randomblob(16)));
