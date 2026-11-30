import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from opendub import server
from opendub.common import create_subtitles, detected_language, parse_translation, subtract_intervals, write


@pytest.fixture
def client(tmp_path, monkeypatch):
    manager_type = server.Manager
    # API/queue tests never invoke model processes. The real pipeline is exercised separately.
    monkeypatch.setattr(manager_type, "work", lambda self: None)
    monkeypatch.setattr(server, "Manager", lambda: manager_type(tmp_path))
    with TestClient(server.app) as session:
        yield session


def upload(client, language="es", filename="clip.mp4", content=b"test video"):
    return client.post("/api/jobs", data={"language": language}, files={"video": (filename, content, "video/mp4")})


def test_language_and_file_validation(client):
    assert set(client.get("/api/config").json()["languages"]) == {"es", "en", "ja", "zh", "ar"}
    assert upload(client, "xx").status_code == 400
    assert upload(client, filename="notes.txt").status_code == 400
    assert upload(client, content=b"").status_code == 400
    assert client.get("/api/jobs").json() == []


def test_durable_job_cancel_and_resume(client):
    created = upload(client, filename="../my clip.mp4")
    assert created.status_code == 202
    job = created.json()
    assert job["filename"] == "my clip.mp4"
    assert job["status"] == "queued"
    assert len(job["stages"]) == 8
    assert client.get(f"/api/jobs/{job['id']}").json()["id"] == job["id"]
    cancelled = client.post(f"/api/jobs/{job['id']}/cancel").json()
    assert cancelled["status"] == "cancelled"
    resumed = client.post(f"/api/jobs/{job['id']}/retry").json()
    assert resumed["status"] == "queued"
    assert client.post(f"/api/jobs/{job['id']}/retry").status_code == 409


def test_video_byte_ranges_and_artifact_allowlist(client):
    job = upload(client).json()
    manager = client.app.state.manager
    folder = manager.folder(job["id"])
    video = bytes(range(256)) * 10
    (folder / "dubbed.mp4").write_bytes(video)
    assert client.get(f"/api/jobs/{job['id']}/files/video").status_code == 404
    manager.update(job["id"], status="complete")
    response = client.get(f"/api/jobs/{job['id']}/files/video", headers={"Range": "bytes=10-29"})
    assert response.status_code == 206
    assert response.content == video[10:30]
    assert client.get(f"/api/jobs/{job['id']}/files/request.json").status_code == 404
    assert client.get("/api/jobs/not-a-job").status_code == 404


def test_restart_preserves_completed_stages(tmp_path, monkeypatch):
    monkeypatch.setattr(server.Manager, "work", lambda self: None)
    job_id = "a" * 32
    write(tmp_path / job_id / "state.json", {"id": job_id, "status": "running", "stages": [{"id": "prepare", "status": "complete"}]})
    manager = server.Manager(tmp_path)
    try:
        state = manager.state(job_id)
        assert state["status"] == "interrupted"
        assert state["stages"][0]["status"] == "complete"
    finally:
        manager.shutdown()


def test_unrelated_site_cannot_start_processing(client):
    result = client.post("/api/jobs", headers={"Origin": "https://unrelated.example"})
    assert result.status_code == 403


def test_cancellation_stops_the_running_process_group(client):
    job = upload(client).json()
    manager = client.app.state.manager
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
    manager.process, manager.active_id = process, job["id"]
    manager.update(job["id"], status="running")
    try:
        result = client.post(f"/api/jobs/{job['id']}/cancel")
        assert result.json()["status"] == "cancelling"
        assert process.wait(timeout=5) < 0
    finally:
        if process.poll() is None:
            process.kill()
        manager.process, manager.active_id = None, None


def test_isolated_reference_intervals_exclude_other_speakers():
    assert subtract_intervals(0, 10, [(2, 3), (5, 7), (6, 8)]) == [(0, 2), (3, 5), (8, 10)]
    assert subtract_intervals(2, 3, [(0, 1), (4, 5)]) == [(2, 3)]
    assert subtract_intervals(2, 3, [(0, 10)]) == []


def test_model_language_and_translation_response_shapes():
    assert detected_language(["English"]) == "English"
    assert detected_language("Spanish") == "Spanish"
    assert detected_language([]) is None
    assert parse_translation('```json\n[{"id":"a","text":"Hola"}]\n```')[0]["text"] == "Hola"
    with pytest.raises(ValueError):
        parse_translation('No translation returned')


def test_subtitles_preserve_long_and_multilingual_text():
    english = "A long sentence with details, numbers 123, and names. " * 7
    japanese = "これは日本語の字幕です。" * 20
    cues = [{"id": "a", "start": 1.25, "end": 14.5, "text": english.strip()},
            {"id": "b", "start": 15, "end": 29, "text": japanese}]
    srt = create_subtitles(cues, "text")
    assert "00:00:01,250 -->" in srt
    assert "--> 00:00:29,000" in srt
    payload = "".join(line.strip() for line in srt.splitlines() if line and not line.isdigit() and "-->" not in line)
    assert payload.replace(" ", "") == (english + japanese).replace(" ", "")
    assert create_subtitles(cues, "text", True).startswith("WEBVTT\n\n00:00:01.250")
