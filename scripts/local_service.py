"""Manage OpenDub as a per-user macOS launchd service."""
from __future__ import annotations

import argparse
import json
import os
import plistlib
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABEL = "com.opendub.server"
DOMAIN = f"gui/{os.getuid()}"
TARGET = f"{DOMAIN}/{LABEL}"
PLIST = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
LOGS = Path.home() / "Library/Logs/OpenDub"
URL = "http://127.0.0.1:7861"


def launchctl(*arguments):
    return subprocess.run(["/bin/launchctl", *arguments], capture_output=True, text=True)


def healthy():
    try:
        with urllib.request.urlopen(URL + "/api/config", timeout=2) as response:
            config = json.load(response)
        return set(config.get("languages", {})) == {"en", "es", "ja", "zh", "ar"}
    except (OSError, ValueError):
        return False


def configuration():
    return {
        "Label": LABEL,
        "ProgramArguments": [str(ROOT / ".web-venv/bin/python"), "-m", "uvicorn", "opendub.server:app",
                             "--host", "127.0.0.1", "--port", "7861"],
        "WorkingDirectory": str(ROOT),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 5,
        "ProcessType": "Background",
        "ExitTimeOut": 30,
        "EnvironmentVariables": {"PYTHONUNBUFFERED": "1", "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
        "StandardOutPath": str(LOGS / "server.log"),
        "StandardErrorPath": str(LOGS / "server.error.log"),
    }


def start(restart=False):
    python = ROOT / ".web-venv/bin/python"
    if not python.exists():
        raise RuntimeError("The web environment is missing. Run: bash scripts/setup.sh")
    registered = launchctl("print", TARGET).returncode == 0
    if not registered and healthy():
        print(f"OpenDub is already responding at {URL}. Stop that manual server before installing background management.")
        return
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    wanted = configuration()
    previous = plistlib.loads(PLIST.read_bytes()) if PLIST.exists() else None
    if registered and previous != wanted and not restart:
        raise RuntimeError("The installed service uses different paths. Run this command with restart to replace it.")
    if not registered or previous != wanted:
        PLIST.write_bytes(plistlib.dumps(wanted))
        PLIST.chmod(0o600)
    if registered and restart:
        result = launchctl("bootout", TARGET)
        if result.returncode:
            raise RuntimeError(result.stderr.strip())
        registered = False
    if not registered:
        launchctl("enable", TARGET)
        result = launchctl("bootstrap", DOMAIN, str(PLIST))
        if result.returncode:
            raise RuntimeError(f"Could not load the background service: {result.stderr.strip()}")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if healthy():
            print(f"OpenDub is running at {URL}")
            print("It starts at login and restarts automatically if the server exits.")
            return
        time.sleep(.5)
    detail = (LOGS / "server.error.log").read_text()[-2500:] if (LOGS / "server.error.log").exists() else ""
    if not detail.strip():
        detail = ("No server error has been written. If macOS is showing a Python folder-access prompt, "
                  "allow access to the folder containing this app, then run start again. "
                  "A project in Downloads needs that macOS privacy permission for background execution.")
    raise RuntimeError(f"The background service did not become ready. Check {LOGS}.\n{detail}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["start", "stop", "restart", "status", "uninstall"])
    parser.add_argument("--open", action="store_true", help="Open the browser after the server is ready")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("This service manager requires macOS.")
    try:
        if args.action in {"start", "restart"}:
            start(restart=args.action == "restart")
            if args.open:
                webbrowser.open(URL)
        elif args.action in {"stop", "uninstall"}:
            if launchctl("print", TARGET).returncode == 0:
                result = launchctl("bootout", TARGET)
                if result.returncode:
                    raise RuntimeError(result.stderr.strip())
            if args.action == "uninstall":
                PLIST.unlink(missing_ok=True)
            print("OpenDub background service stopped." if args.action == "stop" else "OpenDub background service uninstalled.")
        else:
            result = launchctl("print", TARGET)
            print(f"Managed service: {'loaded' if result.returncode == 0 else 'not loaded'}")
            print(f"HTTP: {'ready' if healthy() else 'unavailable'} ({URL})")
            print(f"Logs: {LOGS}")
    except (OSError, ValueError, RuntimeError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
