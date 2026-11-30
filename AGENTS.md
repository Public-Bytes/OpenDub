# Instructions for AI coding agents

This repository is **OpenDub**: a browser app that dubs any video into Spanish, English, Mandarin Chinese, Japanese or Arabic, entirely on the user's Mac. Your usual job is to install it and leave the user with the app open in a browser tab.

## Install and launch (the common request)

Run these from the repository root. Each step is idempotent; if one fails, fix the cause and re-run the same command.

1. Confirm the machine is supported. `uname -sm` must print `Darwin arm64`. If it does not, stop and tell the user: the app needs an Apple Silicon Mac.
2. Make sure the runtime submodule is present (needed if the repo was cloned without `--recurse-submodules`):
   ```sh
   git submodule update --init vendor/mlx-indextts2
   ```
3. Install everything (Python environments, patched runtime, ~8 GB of models, the native diarizer, a preflight check and the focused tests):
   ```sh
   bash scripts/setup.sh
   ```
   This takes a while on first run, mostly model downloads. Use a long command timeout or run it in the background and poll; do not interrupt it. It installs `uv` automatically if missing. If `git`/`curl` are missing, ask the user to run `xcode-select --install`.
4. Start the app and open the browser tab:
   ```sh
   bash scripts/start.sh
   ```
   This registers a per-user background service (it survives closing the terminal and starts at login) and opens `http://127.0.0.1:7861`.
5. Verify: `curl -s http://127.0.0.1:7861/api/config` returns JSON listing five languages. If not, read `~/Library/Logs/OpenDub/server.error.log`.
6. Tell the user: choose a language, drop a video onto the page, and wait. Progress shows per stage; the dubbed MP4 and SRT subtitles download from the page when done.

Success criteria: `.web-venv/bin/python scripts/check_setup.py` exits 0, the focused tests pass, and the URL above responds.

## Rules

- Do not commit model weights, videos, audio, job folders (`run/`), environments or `tools/`; `.gitignore` already excludes them.
- Secrets never go in tracked files. The app needs none; an optional `HF_TOKEN` goes in a git-ignored `.env` (template: `.env.example`).
- Do not "fix" the submodule showing as modified: the tracked patch is applied to it on purpose (see `docs/setup.md`).
- Do not merge the four Python environments; their dependencies conflict by design.
- Keep the server bound to `127.0.0.1`; it has no authentication.

## Useful commands

| Task | Command |
| --- | --- |
| Status / stop / restart | `.web-venv/bin/python scripts/local_service.py status` (or `stop`, `restart`) |
| Remove the login service | `.web-venv/bin/python scripts/local_service.py uninstall` |
| Run in foreground | `.web-venv/bin/python scripts/local_service.py stop && bash scripts/start.sh --foreground` |
| Preflight | `.web-venv/bin/python scripts/check_setup.py` |
| Tests | `.web-venv/bin/python -m pytest -q tests/test_opendub.py` |
| List pinned models | `.analysis-venv/bin/python scripts/fetch_models.py --list` |
| Upload from CLI | `curl -F language=es -F video=@/path/to/video.mp4 http://127.0.0.1:7861/api/jobs` |

## Where things are

- `opendub/` – FastAPI server, job controller, pipeline stages and static UI.
- `scripts/` – setup, start, model download, native diarizer install, runtime patch, checks, service manager.
- `docs/setup.md`, `docs/operations.md`, `docs/pipeline.md`, `docs/models.md` – detail, troubleshooting, job file layout, model provenance and licenses.
- Jobs and their logs: `run/opendub/<job-id>/` (`pipeline.log`, `<stage>.log`). A failed job can be resumed from the UI.
