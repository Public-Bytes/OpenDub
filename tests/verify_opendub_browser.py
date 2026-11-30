"""Real browser upload-to-video verification against the running local app."""
import json
import sys
import argparse
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "run/opendub_verification"
BASE = "http://127.0.0.1:7861"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--file", type=Path, default=OUT / "three_speakers.mp4")
    parser.add_argument("--expect-overlap", action="store_true")
    args = parser.parse_args()
    errors = []
    seen = set()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1200}, device_scale_factor=1)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(BASE)
        page.wait_for_function("document.querySelectorAll('#language option').length === 5")
        if args.resume:
            job_id = json.loads((OUT / "browser_job.json").read_text())["id"]
            job = httpx.get(f"{BASE}/api/jobs/{job_id}").json()
            if job["status"] in ("failed", "cancelled", "interrupted"):
                page.wait_for_selector("#retry:not([hidden])")
                with page.expect_response(lambda response: response.url == BASE + f"/api/jobs/{job_id}/retry") as response:
                    page.locator("#retry").click()
                job = response.value.json()
        else:
            page.screenshot(path=str(OUT / "desktop_before_upload.png"), full_page=True)
            page.locator("#language").select_option("es")
            with page.expect_response(lambda response: response.url == BASE + "/api/jobs" and response.request.method == "POST") as response:
                page.locator("#file").set_input_files(str(args.file))
            job = response.value.json()
        job_id = job["id"]
        (OUT / "browser_job.json").write_text(json.dumps(job, indent=2))
        started = time.time()
        reloaded = False
        while time.time() - started < 900:
            state = httpx.get(f"{BASE}/api/jobs/{job_id}").json()
            stage = state.get("active_stage")
            if stage and stage not in seen:
                seen.add(stage)
                print(json.dumps({"stage": stage, "status": state["status"], "message": state["message"]}), flush=True)
                page.screenshot(path=str(OUT / f"stage_{stage}.png"), full_page=True)
            if not reloaded and state["status"] == "running":
                page.reload()
                page.wait_for_function("name => document.getElementById('filename').textContent === name", arg=args.file.name)
                reloaded = True
            if state["status"] == "complete":
                page.wait_for_selector("#player-wrap:not([hidden])", timeout=15000)
                page.wait_for_function("document.getElementById('player').readyState >= 1")
                page.evaluate("document.getElementById('player').muted = true; document.getElementById('player').play()")
                page.wait_for_function("document.getElementById('player').currentTime > 1")
                page.evaluate("document.getElementById('player').pause()")
                assert state["result"]["speakers"] == 3, state
                if args.expect_overlap:
                    plans = json.loads((ROOT / "run/opendub" / job_id / "plans.json").read_text())
                    assert any(p["separate"] for p in plans), "No overlap-recovery case was exercised"
                assert all(s["status"] == "complete" for s in state["stages"])
                assert not errors, errors
                assert httpx.get(f"{BASE}/api/jobs/{job_id}/files/subtitles").text.strip()
                range_result = httpx.get(f"{BASE}/api/jobs/{job_id}/files/video", headers={"Range": "bytes=0-1023"})
                assert range_result.status_code == 206 and len(range_result.content) == 1024
                page.screenshot(path=str(OUT / "desktop_complete.png"), full_page=True)
                page.set_viewport_size({"width": 390, "height": 844})
                page.screenshot(path=str(OUT / "mobile_complete.png"), full_page=True)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                result = {"job_id": job_id, "status": "passed", "result": state["result"],
                          "page_errors": errors, "reload_restored_job": reloaded,
                          "video_playback": True, "byte_range_streaming": True, "stages_observed": sorted(seen),
                          "unattended_run": not args.resume, "overlap_recovery_required": args.expect_overlap}
                (OUT / "browser_verification.json").write_text(json.dumps(result, indent=2))
                print(json.dumps(result), flush=True)
                browser.close()
                return
            if state["status"] in ("failed", "cancelled", "interrupted"):
                page.screenshot(path=str(OUT / "failure.png"), full_page=True)
                raise RuntimeError(json.dumps(state, indent=2))
            page.wait_for_timeout(2000)
        raise TimeoutError("Browser verification did not finish")


if __name__ == "__main__":
    main()
