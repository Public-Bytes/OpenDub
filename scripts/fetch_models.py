"""Explicit model installation; no weights are stored in Git."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="Show pinned assets without downloading")
    args = parser.parse_args()
    assets = json.loads((ROOT / "assets/models.json").read_text())
    if args.list:
        for asset in assets:
            print(f"{asset['purpose']}: {asset['repo_id']}@{asset['revision']} -> {asset['destination']}")
        return
    from huggingface_hub import snapshot_download
    for asset in assets:
        print(f"Downloading {asset['purpose']}: {asset['repo_id']}", flush=True)
        snapshot_download(repo_id=asset["repo_id"], revision=asset["revision"],
                          local_dir=ROOT / asset["destination"], allow_patterns=asset["allow_patterns"])
    print("Model downloads complete. Run scripts/check_setup.py to verify the installation.")


if __name__ == "__main__":
    main()
