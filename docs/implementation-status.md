# Implementation status

## First working slice

| Phase | Status |
|---|---|
| 0 | FastAPI, SQLite, React/Vite, pinned dependencies and generated synthetic library |
| 1 | Read-only JPEG/PNG import with optional HEIC decoder, metadata and private thumbnails, incremental job recovery and local or mock vision |
| 2 | Event timeline, live scan previews, suggested groups and manual moves, event-level place and activity review, persistent answers and editable caption drafts |
| 3 | Configurable reference discovery, display-name confirmation and manual per-photo tags. Optional local matching is pending |
| 4 | Caption drafts and manual wording work. Selection, final approval, PDF/CSV export and photo-specific context overrides are pending |
| 5 | Same-origin static serving, access guards, manual Pages workflow and GB10 templates prepared. The ARM64 Apptainer SIF has passed synthetic build and runtime checks. Live verification is pending |

The review uses capture timestamps, GPS and matching visible landmark or signage text when deriving place suggestions. Context and relationship wording require explicit confirmation. Unknown values remain valid.

## Verification

Verified locally on Linux ARM64 with Python 3.12 and Node 22. Use the commands in the [README](../README.md) with the generated fixtures.

| Command | Result |
|---|---|
| backend/ .venv/bin/python -m pytest -q | 15 passed, including the standalone model preflight, live outputs before grouping and migration of existing job state. One Starlette warning about its test client’s HTTPX compatibility path |
| backend/ .venv/bin/python -m ruff check . | Passed |
| frontend/ npm ci | Installed from the lockfile. The npm audit reported zero vulnerabilities |
| frontend/ npm run lint and npm run typecheck | Passed |
| frontend/ npm run test -- --run | 3 passed |
| frontend/ npm run build | Passed. Relative asset URLs and no source maps |
| frontend/ PLAYWRIGHT_BROWSERS_PATH=/tmp/partner-evidence-browsers npm run test:browser | Passed with a synthetic mobile Chromium viewport. Covered Pages-style subpath refresh, explicit Connect, simulated connection denial, setup, scan and same-origin review through saved caption drafts |
| pip-audit --no-deps --disable-pip -r /tmp/partner-evidence-audit.txt | No known vulnerabilities in the versions exported from the Python lockfile |
| apptainer build --fakeroot IMAGE deploy/apptainer/partner-evidence.def | Passed on Linux ARM64 with Apptainer 1.4.5, including the embedded synthetic import and grouping test |
| apptainer test --contain --cleanenv --no-eval --no-mount cwd,hostfs,bind-paths IMAGE | Passed on the built SIF |
| apptainer run with a private synthetic environment and explicit read-only library and writable state binds | Served the frontend on an ephemeral loopback port, processed all four fixture photos, persisted SQLite state, and closed the listener on shutdown |

User-provided GB10 output confirmed Linux ARM64, Python 3.12 and model discovery through the local endpoint. App ports, the synthetic-image response from the live model, real tailnet accounts and devices, and GitHub-hosted Pages deployment remain unverified. The archive and existing services were left untouched.

## Next phase

Verify the model and private connection on the authorised host, then evaluate optional person-tag candidates and implement final approval and private PDF/CSV export. Add synthetic approval-invalidation and export-selection tests before enabling export.
