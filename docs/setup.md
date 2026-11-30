# Setup

## Requirements

- Apple Silicon Mac (M1 or later) with Metal. 16 GB of unified memory is recommended; development and timing measurements used a base M4 with 16 GB.
- macOS with the Xcode Command Line Tools (`git`, `curl`). Install them with `xcode-select --install` if `git` is missing.
- [uv](https://docs.astral.sh/uv/). `scripts/setup.sh` installs it automatically when it is not on `PATH`; uv then provides Python 3.11.
- About 15 GB of free disk: roughly 8 GB of model weights plus Python environments. Keep extra space for uploaded videos and raw WAVs.
- Network access for the first install only.

Linux, Windows, CUDA, and Intel Macs are not supported: the pipeline uses MLX, Metal and a macOS-only diarizer build.

## One-shot install

```sh
git clone --recurse-submodules https://github.com/gitcommit90/OpenDub.git
cd OpenDub
bash scripts/setup.sh
bash scripts/start.sh
```

`scripts/setup.sh` runs these steps in order and stops on the first failure. It is safe to re-run: existing environments are reused, completed model downloads are skipped by the Hugging Face cache, and an installed diarizer or applied patch is recognized.

| Step | Script | What it does |
| --- | --- | --- |
| 1 | `scripts/setup_envs.sh` | Initializes the pinned `vendor/mlx-indextts2` submodule (or clones it at the pinned commit when the repository is not a Git checkout), applies `patches/mlx-indextts2.patch`, and creates the four Python environments. |
| 2 | `scripts/fetch_models.py` | Downloads the exact Hugging Face revisions listed in `assets/models.json` (about 8 GB). |
| 3 | `scripts/install_nemo.sh` | Downloads NeMo-Speech.cpp v0.2.0 for macOS arm64/Metal from the official NVIDIA release, verifies its SHA-256, and unpacks it under `tools/nemo-speech/`. |
| 4 | `scripts/check_setup.py` | File preflight: every environment, executable, model file and the patched duration API must be present. |
| 5 | `pytest tests/test_opendub.py` | Focused API tests. They do not load models. |

`scripts/start.sh` then starts the server on `http://127.0.0.1:7861` as a per-user background service and opens the browser. See [Operations](operations.md) for stop/status/restart and logs.

None of the models require a Hugging Face account. If a download is rate-limited, set `HF_TOKEN` in your shell (for example from a git-ignored `.env`; see `.env.example`) and re-run the setup.

## Environments

| Path | Purpose | Installation source |
| --- | --- | --- |
| `.web-venv` | API, queue, UI serving, tests | `opendub/requirements.txt`, `requirements/dev.txt` |
| `.analysis-venv` | FFmpeg binary, speech recognition, translation, media helpers | `requirements/analysis.txt` |
| `.separation-venv` | SpeechBrain overlap recovery | `requirements/separation.txt` |
| `vendor/mlx-indextts2/.venv` | Voice encoding and duration-controlled TTS | Pinned upstream `uv.lock`, `v25` extra |

Do not combine these into one environment: their PyTorch, Transformers, MLX and Hugging Face dependencies differ. Model stages run in separate processes.

## Troubleshooting

- `check_setup.py` lists a `MISSING` file: re-run `bash scripts/setup.sh`; it resumes where it stopped.
- `Unexpected MLX runtime revision`: the submodule is not at the pinned commit. Run `git submodule update --init vendor/mlx-indextts2`.
- The service does not respond after `start.sh`: check `~/Library/Logs/OpenDub/server.error.log`. If the project lives in Downloads, Desktop or Documents, macOS may show a folder-access prompt for Python; allow it, then run `bash scripts/start.sh` again.
- macOS blocks `nemo-speech`: run `xattr -dr com.apple.quarantine tools/nemo-speech`.

## Updating the runtime

The submodule is pinned to `a7666367b8551656a2029ad75f259cb5e4936b3b`. Its working tree intentionally contains the changes from `patches/mlx-indextts2.patch`, so Git reports that submodule as modified after setup. The patch is the tracked source of those changes; they have not been sent upstream.

Do not update the runtime and assume duration control is preserved. To upgrade, review the submodule revision and patch together, recheck cached-speaker compatibility, and rerun an actual dubbed-video test.
