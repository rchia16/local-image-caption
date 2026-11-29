ALTER TABLE captions ADD COLUMN use_as_example INTEGER NOT NULL DEFAULT 0 CHECK(use_as_example IN (0,1));
