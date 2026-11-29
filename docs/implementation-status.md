# Implementation status

## First working slice

| Phase | Status |
|---|---|
| 0 | FastAPI, SQLite, React/Vite, pinned dependencies and generated synthetic library |
| 1 | Read-only JPEG/PNG import with optional HEIC decoder, metadata and private thumbnails, incremental job recovery, single-photo re-scan and local or mock vision |
| 2 | Event timeline, live scan previews, manual capture dates for undated photos, suggested groups and manual moves, event-level place and activity review, persistent answers and editable caption drafts |
| 3 | Configurable reference discovery, display-name confirmation and manual per-photo tags. Optional local matching is pending |
| 4 | Caption drafts, wording examples, adjacent-photo caption navigation, one-click approval and chronological PDF downloads work. The PDF preview includes approved photos from events with resolved questions by default and supports exclusions. ZIP still uses explicit per-event selection. CSV export and other photo-specific context overrides are pending |
| 5 | Same-origin static serving, access guards and GB10 templates prepared. Pages workflow configured for pushes to main and manual runs. The ARM64 Apptainer SIF has passed synthetic build and runtime checks. The first automatic Pages deployment is pending |

The review uses capture timestamps, GPS and matching visible landmark or signage text when deriving place suggestions. Context and relationship wording require explicit confirmation. Unknown values remain valid.

## Verification

Verified locally on Linux ARM64 with Python 3.12 and Node 22. Use the commands in the [README](../README.md) with the generated fixtures.

| Command | Result |
|---|---|
| backend/ .venv/bin/python -m pytest -q | 24 passed, including atomic caption approval, adjacent photos across events, reviewed-only PDF defaults, and exports with more than 50 eligible photos. One Starlette warning about its test client’s HTTPX compatibility path |
| backend/ .venv/bin/python -m ruff check . | Passed |
| frontend/ npm ci | Installed from the lockfile. The npm audit reported zero vulnerabilities |
| frontend/ npm run lint and npm run typecheck | Passed |
| frontend/ npm run test -- --run | 3 passed |
| frontend/ npm run build | Passed. Relative asset URLs and no source maps |
| frontend/ PLAYWRIGHT_BROWSERS_PATH=/tmp/partner-evidence-browsers npm run test:browser | Passed in synthetic mobile Chromium. Covered Pages-style routing, one-click approval, previous and next photos across events, pending caption edits, PDF exclusions and approved downloads |
| pip-audit --no-deps --disable-pip -r /tmp/partner-evidence-pdf-audit.txt | No known vulnerabilities in the versions exported from the updated Python lockfile |
| apptainer build --fakeroot IMAGE deploy/apptainer/partner-evidence.def | Passed on Linux ARM64 with Apptainer 1.4.5, including the embedded synthetic import and grouping test |
| apptainer test --contain --cleanenv --no-eval --no-mount cwd,hostfs,bind-paths IMAGE | Passed on the built SIF |
| apptainer run with a private synthetic environment and explicit read-only library and writable state binds | Served the frontend on an ephemeral loopback port, processed all four fixture photos, persisted SQLite state, and closed the listener on shutdown |

User-provided GB10 output confirmed Linux ARM64, Python 3.12 and model discovery through the local endpoint. App ports, the synthetic-image response from the live model, real tailnet accounts and devices, and GitHub-hosted Pages deployment remain unverified. The archive and existing services were left untouched.

## Next phase

Verify the model and private connection on the authorised host, then evaluate optional person-tag candidates and extend private exports with CSV output.
