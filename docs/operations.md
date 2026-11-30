# Operations and verification

## Local service

- URL: `http://127.0.0.1:7861`.
- Start: `bash scripts/start.sh` (or double-click `Start OpenDub.command`). This runs `.web-venv/bin/python scripts/local_service.py start --open`.
- The launcher installs the per-user LaunchAgent `com.opendub.server`. It starts at login and restarts after a server exit. Closing Terminal does not stop it.
- Status: `.web-venv/bin/python scripts/local_service.py status`.
- Stop: `.web-venv/bin/python scripts/local_service.py stop`. This unloads the agent so it stays stopped until started again. Unfinished jobs become resumable.
- Restart: `.web-venv/bin/python scripts/local_service.py restart`. This interrupts an active job; resume it from the UI afterward.
- Remove login/background management: `.web-venv/bin/python scripts/local_service.py uninstall`. Uploaded files and job history are retained.
- Server logs: `~/Library/Logs/OpenDub/server.log` and `server.error.log`. Model-stage logs remain in each job directory.
- Processing: one active job at a time; additional uploads are queued.
- No account or application API key is required.

The agent configuration is stored at `~/Library/LaunchAgents/com.opendub.server.plist` and contains the absolute workspace path. If you move the project, stop the old service and run the launcher in the new location to update that path. For foreground debugging, stop the managed service first, then run `bash scripts/start.sh --foreground` and leave that terminal open. Do not start a second server on the same port.

When the project is in a protected folder such as Downloads, Desktop or Documents, macOS can ask Python for permission to access that folder on the first background launch. Allow that macOS prompt for the service to read the application. An empty server log with a loaded agent and no HTTP response can mean the process is waiting for this permission. The service manager does not change macOS privacy permissions automatically.

## Job files

Each job lives under `run/opendub/<job-id>/`:

| File/directory | Purpose |
| --- | --- |
| `request.json` | Immutable input filename, stored input path, target language |
| `state.json` | UI state, progress, timestamps, errors and completion result |
| `checkpoints.json` | Successful stage boundaries and stage wall times |
| `input.*`, `source.wav`, `media.json` | Uploaded video and extracted source audio |
| `speaker_turns.json`, `plans.json` | Speaker intervals and planned cues |
| `transcript.json`, `translation.json` | Source and translated cue text |
| `*.partial.json` | Recoverable per-item progress |
| `source.srt`, `translated.srt`, `translated.vtt` | Subtitle/caption outputs |
| `references.json`, `voices/` | Selected source reference windows, WAVs and encoded voices |
| `separated/` | Recovered secondary speech where needed |
| `speech/`, `render.json` | Complete raw generated cue WAVs and metadata |
| `dub_raw_mix.wav` | Float mix of the full cue WAVs |
| `dubbed.mp4`, `result.json` | Final video and validation/settings report |
| `pipeline.log`, `<stage>.log` | Controller and detailed stage output |

Nothing under `run/` is committed. It can contain private transcripts, voices, and video. Removing a completed job directory removes its media and history from future job listings. Do not remove a running job's directory.

## Resume and failure handling

The UI shows a stopped stage and offers **Resume job**. Read that stage's log for the underlying error. Completed stages are reused; the active stage can continue from its partial outputs. Resume does not change the language or silently replace a voice. A changed language is a new job.

Common failures:

- Missing model/executable: run `scripts/check_setup.py` and finish the installation.
- No speech or no speaker detected: check the input audio track.
- Too little isolated/recovered reference audio: cloning that speaker cannot proceed reliably.
- Translation repeatedly returns malformed/incomplete JSON: the stage stops with the failed cue in the log.
- Invalid audio or boundary error over one second: the renderer preserves completed cues and reports the failure. It does not stretch or trim audio to pass.
- Memory pressure: avoid other heavy GPU work; keep the single-worker queue. Separate model environments/processes are intentional.

## API overview

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/api/config` | Supported languages and stage labels |
| GET | `/api/jobs` | Persisted job list |
| POST | `/api/jobs` | Multipart upload: `video` file and `language` code |
| GET | `/api/jobs/{id}` | Current job state |
| GET | `/api/jobs/{id}/events` | SSE state updates and heartbeats |
| POST | `/api/jobs/{id}/cancel` | Stop/queue-cancel the job |
| POST | `/api/jobs/{id}/retry` | Resume a failed, cancelled or interrupted job |
| GET | `/api/jobs/{id}/files/{artifact}` | Stream an allowlisted artifact; supports video byte ranges |

Artifact names are `video`, `subtitles`, `source-subtitles`, `captions`, and `report`. Add `?download=true` to request an attachment. Arbitrary local file paths are not served. The completed video is only served after the job is complete.

Example upload:

```sh
curl -F 'language=es' -F 'video=@/path/to/video.mp4' http://127.0.0.1:7861/api/jobs
```

The server binds to loopback. Cross-origin browser mutations are rejected. There is no user authentication or public-service hardening; exposing the app on a LAN or the public internet is outside its current deployment design.

## Tests

```sh
.web-venv/bin/python -m pytest -q tests/test_opendub.py
```

These tests exercise API validation, persistent state, cancellation of a real process, restart recovery, artifact/range handling, reference interval subtraction, model response parsing, and multilingual subtitle preservation. They do not generate speech.

For a complete fresh model run, keep the app running and use an approximately one-minute video you have the rights to use, containing **three speakers**:

```sh
.web-venv/bin/python -m playwright install chromium
mkdir -p run/opendub_verification
.web-venv/bin/python tests/verify_opendub_browser.py --file /absolute/path/to/three-speaker-video.mp4
```

The browser test uploads the file, selects Spanish, refreshes during processing, waits for all eight stages, plays the final MP4, checks subtitle and range downloads, and checks desktop/mobile layouts. Add `--expect-overlap` when the input is expected to exercise automatic overlap recovery. The script asserts three discovered speakers, so use a matching fixture; the app itself does not require exactly three.

Verification logs, screenshots, and JSON summaries are local under `run/opendub_verification/`. Test media is not shipped in the repository.
