"""Loopback-only upload UI, durable queue, cancellation and live progress."""
from __future__ import annotations

import asyncio
import json
import os
import queue
import signal
import subprocess
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from opendub.common import JOBS, LANGUAGES, ROOT, STAGES, read, write

TERMINAL = {"complete", "failed", "cancelled", "interrupted"}
ARTIFACTS = {"video": ("dubbed.mp4", "video/mp4"), "subtitles": ("translated.srt", "application/x-subrip"),
             "source-subtitles": ("source.srt", "application/x-subrip"),
             "captions": ("translated.vtt", "text/vtt"), "report": ("result.json", "application/json")}


def initial_stages():
    return [{"id": key, "label": label, "weight": weight, "status": "pending", "fraction": 0, "message": ""}
            for key, label, weight in STAGES]


class Manager:
    def __init__(self, root=JOBS):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.queue = queue.Queue()
        self.process = None
        self.active_id = None
        self.closed = False
        for path in self.root.glob("*/state.json"):
            state = read(path)
            if state["status"] not in TERMINAL:
                state.update(status="interrupted", finished_at=time.time(), message="App restarted. Resume to continue from saved stages.")
                write(path, state)
        self.thread = threading.Thread(target=self.work, daemon=True)
        self.thread.start()

    def folder(self, job_id):
        if len(job_id) != 32 or any(c not in "0123456789abcdef" for c in job_id):
            raise HTTPException(404, "Job not found")
        folder = self.root / job_id
        if not (folder / "state.json").exists():
            raise HTTPException(404, "Job not found")
        return folder

    def state(self, job_id):
        with self.lock:
            return read(self.folder(job_id) / "state.json")

    def update(self, job_id, **values):
        with self.lock:
            folder = self.folder(job_id)
            state = read(folder / "state.json")
            state.update(values, updated_at=time.time())
            write(folder / "state.json", state)
            return state

    def submit(self, job_id, filename, language, source):
        state = {"id": job_id, "filename": filename, "language": language, "language_name": LANGUAGES[language],
                 "status": "queued", "created_at": time.time(), "updated_at": time.time(),
                 "message": "Waiting for the local worker", "overall": 0, "stages": initial_stages()}
        folder = self.root / job_id
        write(folder / "request.json", {"id": job_id, "filename": filename, "language": language, "source": str(source)})
        write(folder / "state.json", state)
        self.queue.put(job_id)
        return state

    def progress(self, job_id, event):
        with self.lock:
            state = self.state(job_id)
            if state["status"] != "running":
                return
            stage = next((s for s in state["stages"] if s["id"] == event.get("stage")), None)
            if stage is None:
                return
            stage.update(status=event.get("stage_status", "running"), fraction=event.get("fraction"),
                         message=event.get("message", ""))
            if stage["status"] == "running":
                stage.setdefault("started_at", event.get("at", time.time()))
            if stage["status"] == "complete":
                stage["fraction"] = 1
                stage["finished_at"] = time.time()
            overall = sum(s["weight"] * (1 if s["status"] == "complete" else min(.999, max(0, s.get("fraction") or 0))) for s in state["stages"])
            fields = {k: event[k] for k in ("speakers", "cues", "duration_seconds", "eta_seconds", "error") if k in event}
            self.update(job_id, stages=state["stages"], overall=min(99.9, overall),
                        message=stage["message"], active_stage=stage["id"], **fields)

    def work(self):
        while True:
            job_id = self.queue.get()
            if job_id is None:
                return
            try:
                with self.lock:
                    if self.closed or self.state(job_id)["status"] != "queued":
                        continue
                    folder = self.folder(job_id)
                    state = self.state(job_id)
                    self.update(job_id, status="running", started_at=state.get("started_at") or time.time(),
                                resumed_at=time.time(), finished_at=None, message="Starting local pipeline", error=None)
                    self.active_id = job_id
                    self.process = subprocess.Popen([str(ROOT / ".web-venv/bin/python"), "-u", "-m", "opendub.controller", str(folder)],
                        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, bufsize=1, start_new_session=True)
                    process = self.process
                with (folder / "pipeline.log").open("a") as log:
                    for line in process.stdout:
                        log.write(line)
                        log.flush()
                        try:
                            event = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if event.get("type") == "progress":
                            self.progress(job_id, event)
                    code = process.wait()
                with self.lock:
                    current = self.state(job_id)
                    if current["status"] == "cancelling":
                        self.update(job_id, status="cancelled", finished_at=time.time(), message="Cancelled. Completed stages are saved.", eta_seconds=None)
                    elif current["status"] == "interrupted":
                        pass
                    elif code == 0 and (folder / "result.json").exists():
                        result = read(folder / "result.json")
                        self.update(job_id, status="complete", finished_at=time.time(), overall=100,
                                    message="Your dubbed video is ready", result=result, eta_seconds=0)
                    else:
                        self.update(job_id, status="failed", finished_at=time.time(),
                                    message="Pipeline stopped. Resume to retry the current stage.", eta_seconds=None,
                                    error=current.get("error") or (folder / "pipeline.log").read_text()[-2500:])
                    self.process = None
                    self.active_id = None
            except Exception as exc:
                self.update(job_id, status="failed", finished_at=time.time(), message=str(exc), error=str(exc))
            finally:
                self.queue.task_done()

    def cancel(self, job_id):
        with self.lock:
            state = self.state(job_id)
            if state["status"] in TERMINAL:
                return state
            if state["status"] == "queued":
                return self.update(job_id, status="cancelled", finished_at=time.time(), message="Cancelled before starting")
            self.update(job_id, status="cancelling", message="Stopping local processing…")
            if self.active_id == job_id and self.process:
                process = self.process
                self.signal_group(process, signal.SIGTERM)
                threading.Thread(target=self.force_stop, args=(process,), daemon=True).start()
            return self.state(job_id)

    @staticmethod
    def signal_group(process, sig):
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            pass

    def force_stop(self, process):
        try:
            process.wait(timeout=12)
        except subprocess.TimeoutExpired:
            self.signal_group(process, signal.SIGKILL)

    def retry(self, job_id):
        with self.lock:
            state = self.state(job_id)
            if state["status"] not in ("failed", "cancelled", "interrupted"):
                raise HTTPException(409, "This job cannot be resumed now")
            for stage in state["stages"]:
                if stage["status"] != "complete":
                    stage.update(status="pending", fraction=0)
            state = self.update(job_id, status="queued", finished_at=None, error=None, stages=state["stages"],
                                message="Queued to resume from saved progress")
            self.queue.put(job_id)
            return state

    def shutdown(self):
        with self.lock:
            self.closed = True
            if self.process and self.active_id:
                self.update(self.active_id, status="interrupted", finished_at=time.time(), message="App stopped. Resume to continue.")
                self.signal_group(self.process, signal.SIGTERM)
                self.force_stop(self.process)
            self.queue.put(None)


@asynccontextmanager
async def lifespan(app):
    app.state.manager = Manager()
    yield
    app.state.manager.shutdown()


app = FastAPI(title="OpenDub", lifespan=lifespan)


@app.middleware("http")
async def local_requests(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD", "OPTIONS") and origin:
        if urlsplit(origin).netloc != request.headers.get("host"):
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": "Upload from the local app window"}, status_code=403)
    return await call_next(request)


@app.get("/api/config")
def config():
    return {"languages": LANGUAGES, "stages": [{"id": s, "label": l} for s, l, _ in STAGES]}


@app.get("/api/jobs")
def jobs(request: Request):
    manager = request.app.state.manager
    with manager.lock:
        return sorted([read(p) for p in manager.root.glob("*/state.json")], key=lambda s: s["created_at"], reverse=True)


@app.post("/api/jobs", status_code=202)
async def upload(request: Request, video: UploadFile = File(...), language: str = Form(...)):
    if language not in LANGUAGES:
        raise HTTPException(400, "Choose a supported dubbing language")
    suffix = Path(video.filename or "").suffix.lower()
    if suffix not in {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}:
        raise HTTPException(400, "Choose an MP4, MOV, MKV, WebM, AVI or M4V video")
    manager = request.app.state.manager
    job_id = uuid.uuid4().hex
    folder = manager.root / job_id
    folder.mkdir()
    source = folder / ("input" + suffix)
    size = 0
    try:
        with source.open("wb") as output:
            while chunk := await video.read(4 * 1024 * 1024):
                size += len(chunk)
                if size > 8 * 1024 ** 3:
                    raise HTTPException(413, "Video is larger than the 8 GB local upload limit")
                output.write(chunk)
        if not size:
            raise HTTPException(400, "The video file is empty")
        return manager.submit(job_id, Path(video.filename).name, language, source)
    except BaseException:
        source.unlink(missing_ok=True)
        if not (folder / "state.json").exists():
            folder.rmdir()
        raise
    finally:
        await video.close()


@app.get("/api/jobs/{job_id}")
def status(job_id: str, request: Request):
    return request.app.state.manager.state(job_id)


@app.get("/api/jobs/{job_id}/events")
async def events(job_id: str, request: Request):
    manager = request.app.state.manager
    manager.folder(job_id)
    async def stream():
        previous = None
        while not await request.is_disconnected():
            state = manager.state(job_id)
            encoded = json.dumps(state, ensure_ascii=False)
            if encoded != previous:
                yield f"data: {encoded}\n\n"
                previous = encoded
            else:
                yield ": heartbeat\n\n"
            if state["status"] in TERMINAL:
                break
            await asyncio.sleep(1)
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/jobs/{job_id}/cancel")
def cancel(job_id: str, request: Request):
    return request.app.state.manager.cancel(job_id)


@app.post("/api/jobs/{job_id}/retry")
def retry(job_id: str, request: Request):
    return request.app.state.manager.retry(job_id)


@app.get("/api/jobs/{job_id}/files/{artifact}")
def artifact(job_id: str, artifact: str, request: Request, download: bool = False):
    manager = request.app.state.manager
    folder = manager.folder(job_id)
    if artifact not in ARTIFACTS:
        raise HTTPException(404, "File not found")
    filename, mime = ARTIFACTS[artifact]
    path = folder / filename
    if not path.exists() or (artifact == "video" and manager.state(job_id)["status"] != "complete"):
        raise HTTPException(404, "File is not ready yet")
    return FileResponse(path, media_type=mime, filename=filename if download else None)


app.mount("/", StaticFiles(directory=ROOT / "opendub/static", html=True), name="web")
