# Partner Evidence Builder

A private photo review tool for preparing a couple’s photographic evidence. Import photos, review the proposed event groups, confirm the specific place and shared activity, then check the resulting caption drafts.

The [product specification](README_.md) describes the full project. [Implementation status](docs/implementation-status.md) records which phases are working and what was tested.

## Run on the GB10 with Apptainer

Follow the [Apptainer build and launch guide](deploy/apptainer/README.md) to build the image, check the local model and configure private storage. If you already have the image, go straight to [Configure and start](deploy/apptainer/README.md#configure-and-start) for the full `apptainer run` command.

## Run a synthetic review

Use Python 3.11 or newer, Node 22.12 or newer and uv 0.10.8. Run from the repository root.

~~~bash
(cd frontend && npm ci && npm run build)
(cd backend && uv sync --locked --no-install-project)
~~~

In a shell from the repository root, create a temporary library and start the worker.

~~~bash
demo_parent="$(mktemp -d)"
cd backend
.venv/bin/python -m app.synthetic "$demo_parent/library"
export APP_ENV=synthetic AUTH_MODE=dev
export APP_DATA_ROOT="$demo_parent/library/state"
export APP_PHOTOS_ROOT="$demo_parent/library/photos"
export APP_REFERENCES_ROOT="$demo_parent/library/references"
export APP_PORT=8510 ALLOWED_WEB_ORIGINS=http://127.0.0.1:8510

.venv/bin/python -m app.worker &
evidence_worker_pid=$!
trap 'kill "$evidence_worker_pid" 2>/dev/null || true' EXIT
.venv/bin/python -m app.main
~~~

Open [the synthetic review](http://127.0.0.1:8510/), then choose **Connect** and **Scan photos**. **Latest processed photos** shows recent thumbnails and model observations as files finish. Open an event after the scan to review its context. Use **Setup** to confirm the two fictional display names for manual photo tags. Stop the foreground API with Ctrl-C and exit that shell to stop its worker. The synthetic workspace is temporary and may be removed after both processes stop.

## Verify

~~~bash
(cd backend && .venv/bin/python -m pytest -q && .venv/bin/python -m ruff check .)
(cd frontend && npm run lint && npm run typecheck && npm run test -- --run && npm run build)
(cd frontend && npx playwright install chromium && npm run test:browser)
~~~

The browser check starts its own synthetic API, worker and static shell on free loopback ports. It exercises mobile review, refresh at a Pages-style subpath, explicit connection and same-origin fallback.

See [operations](docs/operations.md) for configurable reference paths, private GB10 preparation, Pages setup and data handling. All development and CI use generated images.
