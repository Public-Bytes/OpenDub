# Models and dependencies

Model weights are downloaded separately. `assets/models.json` records the exact Hugging Face revisions of the locally used assets, their installation paths, and selected filenames. The downloader does not upload videos or contact a remote inference service.

| Component | Model/runtime | Local location |
| --- | --- | --- |
| Diarization | [NVIDIA Nemotron 3 Diarization](https://huggingface.co/nvidia/Nemotron-3-Diarization), Q8 GGUF | `nvidia-Nemotron-3-Diarization/` |
| Native diarizer | [NeMo-Speech.cpp v0.2.0](https://github.com/NVIDIA/NeMo-Speech.cpp/releases/tag/v0.2.0), macOS arm64 Metal | `tools/nemo-speech/nemo-speech-0.2.0-macos-aarch64-metal/` |
| ASR | [Confucius4 R2T2, MLX 4-bit](https://huggingface.co/selcukkubur/Confucius4-R2T2-mlx-4bit) | `Confucius4-R2T2-MLX-4bit/` |
| Translation | [Qwen3 4B Instruct 2507, MLX 4-bit](https://huggingface.co/mlx-community/Qwen3-4B-Instruct-2507-4bit) | `models/Qwen3-4B-Instruct-2507-4bit/` |
| Voice synthesis | [IndexTTS 2.5, MLX GPT 8-bit conversion](https://huggingface.co/vanch007/mlx-indextts2-2.5-8bit) | `models/IndexTTS-2.5-MLX-8bit/` |
| Synthesis runtime | [vanch007/mlx-indextts2](https://github.com/vanch007/mlx-indextts2), pinned submodule plus local patch | `vendor/mlx-indextts2/` |
| Overlap recovery | [SpeechBrain SepFormer Libri2Mix](https://huggingface.co/speechbrain/sepformer-libri2mix) | `models/sepformer-libri2mix/` |
| Semantic voice encoder | [Facebook W2V-BERT 2.0](https://huggingface.co/facebook/w2v-bert-2.0) | `vendor/index-tts/checkpoints/hf_cache/w2v-bert-2.0/` |
| Speaker voice encoder | [FunASR CAMPPlus](https://huggingface.co/funasr/campplus), `campplus_cn_common.bin` | `vendor/index-tts/checkpoints/hf_cache/` |

## Runtime changes retained in this repository

The upstream submodule commit is `a7666367b8551656a2029ad75f259cb5e4936b3b`. `patches/mlx-indextts2.patch` preserves changes to six runtime files:

- Absolute native spectrogram frame budgets before waveform synthesis, with per-segment frame allocation and timing metadata.
- Decoder calculation dtype control and component timing. The app selects bfloat16; the earlier true float16 trial produced invalid audio and was rejected.
- Input-compatible mask and anti-alias filter dtypes to avoid unintended float32 promotion.
- Loading the local CAMPPlus path and failing explicitly on bad/missing weights, rather than continuing with a randomly initialized speaker encoder.

The patch also contains an optional decoder prompt-length limit. The app does not enable that option: it uses the full saved reference conditioning. No extra language, seed, quality, or model knobs are exposed in the UI.

The converted model's manifest identifies the source IndexTTS 2.5 revision as `d0aa86e75bb6f3437f3831e95056fa72842d89ef` and converter revision as `d383ef00cacf44750ba2f7d2c014b5c0c3d67266`. The conversion's Hugging Face revision is a separate pin, recorded in the asset manifest.

## Licenses and attribution

Keep upstream runtime license/notice files with its submodule and retain the downloaded model cards and license files. Converted models retain relevant original-model terms; an MLX conversion is not a replacement license. Review the linked model cards and their linked original licenses for deployment conditions. This repository does not redistribute model weights or provide a new license over them.

NeMo-Speech.cpp, the speech/translation models, IndexTTS, BigVGAN and its other components, W2V-BERT, CAMPPlus, SpeechBrain, and FFmpeg can have different license terms. The original [IndexTTS project](https://github.com/index-tts/index-tts) and each model's downloaded license remain the references for those components.
