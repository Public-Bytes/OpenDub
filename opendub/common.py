from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JOBS = ROOT / "run/opendub"
LANGUAGES = {"es": "Spanish", "en": "English", "zh": "Mandarin Chinese", "ja": "Japanese", "ar": "Arabic"}
LANGUAGE_TAGS = {"es": "spa", "en": "eng", "zh": "zho", "ja": "jpn", "ar": "ara"}
STAGES = [
    ("prepare", "Prepare video", 3),
    ("speakers", "Identify speakers", 6),
    ("transcribe", "Transcribe speech", 10),
    ("translate", "Translate transcript", 14),
    ("subtitles", "Create subtitles", 1),
    ("voices", "Clone speaker voices", 6),
    ("render", "Render dubbed dialogue", 55),
    ("export", "Export video", 5),
]
ANALYSIS = ROOT / ".analysis-venv/bin/python"
MLX = ROOT / "vendor/mlx-indextts2/.venv/bin/python"
SEP = ROOT / ".separation-venv/bin/python"
NEMO = ROOT / "tools/nemo-speech/nemo-speech-0.2.0-macos-aarch64-metal/bin/nemo-speech"
FFMPEG = next((ROOT / ".analysis-venv/lib/python3.11/site-packages/imageio_ffmpeg/binaries").glob("ffmpeg-*"))


def read(path, default=None):
    return json.loads(Path(path).read_text()) if Path(path).exists() else default


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def emit(stage, fraction=None, message="", **values):
    print(json.dumps({"type": "progress", "stage": stage, "fraction": fraction,
                      "message": message, "at": time.time(), **values}, ensure_ascii=False), flush=True)


def overlap(a, b):
    return max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))


def parse_translation(raw):
    clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
    if not clean.startswith("["):
        start, end = clean.find("["), clean.rfind("]")
        if start < 0 or end < start:
            raise ValueError("Translator did not return a JSON array")
        clean = clean[start:end + 1]
    result = json.loads(clean)
    if not isinstance(result, list):
        raise ValueError("Translator response must be an array")
    return result


def detected_language(value):
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    return value if isinstance(value, str) else None


def subtract_intervals(start, end, blockers):
    intervals = [(start, end)]
    for left, right in sorted(blockers):
        intervals = [(a, b) for x, y in intervals
                     for a, b in ((x, min(y, left)), (max(x, right), y)) if b > a]
    return intervals


def srt_time(seconds, vtt=False):
    value = max(0, round(seconds * 1000))
    hours, value = divmod(value, 3600000)
    minutes, value = divmod(value, 60000)
    secs, millis = divmod(value, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02}{'.' if vtt else ','}{millis:03}"


def subtitle_parts(text, width=76):
    # Break on punctuation/word boundaries, including scripts without spaces.
    tokens = re.findall(r"\S+\s*", text.strip())
    parts, current = [], ""
    for token in tokens:
        while len(token) > width:
            if current.strip():
                parts.append(current.strip())
                current = ""
            parts.append(token[:width].strip())
            token = token[width:]
        if len(current) + len(token) > width and current.strip():
            parts.append(current.strip())
            current = ""
        current += token
    if current.strip():
        parts.append(current.strip())
    return parts or [text.strip()]


def create_subtitles(cues, key, vtt=False):
    lines = ["WEBVTT", ""] if vtt else []
    counter = 1
    for cue in sorted(cues, key=lambda r: (r["start"], r["id"])):
        parts = subtitle_parts(cue[key])
        total = sum(len(part) for part in parts)
        cursor = cue["start"]
        for index, part in enumerate(parts):
            end = cue["end"] if index == len(parts) - 1 else cursor + (cue["end"] - cue["start"]) * len(part) / max(1, total)
            if not vtt:
                lines.append(str(counter))
            lines.extend([f"{srt_time(cursor, vtt)} --> {srt_time(end, vtt)}", part, ""])
            counter += 1
            cursor = end
    return "\n".join(lines) + "\n"
