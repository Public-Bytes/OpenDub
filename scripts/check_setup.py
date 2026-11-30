"""Check expected local dependencies without loading models or starting jobs."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    required = [
        ".web-venv/bin/python", ".analysis-venv/bin/python", ".separation-venv/bin/python",
        "vendor/mlx-indextts2/.venv/bin/python",
        "tools/nemo-speech/nemo-speech-0.2.0-macos-aarch64-metal/bin/nemo-speech",
        "Confucius4-R2T2-MLX-4bit/config.json",
        "nvidia-Nemotron-3-Diarization/Nemotron-3-Diarization.q8_0.gguf",
        "models/Qwen3-4B-Instruct-2507-4bit/config.json",
        "models/IndexTTS-2.5-MLX-8bit/config.yaml",
        "models/IndexTTS-2.5-MLX-8bit/model_manifest.json",
        "models/sepformer-libri2mix/hyperparams.yaml",
        "vendor/index-tts/checkpoints/hf_cache/w2v-bert-2.0/model.safetensors",
        "vendor/index-tts/checkpoints/hf_cache/campplus_cn_common.bin",
    ]
    required += [f"models/IndexTTS-2.5-MLX-8bit/{name}.safetensors" for name in ("gpt", "codec", "s2mel", "bigvgan")]
    required += [f"models/sepformer-libri2mix/{name}.ckpt" for name in ("encoder", "decoder", "masknet")]
    missing = [name for name in required if not (ROOT / name).is_file() or (ROOT / name).stat().st_size == 0]
    for directory in ("Confucius4-R2T2-MLX-4bit", "models/Qwen3-4B-Instruct-2507-4bit"):
        if not list((ROOT / directory).glob("*.safetensors")):
            missing.append(f"{directory}/*.safetensors")
    ffmpeg_dir = ROOT / ".analysis-venv/lib/python3.11/site-packages/imageio_ffmpeg/binaries"
    if not list(ffmpeg_dir.glob("ffmpeg-*")):
        missing.append(str(ffmpeg_dir.relative_to(ROOT)) + "/ffmpeg-*")
    runtime = ROOT / "vendor/mlx-indextts2/mlx_indextts/generate_v25.py"
    if not runtime.exists() or "target_duration_seconds" not in runtime.read_text():
        missing.append("Patched MLX native duration API; run scripts/apply_runtime_patch.sh")
    if missing:
        print("Setup incomplete:")
        for name in missing:
            print(f"  MISSING {name}")
        return 1
    print("Expected environments, native executable, model files and patched duration API are present.")
    print("This is a file preflight, not a model inference or video quality test.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
