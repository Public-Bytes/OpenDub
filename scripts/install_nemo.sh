#!/bin/bash
# Download, checksum-verify and unpack the pinned NeMo-Speech.cpp Metal build
# used for speaker diarization.
set -euo pipefail
repo_root="$(cd -- "$(dirname -- "$0")/.." && pwd)"
version=0.2.0
name="nemo-speech-${version}-macos-aarch64-metal"
base="https://github.com/NVIDIA/NeMo-Speech.cpp/releases/download/v${version}"
expected_sha256=5cb02ba7c04f0b5585ce5cde9c830be5f0b7dfb4c83083c500109c381b4f2da9
destination="$repo_root/tools/nemo-speech"
binary="$destination/$name/bin/nemo-speech"

if [ -x "$binary" ]; then
  echo "NeMo-Speech.cpp ${version} is already installed."
  exit 0
fi
mkdir -p "$destination"
cd "$destination"
echo "Downloading NeMo-Speech.cpp ${version} (macOS arm64, Metal)..."
curl --fail --location --silent --show-error -o "$name.tar.gz" "$base/$name.tar.gz"
actual_sha256="$(shasum -a 256 "$name.tar.gz" | awk '{print $1}')"
if [ "$actual_sha256" != "$expected_sha256" ]; then
  echo "Checksum mismatch for $name.tar.gz (got $actual_sha256)." >&2
  rm -f "$name.tar.gz"
  exit 1
fi
tar -xzf "$name.tar.gz"
rm -f "$name.tar.gz"
# Downloaded with curl, so Gatekeeper quarantine is normally absent; clear it if present.
xattr -dr com.apple.quarantine "$name" 2>/dev/null || true
test -x "$binary"
echo "Installed $binary"
