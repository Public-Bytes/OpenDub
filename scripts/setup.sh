#!/bin/bash
# One-shot installer: Python environments, patched runtime, model weights,
# native diarizer, preflight check and focused tests. Safe to re-run; finished
# steps are skipped or reused.
set -euo pipefail
repo_root="$(cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$repo_root"
# Optional: load a git-ignored .env (for example HF_TOKEN for rate-limited downloads).
if [ -f .env ]; then set -a; . ./.env; set +a; fi

if [ "$(uname -s)" != Darwin ] || [ "$(uname -m)" != arm64 ]; then
  echo "OpenDub requires an Apple Silicon Mac (macOS on arm64)." >&2
  exit 1
fi
for tool in git curl; do
  if ! command -v "$tool" >/dev/null; then
    echo "$tool is required. Install the Xcode Command Line Tools with: xcode-select --install" >&2
    exit 1
  fi
done
if ! command -v uv >/dev/null; then
  echo "==> Installing uv (Python package manager)"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

echo "==> [1/5] Python environments and patched synthesis runtime"
bash scripts/setup_envs.sh

echo "==> [2/5] Model weights (about 8 GB on first run)"
.analysis-venv/bin/python scripts/fetch_models.py

echo "==> [3/5] Native speaker-diarization executable"
bash scripts/install_nemo.sh

echo "==> [4/5] Preflight check"
.web-venv/bin/python scripts/check_setup.py

echo "==> [5/5] Focused tests"
uv pip install --quiet --python .web-venv/bin/python -r requirements/dev.txt
.web-venv/bin/python -m pytest -q tests/test_opendub.py

echo
echo "Setup complete. Start the app with: bash scripts/start.sh"
