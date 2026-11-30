"""Automatic model stages. Each runs in its existing, isolated Python environment."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import time
from pathlib import Path

from opendub.common import (ANALYSIS, FFMPEG, LANGUAGES, LANGUAGE_TAGS, NEMO, ROOT, SEP,
                              create_subtitles, detected_language, emit, overlap, parse_translation, read, subtract_intervals, write)


def command(args, log):
    with Path(log).open("a") as output:
        subprocess.run([str(a) for a in args], stdout=output, stderr=subprocess.STDOUT, check=True)


def probe(source):
    result = subprocess.run([str(FFMPEG), "-hide_banner", "-i", str(source)], capture_output=True, text=True)
    info = result.stderr
    duration = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", info)
    video = re.search(r"Video: (\w+)", info)
    if not duration or not video or "Audio:" not in info:
        raise ValueError("The file must contain a readable video track and an audio track.")
    h, m, s = map(float, duration.groups())
    return {"duration_seconds": h * 3600 + m * 60 + s, "video_codec": video[1]}


def prepare(folder, request):
    info = probe(request["source"])
    emit("prepare", .1, "Extracting source audio", duration_seconds=info["duration_seconds"])
    command([FFMPEG, "-v", "error", "-y", "-i", request["source"], "-map", "0:a:0", "-ac", "1", "-ar", "16000",
             "-c:a", "pcm_s16le", folder / "source.wav"], folder / "ffmpeg.log")
    import soundfile as sf
    info["audio_seconds"] = sf.info(folder / "source.wav").duration
    write(folder / "media.json", info)
    emit("prepare", 1, "Source audio ready", duration_seconds=info["duration_seconds"])


def split_turn(turn, audio, rate):
    import numpy as np
    start, end = turn["start"], turn["end"]
    pieces = []
    while end - start > 17.5:
        # Choose a quiet 20 ms window between 10 and 16 seconds into the turn.
        points = np.arange(start + 10, min(end - .5, start + 16), .02)
        energies = [float(np.mean(audio[round(t * rate):round((t + .02) * rate)] ** 2)) for t in points]
        cut = float(points[int(np.argmin(energies))])
        pieces.append({**turn, "start": start, "end": cut})
        start = cut
    pieces.append({**turn, "start": start, "end": end})
    return pieces


def speakers(folder, request):
    import soundfile as sf
    emit("speakers", None, "Discovering who speaks when")
    command([NEMO, "diarize", folder / "source.wav", "--model",
        ROOT / "nvidia-Nemotron-3-Diarization/Nemotron-3-Diarization.q8_0.gguf",
        "--device", "metal", "--preset", "v3-offline", "--format", "json", "--force", "-o", folder / "diarization.json"], folder / "diarization.log")
    audio, rate = sf.read(folder / "source.wav", dtype="float32")
    duration = len(audio) / rate
    turns = [{"start": max(0, float(t["start"])), "end": min(duration, float(t["end"])), "speaker": str(t["speaker"])}
             for t in read(folder / "diarization.json")["segments"] if float(t["end"]) - float(t["start"]) >= .08]
    turns = [t for t in turns if t["end"] > t["start"]]
    if not turns:
        raise ValueError("No speakers were detected in this video's audio.")
    # Join only a given speaker's very small diarizer gaps; other voices remain independent.
    joined = []
    for speaker in sorted({t["speaker"] for t in turns}):
        rows = sorted([t for t in turns if t["speaker"] == speaker], key=lambda t: t["start"])
        current = dict(rows[0])
        for turn in rows[1:]:
            if turn["start"] - current["end"] < .25:
                current["end"] = max(current["end"], turn["end"])
            else:
                joined.append(current)
                current = dict(turn)
        joined.append(current)
    plans = [piece for t in joined for piece in split_turn(t, audio, rate)]
    plans.sort(key=lambda t: (t["start"], t["speaker"]))
    for i, plan in enumerate(plans):
        plan["id"] = f"cue_{i:05d}"
        others = [t for t in turns if t["speaker"] != plan["speaker"] and overlap(plan, t) > .1]
        covered = sum(overlap(plan, t) for t in others)
        # Recover an overlapping secondary turn independently, without a hand-picked list.
        plan["separate"] = bool(others and covered > .45 * (plan["end"] - plan["start"])
                                 and any((t["end"] - t["start"]) > (plan["end"] - plan["start"]) for t in others))
    write(folder / "speaker_turns.json", turns)
    write(folder / "plans.json", plans)
    emit("speakers", 1, f"Found {len({t['speaker'] for t in turns})} speakers", speakers=len({t["speaker"] for t in turns}))


def separate(folder, request):
    import numpy as np
    import soundfile as sf
    import torch
    from scipy.signal import resample_poly
    # The compatibility adapter is already used by the verified overlap pipeline.
    from pipeline.separate_overlaps import SepformerSeparation
    torch.set_num_threads(4)
    model = SepformerSeparation.from_hparams(source=str(ROOT / "models/sepformer-libri2mix"),
        savedir=str(folder / "separation_model"), run_opts={"device": "cpu"})
    audio, rate = sf.read(folder / "source.wav", dtype="float32")
    plans = [p for p in read(folder / "plans.json") if p["separate"]]
    destination = folder / "separated"
    destination.mkdir(exist_ok=True)
    for index, plan in enumerate(plans):
        path = destination / f"{plan['id']}.wav"
        if path.exists():
            continue
        left, right = max(0, plan["start"] - 1.2), min(len(audio) / rate, plan["end"] + 1.2)
        crop = resample_poly(audio[round(left * rate):round(right * rate)], 1, 2)
        with torch.inference_mode():
            signals = model.separate_batch(torch.from_numpy(crop).unsqueeze(0))[0].numpy()
        if not np.isfinite(signals).all():
            raise RuntimeError("Overlap recovery produced nonfinite audio")
        a, b = round((plan["start"] - left) * 8000), round((plan["end"] - left) * 8000)
        contrasts = []
        for channel in range(2):
            inside = signals[a:b, channel]
            outside = np.concatenate((signals[:a, channel], signals[b:, channel]))
            contrasts.append(np.sqrt(np.mean(inside ** 2)) / max(1e-5, np.sqrt(np.mean(outside ** 2))) if len(outside) else 0)
        selected = signals[a:b, int(np.argmax(contrasts))]
        peak = float(np.max(np.abs(selected)))
        if peak > .9:
            selected = selected * (.9 / peak)
        sf.write(path, resample_poly(selected, 2, 1), 16000, subtype="FLOAT")
        emit("transcribe", .15 * (index + 1) / max(1, len(plans)), f"Recovered overlapping speech {index + 1}/{len(plans)}")


def transcribe(folder, request):
    import numpy as np
    import soundfile as sf
    plans = read(folder / "plans.json")
    if any(p["separate"] for p in plans):
        emit("transcribe", None, "Recovering overlapping speakers")
        subprocess.run([str(SEP), "-u", "-m", "opendub.stages", "--job", str(folder), "--stage", "separate"], cwd=ROOT, check=True)
    from mlx_audio.stt.utils import load_model
    model = load_model(ROOT / "Confucius4-R2T2-MLX-4bit")
    audio, rate = sf.read(folder / "source.wav", dtype="float32")
    completed = read(folder / "transcript.partial.json", [])
    done = {row["id"] for row in completed}
    for index, plan in enumerate(plans):
        if plan["id"] in done:
            continue
        isolated = folder / "separated" / f"{plan['id']}.wav"
        speech = sf.read(isolated, dtype="float32")[0] if isolated.exists() else audio[
            max(0, round((plan["start"] - .08) * rate)):min(len(audio), round((plan["end"] + .08) * rate))]
        text, language = "", None
        if len(speech) and np.sqrt(np.mean(speech ** 2)) > .0004:
            result = model.generate(speech, max_tokens=768)
            text, language = result.text.strip(), detected_language(result.language)
        completed.append({**plan, "text_source": text, "source_language": language,
                          "separated_path": str(isolated) if isolated.exists() else None})
        write(folder / "transcript.partial.json", completed)
        emit("transcribe", .15 + .85 * (index + 1) / len(plans), f"Transcribed {index + 1}/{len(plans)} speech cues", cues=index + 1)
    spoken = [row for row in completed if row["text_source"]]
    if not spoken:
        raise ValueError("No spoken words were found in the video.")
    write(folder / "transcript.json", sorted(spoken, key=lambda r: (r["start"], r["id"])))


def translate(folder, request):
    from mlx_lm import generate, load
    from mlx_lm.sample_utils import make_sampler
    cues = read(folder / "translation.partial.json", read(folder / "transcript.json"))
    language = LANGUAGES[request["language"]]
    for cue in cues:
        if (detected_language(cue.get("source_language")) or "").lower() in {language.lower(), request["language"]}:
            cue["text_target"] = cue["text_source"]
    pending = [c for c in cues if not c.get("text_target")]
    if pending:
        emit("translate", None, f"Loading local translator for {language}")
        model, tokenizer = load(str(ROOT / "models/Qwen3-4B-Instruct-2507-4bit"))
        def batch_translate(batch, attempt=0):
            records = [{"id": c["id"], "speaker": c["speaker"], "text": c["text_source"]} for c in batch]
            instruction = (f"Translate every text into natural spoken {language} for a video dub. "
                "Preserve the meaning, names, numbers, repetitions and speaker's tone. Do not summarize or omit words. "
                "Keep proper names and titles intact. Keep each item associated with its ID. "
                "The input may be in any language. Return ONLY a JSON array of objects with exactly keys id and text.\n" +
                json.dumps(records, ensure_ascii=False))
            prompt = tokenizer.apply_chat_template([{"role": "user", "content": instruction}], tokenize=False, add_generation_prompt=True)
            raw = generate(model, tokenizer, prompt=prompt, max_tokens=3072, sampler=make_sampler(temp=0))
            try:
                rows = parse_translation(raw)
                mapping = {str(r["id"]): str(r["text"]).strip() for r in rows}
                if len(rows) != len(batch) or set(mapping) != {c["id"] for c in batch} or not all(mapping.values()):
                    raise ValueError("Translation IDs or text are incomplete")
            except (ValueError, KeyError, TypeError) as exc:
                if len(batch) > 1:
                    middle = len(batch) // 2
                    batch_translate(batch[:middle])
                    batch_translate(batch[middle:])
                    return
                if attempt < 2:
                    batch_translate(batch, attempt + 1)
                    return
                raise RuntimeError(f"Translator could not complete {batch[0]['id']}: {exc}") from exc
            for cue in batch:
                cue["text_target"] = mapping[cue["id"]]
            write(folder / "translation.partial.json", cues)
            count = sum(bool(c.get("text_target")) for c in cues)
            emit("translate", count / len(cues), f"Translated {count}/{len(cues)} cues into {language}")
        for index in range(0, len(pending), 8):
            batch_translate(pending[index:index+8])
    write(folder / "translation.json", cues)


def subtitles(folder, request):
    cues = read(folder / "translation.json")
    for filename, key, vtt in (("source.srt", "text_source", False), ("translated.srt", "text_target", False),
                                ("translated.vtt", "text_target", True)):
        (folder / filename).write_text(create_subtitles(cues, key, vtt), encoding="utf-8")
    emit("subtitles", 1, "Source and translated subtitles ready")


def choose_references(folder):
    import numpy as np
    import soundfile as sf
    audio, rate = sf.read(folder / "source.wav", dtype="float32")
    turns = read(folder / "speaker_turns.json")
    cues = read(folder / "translation.json")
    refs = {}
    directory = folder / "voices"
    directory.mkdir(exist_ok=True)
    for speaker in sorted({c["speaker"] for c in cues}):
        clean = []
        for turn in [t for t in turns if t["speaker"] == speaker]:
            blockers = [(t["start"] - .08, t["end"] + .08) for t in turns if t["speaker"] != speaker]
            for start, end in subtract_intervals(turn["start"] + .08, turn["end"] - .08, blockers):
                if end - start >= .35:
                    signal = audio[round(start * rate):round(min(end, start + 10) * rate)]
                    if np.sqrt(np.mean(signal ** 2)) > .001:
                        clean.append((start, end))
        clean.sort(key=lambda span: span[1] - span[0], reverse=True)
        signals, windows, remaining = [], [], 10.0
        for start, end in clean:
            end = min(end, start + remaining)
            if end <= start or remaining < .1:
                break
            signals.append(audio[round(start * rate):round(end * rate)])
            windows.append({"start": start, "end": end, "kind": "isolated_original_speech"})
            remaining -= end - start
        if not signals or sum(map(len, signals)) / rate < .5:
            for cue in [c for c in cues if c["speaker"] == speaker and c.get("separated_path")]:
                signal, sr = sf.read(cue["separated_path"], dtype="float32")
                assert sr == rate
                signals.append(signal[:round(remaining * rate)])
                windows.append({"start": cue["start"], "end": cue["end"], "kind": "recovered_overlap"})
                remaining -= len(signals[-1]) / rate
                if remaining <= .1:
                    break
        if not signals or sum(map(len, signals)) < rate * .25:
            raise ValueError(f"Not enough audible speech to clone speaker {speaker}.")
        path = directory / f"speaker_{speaker}.wav"
        sf.write(path, np.concatenate(signals), rate, subtype="FLOAT")
        refs[speaker] = {"wav": str(path), "cache": str(path.with_suffix('.npz')), "windows": windows,
                         "reference_seconds": sum(map(len, signals)) / rate}
    write(folder / "references.json", refs)
    return refs


def voices(folder, request):
    refs = choose_references(folder)
    os.environ["INDEXTTS_W2V_BERT_DIR"] = str(ROOT / "vendor/index-tts/checkpoints/hf_cache/w2v-bert-2.0")
    os.environ["INDEXTTS_CAMPPLUS_PATH"] = str(ROOT / "vendor/index-tts/checkpoints/hf_cache/campplus_cn_common.bin")
    os.environ["MLX_INDEXTTS_TORCH_THREADS"] = "4"
    from mlx_indextts.generate_v25 import IndexTTSv25
    emit("voices", None, f"Preparing {len(refs)} original speaker voices")
    model = IndexTTSv25(str(ROOT / "models/IndexTTS-2.5-MLX-8bit"), device="mps", memory_limit_gb=10)
    for index, (speaker, ref) in enumerate(refs.items()):
        if not Path(ref["cache"]).exists():
            model.save_speaker(ref["wav"], ref["cache"])
        emit("voices", (index + 1) / len(refs), f"Cloned voice {index + 1}/{len(refs)}", speakers=len(refs))


def audible_bounds(audio, rate):
    import numpy as np
    width = max(1, round(.02 * rate))
    count = len(audio) // width
    if not count:
        raise ValueError("Generated speech is shorter than one audio frame")
    rms = np.sqrt(np.mean(audio[:count*width].reshape(count, width) ** 2, axis=1))
    active = np.flatnonzero(rms > .0015)
    if not len(active):
        raise ValueError("No audible generated speech")
    return active[0] * width / rate, (active[-1] + 1) * width / rate


def render(folder, request):
    import mlx.core as mx
    import numpy as np
    import soundfile as sf
    from mlx_indextts.generate_v25 import IndexTTSv25
    mx.set_cache_limit(1024 ** 3)
    cues = read(folder / "translation.json")
    refs = read(folder / "references.json")
    output = folder / "speech"
    output.mkdir(exist_ok=True)
    model = IndexTTSv25(str(ROOT / "models/IndexTTS-2.5-MLX-8bit"), device="cpu", memory_limit_gb=10)
    model.decoder_compute_dtype = mx.bfloat16
    model.s2mel_mlx.set_dtype(mx.bfloat16)
    model.bigvgan_mlx.set_dtype(mx.bfloat16)
    for ref in refs.values():
        features = model._process_reference_audio(ref["cache"])
        mx.eval(model._mlx_reference_features(features))
    assert model.semantic_model is None
    manifest = read(folder / "render.partial.json", [])
    completed = {row["id"] for row in manifest}
    total = sum(c["end"] - c["start"] for c in cues)
    started, new_audio = time.perf_counter(), 0.0
    for index, cue in enumerate(cues):
        if cue["id"] in completed:
            continue
        duration = cue["end"] - cue["start"]
        seed = 2500 + int(hashlib.sha256(cue["id"].encode()).hexdigest()[:7], 16)
        emit("render", sum(t["audio_seconds"] for t in manifest) / total, f"Rendering cue {index + 1}/{len(cues)}")
        before = time.perf_counter()
        audio = model.generate(cue["text_target"], refs[cue["speaker"]]["cache"], language=request["language"],
            target_duration_seconds=duration, interval_silence=0, segment_overlap_ms=0, diffusion_steps=8, seed=seed, speed=1)
        elapsed = time.perf_counter() - before
        if audio.ndim != 1 or not np.isfinite(audio).all():
            raise RuntimeError(f"Invalid generated waveform for {cue['id']}")
        rate = model.sample_rate
        if abs(len(audio) / rate - duration) > 256 / rate + .001:
            raise RuntimeError(f"Native duration mismatch for {cue['id']}")
        path = output / f"{cue['id']}.wav"
        sf.write(path, audio, rate, subtype="FLOAT")
        first, last = audible_bounds(audio, rate)
        offset = max(-cue["start"], (duration - first - last) / 2)
        boundary_error = max(abs(offset + first), abs(offset + last - duration))
        if boundary_error > 1:
            raise RuntimeError(f"Speech in {cue['id']} exceeds the one-second boundary tolerance ({boundary_error:.2f}s)")
        manifest.append({**cue, "path": str(path), "audio_seconds": len(audio) / rate, "seed": seed,
            "placement_offset_seconds": offset, "max_boundary_error_seconds": boundary_error,
            "wall_seconds": elapsed, "model_info": dict(model.last_generation_info)})
        write(folder / "render.partial.json", manifest)
        new_audio += len(audio) / rate
        done_audio = sum(t["audio_seconds"] for t in manifest)
        eta = max(0, total - done_audio) * (time.perf_counter() - started) / max(.01, new_audio)
        emit("render", min(1, done_audio / total), f"Rendered {len(manifest)}/{len(cues)} cues", eta_seconds=eta, cues=len(cues))
    write(folder / "render.json", {"turns": sorted(manifest, key=lambda t: (t["start"], t["id"])),
        "speaker_cache_entries": len(model._reference_cache), "reference_encoder_loaded_during_render": model.semantic_model is not None,
        "diffusion_steps": 8, "decoder_dtype": "bfloat16", "gpt_quantization_bits": 8})


def export(folder, request):
    import numpy as np
    import soundfile as sf
    media = read(folder / "media.json")
    rendered = read(folder / "render.json")
    cues = rendered["turns"]
    rate = 22050
    duration = max(media["duration_seconds"], media["audio_seconds"], max(t["start"] + t["placement_offset_seconds"] + t["audio_seconds"] for t in cues))
    mixed = np.zeros(round(duration * rate) + 1, dtype="float32")
    for cue in cues:
        signal, sr = sf.read(cue["path"], dtype="float32")
        assert sr == rate and np.isfinite(signal).all()
        pos = round((cue["start"] + cue["placement_offset_seconds"]) * rate)
        mixed[pos:pos+len(signal)] += signal
    sf.write(folder / "dub_raw_mix.wav", mixed, rate, subtype="FLOAT")
    reread, _ = sf.read(folder / "dub_raw_mix.wav", dtype="float32")
    if not np.array_equal(mixed, reread):
        raise RuntimeError("Raw audio verification failed")
    peak = float(np.max(np.abs(mixed)))
    gain = .97 / peak if peak > 1 else 1
    emit("export", .15, "Combining dubbed speech with your video")
    video_args = ["-c:v", "copy"] if media["video_codec"] == "h264" else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
    args = [FFMPEG, "-v", "error", "-y", "-i", request["source"], "-i", folder / "dub_raw_mix.wav", "-i", folder / "translated.srt",
        "-map", "0:v:0", "-map", "1:a:0", "-map", "2:s:0", *video_args, "-c:a", "aac", "-b:a", "192k",
        "-c:s", "mov_text", "-metadata:s:s:0", f"language={LANGUAGE_TAGS[request['language']]}", "-metadata:s:a:0", f"language={LANGUAGE_TAGS[request['language']]}"]
    if gain < 1:
        args += ["-af", f"volume={gain:.12f}"]
    args += ["-movflags", "+faststart", folder / "dubbed.mp4"]
    command(args, folder / "mux.log")
    emit("export", .8, "Checking the completed video")
    command([FFMPEG, "-v", "error", "-i", folder / "dubbed.mp4", "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"], folder / "validation.log")
    write(folder / "result.json", {"duration_seconds": media["duration_seconds"], "language": request["language"],
        "speakers": len({c["speaker"] for c in cues}), "cues": len(cues), "full_video_decodes": True,
        "raw_model_samples_preserved": True, "timing_dsp": False, "playback_gain": gain,
        "max_boundary_error_seconds": max(c["max_boundary_error_seconds"] for c in cues),
        "generation_wall_seconds": sum(c["wall_seconds"] for c in cues), "settings": {k:v for k,v in rendered.items() if k != "turns"},
        "timing_note": "Turn boundaries from speaker diarization; not word-level lip sync."})
    emit("export", 1, "Your dubbed video is ready")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--stage", choices=["prepare", "speakers", "separate", "transcribe", "translate", "subtitles", "voices", "render", "export"], required=True)
    args = parser.parse_args()
    folder = args.job.resolve()
    request = read(folder / "request.json")
    globals()[args.stage](folder, request)


if __name__ == "__main__":
    main()
