<p align="center">
  <img src="docs/images/opendub-icon.png" alt="OpenDub app icon" width="96" height="96">
</p>

<h1 align="center">OpenDub</h1>

<p align="center">
  <strong>Local video dubbing for Apple Silicon.</strong><br>
  Drop in a video and get it back dubbed in the original speakers' voices, with translated subtitles and live progress.
</p>

<p align="center">
  <a href="#quick-start"><strong>Quick start</strong></a> ·
  <a href="AGENTS.md">Agent setup</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="docs/setup.md">Setup guide</a> ·
  <a href="https://github.com/Public-Bytes/OpenDub/issues/new">Report a problem</a> ·
  <a href="#license">License</a>
</p>

---

OpenDub is a locally hosted dubbing app. **Choose the dubbing language, drop in a video, and download the dubbed video.** The app handles the rest and shows live progress through every stage. Once installed, video processing runs entirely on your Mac; no account or API key is needed.

OpenDub is free and open source under the [GNU Affero General Public License v3.0](LICENSE). Models and third-party components keep their own licenses.

## Highlights

- Automatically detects speakers and the source language.
- Transcribes speech, recovers overlapping secondary turns, and translates the transcript.
- Creates original-language and translated SRTs, plus browser captions.
- Clones each speaker from automatically selected audio in the uploaded video.
- Synthesizes dialogue with native duration budgets and places it on the source timeline.
- Exports an MP4 with dubbed audio and translated subtitles.
- Shows live stage progress, saves jobs, and supports cancellation and resume.

**The only user setting is the target language:** Spanish, English, Mandarin Chinese, Japanese, or Arabic. These are the five languages supported by the selected IndexTTS 2.5 checkpoint.

## Requirements

- An Apple Silicon Mac. 16 GB of unified memory is recommended.
- macOS with the Xcode Command Line Tools (`git`, `curl`).
- About 15 GB of free disk.
- Network access for the first install only.

Linux, Windows, CUDA, and Intel Macs are not supported.

## Quick start

```sh
git clone --recurse-submodules https://github.com/Public-Bytes/OpenDub.git
cd OpenDub
bash scripts/setup.sh     # environments, ~8 GB of models, native diarizer, checks, tests
bash scripts/start.sh     # starts the app and opens http://127.0.0.1:7861
```

Then choose a language and drop in a video. Uploading starts the pipeline automatically. Supported input extensions are MP4, MOV, MKV, WebM, AVI, and M4V; the local upload limit is 8 GB. A readable video track and audio track are required.

`scripts/start.sh` installs a per-user macOS background service: it keeps running after the terminal closes, starts at login, and restarts if the server exits. Use `bash scripts/start.sh --foreground` to run it in the terminal instead. Double-clicking **Start OpenDub.command** in Finder does the same as `scripts/start.sh`.

**Using an AI coding agent?** Point it at this repository and ask it to set up and start the app; [AGENTS.md](AGENTS.md) contains the exact steps and checks. See [Setup](docs/setup.md) for details and troubleshooting.

Model weights, native tools, Python environments, uploads, and generated media are intentionally excluded from Git.

## How it works

```mermaid
flowchart TD
    A[Upload video + target language] --> B[Extract source audio]
    B --> C[Identify speakers and speech turns]
    C --> D[Recover overlapping speech and transcribe]
    D --> E[Translate each cue]
    E --> F[Create source SRT, translated SRT and VTT]
    F --> G[Choose speaker references and encode voices once]
    G --> H[Generate dialogue using native duration budgets]
    H --> I[Mix raw speech on the timeline]
    I --> J[Mux MP4 and validate playback]
    J --> K[Video player + downloads]
```

| Stage | Implementation | Main result |
| --- | --- | --- |
| Prepare video | FFmpeg extracts mono 16 kHz audio | `source.wav`, `media.json` |
| Identify speakers | Nemotron 3 Diarization on Metal; long turns split at quiet boundaries | `speaker_turns.json`, `plans.json` |
| Transcribe speech | Local SepFormer for selected overlaps; Confucius4 R2T2 on MLX | `transcript.json` |
| Translate transcript | Local Qwen3 4B; validates returned cue IDs and retries malformed batches | `translation.json` |
| Create subtitles | Timed source/translated captions from cue text | `source.srt`, `translated.srt`, `translated.vtt` |
| Clone voices | Automatically chooses isolated source speech; encodes each speaker once | `references.json`, `voices/*.npz` |
| Render dialogue | Patched MLX IndexTTS 2.5, GPT 8-bit, bfloat16 decoder, eight diffusion steps | `speech/*.wav`, `render.json` |
| Export video | Raw speech mixing, muxing, full video decode check | `dubbed.mp4`, `result.json` |

See [Pipeline details](docs/pipeline.md) for reference selection, overlap handling, native timing, progress, and checkpoint behavior.

## Architecture

The FastAPI server provides the upload API, durable queue, streaming downloads, and Server-Sent Events. A single local worker processes jobs sequentially. Each model stage runs in an isolated subprocess so large models can release memory between stages. The UI uses plain HTML, CSS, and JavaScript, with no external frontend service.

```text
opendub/
  server.py             Upload API, queue, cancellation, SSE, artifact streaming
  controller.py         Stage orchestration and completed-stage checkpoints
  stages.py             Audio, model inference, subtitle and export stages
  common.py             Paths, languages, stage definitions and shared helpers
  static/               Browser interface
pipeline/
  separate_overlaps.py  SpeechBrain/Hugging Face compatibility adapter
vendor/mlx-indextts2/   Pinned upstream Git submodule
patches/               Tracked native timing and decoder changes
assets/models.json     Pinned model download manifest; no weight files
requirements/          Analysis and separation environment dependencies
scripts/               One-shot setup, start, model download, runtime patch, checks
tests/                 Focused API tests and real-browser verification
AGENTS.md              Setup and maintenance instructions for AI coding agents
```

## Current limits

Measured on an Apple M4 Mac with 16 GB unified memory: a one-minute, three-speaker clip with overlapping speech went from upload to finished MP4 in about two minutes, and a 30-minute program rendered its dialogue in roughly 1.4x real time once transcript, translation and voices were prepared. Runtime varies with hardware, speaker count, transcript length, overlap recovery and model start-up costs. The largest measured cue boundary error in these runs was 0.67 s.

The timing checks concern **audible turn boundaries**, not word-level lip sync. Machine transcription, translation, speaker attribution, and voice similarity can make mistakes. Separation handles two sources and can struggle with more complex overlap. Input-reference concatenation is allowed; generated speech is preserved without post-synthesis time stretching, cutting, or crossfading. The output is a speech dub: retaining the original music/ambience as a separate background stem is not implemented.

H.264 source video is copied during export. Other source codecs are converted to H.264 for browser playback. A constant playback gain may be applied to AAC to prevent overlapping voices from clipping; the raw float mix remains unchanged.

## Tests

After installing the environments:

```sh
uv pip install --python .web-venv/bin/python -r requirements/dev.txt
.web-venv/bin/python -m pytest -q tests/test_opendub.py
```

The nine focused tests cover upload validation, queue/cancel/resume behavior, process cancellation, restart recovery, byte-range downloads, artifact allowlisting, reference intervals, model response shapes, and subtitle preservation. See [Operations and verification](docs/operations.md) for the real-browser test, logs, artifacts, and recovery instructions.

## Documentation

- [Setup](docs/setup.md): requirements, the one-shot install, and troubleshooting.
- [Pipeline details](docs/pipeline.md): stages, reference selection, overlap handling, timing, and checkpoints.
- [Operations and verification](docs/operations.md): logs, artifacts, the real-browser test, and recovery.
- [Models and dependencies](docs/models.md): exact model IDs, revision pins, upstream references, and license notes.

## Models and licenses

The app uses separately licensed model weights and upstream runtime code. This repository does not relicense them.

- The `vendor/mlx-indextts2` runtime is a Git submodule under the MIT License; `patches/mlx-indextts2.patch` modifies that MIT-licensed code.
- Model weights are downloaded at setup time, are not redistributed here, and keep their own terms (for example the IndexTTS weights fall under the bilibili Model Use License Agreement). NeMo-Speech.cpp, FFmpeg, SpeechBrain and the Python dependencies also keep their own licenses.

Review those terms before any commercial or public deployment. [Models and dependencies](docs/models.md) lists the exact model IDs, revision pins, file locations, upstream references, and license notes.

## License

OpenDub's own code is released under the [GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0-only). Third-party components and downloaded models keep their own licenses, listed above and in [Models and dependencies](docs/models.md).
