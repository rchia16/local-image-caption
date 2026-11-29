# AGENTS.md

## Mission and scope

Build Partner Evidence Builder, a private, local tool for preparing a couple's photographic relationship evidence. Read `README.md` for the product requirements, API/data contracts, architecture, phases and acceptance criteria. Follow this file throughout the repository. Preserve user edits and inspect the existing repo before scaffolding; adapt to established conventions where they are compatible with the spec.

## Non-negotiable product behaviour

- The user already has two **named reference subdirectories**. Support configurable paths and user-confirmed names; do not require new directory preparation or manual enrolment. Optional local person-tag suggestions must distinguish unconfirmed, unknown and confirmed; manual tagging must work. Never force identity guesses or expand beyond the two consenting people.
- The VLM describes visible scenes and activities only. No invented identities, dates, venues, relationships, occasions or other unsupported facts. All final names and context must be verified by the user; do not treat confidence scores as probabilities or guesses as confirmation.
- **Core workflow:** group photos into reviewable events. Ask where specifically the partners were and what they were doing when those fields cannot be reliably established. Show the evidence and editable suggestions, ask only missing questions, permit unknown/skip, and reuse user answers for the same event. Never reuse a previous occasion merely because a later visit is at the same venue.
- Retain field-level provenance and verification state. Never overwrite confirmed context, manual event groupings, edited captions or approved evidence silently. User changes that affect an approved caption must invalidate its approval. Do not add auto-generated relationship claims. Only explicitly selected and approved evidence may be exported.
- Imports are read-only, incremental and restart-safe. Preserve original file contents and metadata; no auto-deletion, relocation or modification of originals. Persist jobs, stable IDs, corrections, context and answers in SQLite.

## Privacy and security

- Treat all photos, metadata, GPS, names, reference material, biometric derivatives, captions, private URLs, exports, database files and credentials as sensitive. Keep them outside the Git working tree. Do not read or copy real libraries in a cloud coding session or CI. Use synthetic fixtures; do not ask the user to upload sensitive photos to Codex.
- GitHub Pages is a static, potentially public application shell only. No private data, live API secrets, actual tailnet hostnames, allowlist identities or personal file paths in source, build output, fixtures, source maps, workflows, logs or committed configuration. `VITE_*` variables are public. Do not add tracking, external fonts/CDNs, cloud inference or external geocoding by default.
- All real processing and storage are on an authorised private host. Provide identical frontend in private same-origin mode as a fallback to Pages. Pages must initiate connection only on a user gesture; provide a clear browser permission/offline failure path. Never bypass local-network browser protections.
- API authentication and authorisation apply to every private endpoint, including thumbnails and export downloads. Production Tailscale Serve mode must bind only to `127.0.0.1`, validate the trusted proxy identity against a private exact allowlist, fail closed, and not trust headers outside the proxy boundary. Shared/untrusted local hosts require further auth/isolation before deployment. Explicit dev auth must use synthetic data only.
- Exact-origin CORS is necessary but not sufficient. Validate origins/CSRF protections on mutations, use non-simple JSON writes, deny disallowed origins, and authorise actual requests. Do not cache private responses or store private data in browser persistent storage. Use opaque IDs, enforce root/path containment, and reject path traversal and arbitrary outbound model/media URLs.
- Keep sensitive data out of normal logs and exceptions. Validate model responses and treat image text/metadata as untrusted data. Include data purge/backup procedures that never delete originals. Require consent and permitted host use before real processing. Document model licences before activation.

## Existing infrastructure: do not disturb

Target host: a GB10 Linux machine. An existing local Qwen3-VL service is believed to use `http://127.0.0.1:8001/v1`; verify model ID and readiness, do not assume. Proposed application API/HTTPS ports are `8510` and `9445`, subject to availability. These are defaults, not permission to modify a live host.

- Reuse the existing VLM via a typed adapter with timeouts, bounded retries, schema validation and a mock. Do not launch, restart, replace or retune the current VLM or allocate another large GPU model without explicit approval.
- No sudo, installation of system services, edits to live systemd units, changes to Tailscale routes/ACLs, `tailscale serve reset`, Funnel, firewall modification, destructive file actions, or public GitHub deployment without explicit approval. Generate service templates and document commands instead. Never alter unrelated services.
- If dependencies, real host, model or auth are unavailable, continue locally with mocks and report the blocked live validation honestly. Do not invent successful tests or deployment.

## Engineering conventions

- Prefer a small typed FastAPI/Pydantic backend, SQLite migrations and persistent worker, React/TypeScript/Vite frontend. Keep modules separate: import, metadata, local tags, VLM observations, events, questions, captions, exports and API. Use clear interfaces and dependency injection for local model and metadata adapters.
- Use schema validation and explicit error states, bounded resource use and transactional updates. Do not pass user content through a shell. Use stable IDs, stage versions and optimistic revisions. Keep Python dependencies and Node dependencies reproducible with pinned/locked versions. Prefer CPU-compatible local image processing.
- Keep UI mobile-first, accessible and uncluttered. Show missing context, provenance, real processing progress, save/skip, errors and explicit final approval. Do not misrepresent example data as real. Add hash routing/base-path handling for Pages and relative API routing for private mode.
- Implement the working vertical slice first: synthetic import -> observation -> event grouping -> targeted context questions -> saved answer -> caption. Then add remaining capabilities per README phase gates. Avoid premature complexity, unnecessary services or speculative features.
- Add/update tests with every behavioural change. Update the README, OpenAPI/type contracts, `.env.example` and operations/status docs when behaviour or commands change. Use placeholders only in public files. No real user data in git, tests, screenshots or generated artifacts.

## Verification and handoff

Use the existing repo commands if established; otherwise scaffold these target checks and document them:

```bash
# backend (from backend/)
python -m pytest -q
python -m ruff check .
# frontend (from frontend/, after npm ci)
npm run lint
npm run typecheck
npm run test -- --run
npm run build
```

Run relevant tests after changes, then the full supported checks before declaring a phase complete. Add synthetic end-to-end tests for event question suppression/reuse, missing GPS/date, restart/idempotency, manual corrections, final approval, auth/CORS, safe paths, export selection and Pages build routing. Real host/model/browser tests are separate and require user authorisation. If a command cannot run, give the actual reason and mark it unverified.

Before any publish/deploy, inspect `git status`, changed files, public build contents and fixtures for private material; keep deployment manual until explicitly authorised. Do not commit, push or deploy unless requested. Do not overwrite unrelated user changes.

At the end of each task report: what works, important files changed, exact checks run and results, assumptions/blockers, and the next actionable phase. Maintain `docs/implementation-status.md` as the project progresses.
