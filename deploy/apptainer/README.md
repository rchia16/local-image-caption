# Run Partner Evidence Builder on the GB10 with Apptainer

The recipe builds the React frontend and packages it with the FastAPI server, SQLite migrations, photo decoders and persistent worker. Build it on the GB10 or another authorised Linux ARM64 host. The container connects to the GB10’s existing VLM over host loopback. Tailscale Serve runs on the host and forwards to the app’s loopback API. The browser runs on your own computer or phone.

## Build the image

From the repository root, on a host with an approved Apptainer installation and working rootless builds:

~~~bash
evidence_home="$HOME/.local/share/partner-evidence"
evidence_image="$evidence_home/partner-evidence.sif"
install -d -m 0700 "$evidence_home"
apptainer build --fakeroot "$evidence_image" deploy/apptainer/partner-evidence.def
apptainer test --contain --cleanenv --no-eval --no-mount cwd,hostfs,bind-paths "$evidence_image"
~~~

The build pulls the Debian-based Node 22 and Python 3.12 images and uses the repository’s npm and uv lockfiles. The image test creates its own photos and checks static serving, import, the mock worker and event grouping without listening on a port. If user namespaces prevent a rootless build, build on another authorised ARM64 host and transfer the SIF. [Apptainer definition files](https://apptainer.org/docs/user/main/definition_files.html) · [Fakeroot requirements](https://apptainer.org/docs/user/main/fakeroot.html)

## Check the existing model

On the GB10, run the port and Serve checks in the [operations guide](../../docs/operations.md#gb10-preflight). Replace the sample model ID below with the exact ID returned by the existing model endpoint.

~~~bash
evidence_image="$HOME/.local/share/partner-evidence/partner-evidence.sif"
if [ ! -f "$evidence_image" ]; then
  evidence_image="$PWD/partner-evidence.sif"
fi
apptainer run --contain --cleanenv --no-eval --no-mount cwd,hostfs,bind-paths \
  "$evidence_image" preflight --model 'MODEL_ID_FROM_THE_LISTING'
~~~

This sends one generated image to http://127.0.0.1:8001/v1. Supply --base-url for a different loopback endpoint. Leave host networking shared so this address remains reachable. GPU inference stays in the existing host service.

## Configure and start

Run these commands from the repository root. Keep your archive and extracted library outside the checkout. The library contains photos and references, with the two existing named folders directly under references.

~~~bash
evidence_home="$HOME/.local/share/partner-evidence"
install -d -m 0700 "$evidence_home" "$evidence_home/state"
if [ ! -e "$evidence_home/apptainer.env" ]; then
  install -m 0600 deploy/apptainer/evidence.env.example "$evidence_home/apptainer.env"
fi
~~~

Edit the private apptainer.env file. Set the verified VLM model ID, the two exact Tailscale logins, the private HTTPS origin with its port, and the Pages origin if you’re using Pages. Set APP_CONSENT_CONFIRMED=true once you have both partners’ consent and host authorisation. Keep the app bound to 127.0.0.1. If the reference folders need explicit selection, set APP_REFERENCE_A and APP_REFERENCE_B to their paths under /input/references inside the container. See the [host trust and origin settings](../../docs/operations.md#gb10-preflight).

Set evidence_library to your extracted library directory before running the following block. For an image stored elsewhere, set evidence_image to its full path.

~~~bash
evidence_home="$HOME/.local/share/partner-evidence"
evidence_library="/path/to/extracted/private/library"
evidence_image="$evidence_home/partner-evidence.sif"
if [ ! -f "$evidence_image" ]; then
  evidence_image="$PWD/partner-evidence.sif"
fi
apptainer run --contain --cleanenv --no-eval --no-mount cwd,hostfs,bind-paths \
  --env-file "$evidence_home/apptainer.env" \
  --bind "$evidence_library/photos:/input/photos:ro" \
  --bind "$evidence_library/references:/input/references:ro" \
  --bind "$evidence_home/state:/state:rw" \
  "$evidence_image"
~~~

The default command starts the API and worker together in the foreground. Ctrl-C stops them. The state bind persists the database and job queue across runs. Use a local filesystem for SQLite state. Keep any inherited APPTAINER_BIND, APPTAINER_BINDPATH or APPTAINER_MOUNT settings clear of unrelated directories. Run as the authorised unprivileged user. [Apptainer bind mounts](https://apptainer.org/docs/user/main/bind_paths_and_mounts.html)

When the dedicated tailnet-only Serve mapping is approved and configured, use its HTTPS URL in the Pages **Connect** form. You can also open the Serve URL directly and leave the address blank. The same frontend is bundled in the SIF. If you already use the native systemd templates, run just one deployment against the chosen state and port. Add api or worker after the SIF path for independent supervision.
