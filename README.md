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

~~~
apptainer run --contain --cleanenv --no-eval --no-mount cwd,hostfs,bind-paths   --env-file "$evidence_home/apptainer.env"   --bind "$evidence_library/photos:/input/photos:ro"   --bind "$evidence_library/references:/input/references:ro"   --bind "$evidence_home/state:/state:rw"   "$PWD/dist/partner-evidence-pdf-controls.sif"
~~~

Open [the synthetic review](http://127.0.0.1:8510/), then choose **Connect** and **Scan photos**. **Latest processed photos** shows recent thumbnails and model observations as files finish. Open an event after the scan to review its context. Use **Setup** to confirm the two fictional display names for manual photo tags. Stop the foreground API with Ctrl-C and exit that shell to stop its worker. The synthetic workspace is temporary and may be removed after both processes stop.

In event review, use **Save date** on a photo with an unknown capture date. The saved date appears in the timeline and generated draft. You can edit or clear it without changing the original photo.

To reuse reviewed caption style, open **Edit caption draft** on a good example, tick **Use this saved caption as a wording example**, and save. On another photo with confirmed context or a manually confirmed date, choose **Suggest wording**. The local model uses up to three selected examples to choose phrasing built from that photo’s confirmed facts. Review the suggestion, then choose **Use suggested wording** and **Save caption** if you want to keep it.

To download image and caption pairs, choose **Approve caption** on each photo you want, tick **Include photo in ZIP**, then choose **Download selected pairs** within the event. The ZIP uses matching JPEG preview and UTF-8 text filenames in capture-date order. Changes to the underlying photo or caption context can require a fresh approval.

For a PDF, finish the event’s place and activity review, then click **Approve & add to PDF** on the photo or from **Edit caption draft**. Approved photos from reviewed events are included automatically, including after reconnecting. Answering or explicitly skipping both questions completes the required review. **Previous photo** and **Next photo** follow the timeline across events and keep unsaved wording in the current browser session.

Use **PDF export** to preview and uncheck photos you want to leave out, then click **Download PDF**. The export uses chronological parts of up to 50 photos, with one photo and approved caption per A4 page and undated photos last. If the PDF font cannot render a caption character, use the UTF-8 text in the pair ZIP.

**Scan photos** checks the whole folder for changes. It reuses current metadata and successful model observations when the file and relevant processing versions match. It processes new or changed files and retries failed model observations. To force processing for just one existing photo, open its event and choose **Re-scan photo** directly below the image. If the original file has been replaced, use **Scan photos** to import the new image.

## Verify

~~~bash
(cd backend && .venv/bin/python -m pytest -q && .venv/bin/python -m ruff check .)
(cd frontend && npm run lint && npm run typecheck && npm run test -- --run && npm run build)
(cd frontend && npx playwright install chromium && npm run test:browser)
~~~

The browser check starts its own synthetic API, worker and static shell on free loopback ports. It exercises mobile review, refresh at a Pages-style subpath, explicit connection and same-origin fallback.

See [operations](docs/operations.md) for configurable reference paths, private GB10 preparation, Pages setup and data handling. All development and CI use generated images.
