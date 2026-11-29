# Private API v1

FastAPI exposes its OpenAPI document at authenticated GET /api/v1/openapi.json. The React client maintains matching TypeScript shapes in [types.ts](../frontend/src/types.ts). Requests use opaque hex IDs. Write requests send JSON, an allowed Origin and X-Evidence-Request set to review. Errors contain code, message and request_id. A stale revision returns HTTP 409 and the client can reload before retrying.

| Endpoint | Behaviour |
|---|---|
| GET /health | Connection status and synthetic mode flag |
| GET /setup | Configured reference-folder labels, sample counts, warnings and confirmed display names |
| PATCH /setup | Confirm the ordered two display names using names |
| POST /jobs/scan or /jobs/process | Enqueue the same incremental import and observation job. Body is an empty object. An active job returns its existing ID |
| GET /jobs/latest or /jobs/{id} | State, counters, sanitised error counts and recent processed photo IDs, capture times and model observations. Results appear as files finish, before event grouping |
| GET /jobs/{id}/errors | Authorised, paginated file issues with paths relative to the photo library |
| GET /events | Chronological summaries. offset and limit control paging, with undated events at the end |
| GET /events/{id} | Photos, EXIF/GPS metadata, observations, question status, context and caption drafts |
| GET /questions | Open questions ordered by event chronology |
| POST /questions/{id}/answer | revision, action set to confirm, skip or reopen, and a value for confirm |
| PATCH /events/{id}/context | revision and values keyed by place, activity, city, occasion or attendees. Null records an unknown |
| POST /events/move | source_id, source_revision and photo_ids, plus optional target_id and target_revision. Omitting the target splits the selection into a new event |
| PATCH /photos/{id}/tags | revision and a slots map with states confirmed, unknown or unconfirmed |
| PATCH /photos/{id}/caption | revision and text. Null restores the generated draft |
| GET /photos/{id}/thumbnail | Authenticated, metadata-stripped JPEG preview with no-store |

All paths above have the /api/v1 prefix. Caption drafts are derived from event context and confirmed photo tags. Edited wording stays in SQLite across rescans. Whole-event merges retain compatible confirmed context and report conflicts for the reviewer to resolve. A split starts with unanswered context.
