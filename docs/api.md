# Private API v1

FastAPI exposes its OpenAPI document at authenticated GET /api/v1/openapi.json. The React client maintains matching TypeScript shapes in [types.ts](../frontend/src/types.ts). Requests use opaque hex IDs. Write requests send JSON, an allowed Origin and X-Evidence-Request set to review. Errors contain code, message and request_id. A stale revision returns HTTP 409 and the client can reload before retrying.

| Endpoint | Behaviour |
|---|---|
| GET /health | Connection status and synthetic mode flag |
| GET /setup | Configured reference-folder labels, sample counts, warnings and confirmed display names |
| PATCH /setup | Confirm the ordered two display names using names |
| POST /jobs/scan or /jobs/process | Enqueue the same incremental import and observation job. Body is an empty object. An active library scan returns its existing ID |
| POST /photos/{id}/rescan | Enqueue fresh metadata extraction and model observation for one indexed photo. Body is an empty object. The same active request returns its existing ID. A different active scan returns HTTP 409 |
| GET /jobs/latest or /jobs/{id} | State, counters, optional target photo ID, sanitised error counts and recent processed photo IDs, capture times and model observations. Results appear as files finish |
| GET /jobs/{id}/errors | Authorised, paginated file issues with paths relative to the photo library |
| GET /events | Chronological summaries. offset and limit control paging, with undated events at the end |
| GET /events/{id} | Photos, EXIF/GPS metadata, observations, question status, context and caption drafts |
| GET /questions | Open questions ordered by event chronology |
| POST /questions/{id}/answer | revision, action set to confirm, skip or reopen, and a value for confirm |
| PATCH /events/{id}/context | revision and values keyed by place, activity, city, occasion or attendees. Null records an unknown |
| POST /events/move | source_id, source_revision and photo_ids, plus optional target_id and target_revision. Omitting the target splits the selection into a new event |
| PATCH /photos/{id}/tags | revision and a slots map with states confirmed, unknown or unconfirmed |
| PATCH /photos/{id}/capture-date | revision and capture_date as YYYY-MM-DD or null. Saves a confirmed date for a photo with missing EXIF date and keeps it separate from the original timestamp |
| PATCH /photos/{id}/caption | revision, text and optional use_as_example. Null text restores the generated draft and removes the saved wording example |
| GET /photos/{id}/caption-neighbours | Previous and next photo and event IDs in timeline review order. Either neighbour can be null |
| POST /photos/{id}/caption-wording | revision. Returns an editable suggestion and examples_used. The loopback model chooses from phrasings built with confirmed facts and up to three explicitly selected, saved examples from other photos |
| PATCH /photos/{id}/pair-approval | revision, approved and optional edited_caption. When approving, an edited caption and its approval are saved in one transaction |
| POST /exports/pairs | event_id, revision and photo_ids with 1–50 selected photos from that event. Returns a private ZIP of JPEG previews and matching UTF-8 caption text. If any selection needs approval, the request fails and returns no archive |
| GET /exports/pdf/reviewed | Up to 50 approved photos per offset with resolved required event questions, in chronological order |
| POST /exports/pdf | photos with 1–50 selected photo_id and approval_token pairs, across events. Returns a private A4 PDF with unknown dates last. Changed approvals block the download. reviewed_only also checks that all required event questions remain resolved |
| GET /photos/{id}/thumbnail | Authenticated, metadata-stripped JPEG preview with no-store |

All paths above have the /api/v1 prefix. Caption drafts use confirmed event context, manual capture dates and confirmed photo tags. Edited wording and example selections stay in SQLite across rescans. Wording requests leave the saved draft untouched until the reviewer saves a change. Whole-event merges retain compatible confirmed context and report conflicts for the reviewer to resolve. A split starts with unanswered context.
