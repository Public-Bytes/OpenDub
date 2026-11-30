#!/bin/bash
set -euo pipefail
repo_root="$(cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$repo_root"
if ! command -v uv >/dev/null; then
  echo "Install uv first: https://docs.astral.sh/uv/" >&2
  exit 1
fi
if [ "$(uname -s)" != Darwin ] || [ "$(uname -m)" != arm64 ]; then
  echo "This setup currently requires Apple Silicon macOS." >&2
  exit 1
fi
runtime_revision=a7666367b8551656a2029ad75f259cb5e4936b3b
if git -C "$repo_root" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  git submodule update --init vendor/mlx-indextts2
elif [ ! -e vendor/mlx-indextts2/.git ]; then
  # Not a Git checkout (for example a ZIP download): fetch the pinned runtime directly.
  rm -rf vendor/mlx-indextts2
  git clone --quiet https://github.com/vanch007/mlx-indextts2.git vendor/mlx-indextts2
  git -C vendor/mlx-indextts2 checkout --quiet "$runtime_revision"
fi
bash scripts/apply_runtime_patch.sh
for env_dir in .web-venv .analysis-venv .separation-venv; do
  if [ ! -x "$env_dir/bin/python" ]; then
    uv venv "$env_dir" --python 3.11
  fi
done
uv pip install --python .web-venv/bin/python -r opendub/requirements.txt
uv pip install --python .analysis-venv/bin/python -r requirements/analysis.txt
uv pip install --python .separation-venv/bin/python -r requirements/separation.txt
uv sync --project vendor/mlx-indextts2 --extra v25 --frozen --python 3.11
echo "Environments ready."
