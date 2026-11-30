#!/bin/bash
set -euo pipefail
repo_root="$(cd -- "$(dirname -- "$0")/.." && pwd)"
runtime_dir="$repo_root/vendor/mlx-indextts2"
patch_file="$repo_root/patches/mlx-indextts2.patch"
expected_revision=a7666367b8551656a2029ad75f259cb5e4936b3b
if [ "$(git -C "$runtime_dir" rev-parse HEAD)" != "$expected_revision" ]; then
  echo "Unexpected MLX runtime revision. Initialize the pinned submodule first." >&2
  exit 1
fi
if git -C "$runtime_dir" apply --reverse --check "$patch_file" >/dev/null 2>&1; then
  echo "OpenDub runtime patch is already applied."
else
  git -C "$runtime_dir" apply --check "$patch_file"
  git -C "$runtime_dir" apply "$patch_file"
  echo "Applied OpenDub native-duration and decoder patch."
fi
