"""One isolated subprocess per model stage, with resumable checkpoints."""
import argparse
import os
import subprocess
import sys
import time

from opendub.common import ANALYSIS, MLX, ROOT, STAGES, emit, read, write


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("job")
    args = parser.parse_args()
    from pathlib import Path
    folder = Path(args.job).resolve()
    checkpoints = read(folder / "checkpoints.json", {})
    keep_awake = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
    try:
        for stage, label, _ in STAGES:
            if checkpoints.get(stage, {}).get("complete"):
                emit(stage, 1, f"{label} complete", stage_status="complete", resumed=True)
                continue
            emit(stage, None, f"{label}…", stage_status="running")
            started = time.time()
            python = MLX if stage in ("voices", "render") else ANALYSIS
            command = [str(python), "-u", "-m", "opendub.stages", "--job", str(folder), "--stage", stage]
            with (folder / f"{stage}.log").open("a") as log:
                process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, text=True, bufsize=1,
                    env=dict(os.environ, TOKENIZERS_PARALLELISM="false", OMP_NUM_THREADS="4", MKL_NUM_THREADS="4"))
                for line in process.stdout:
                    log.write(line)
                    log.flush()
                    if line.startswith('{"type": "progress"'):
                        print(line.rstrip(), flush=True)
                code = process.wait()
            if code:
                tail = (folder / f"{stage}.log").read_text()[-3500:]
                emit(stage, None, f"{label} failed", stage_status="failed", error=tail)
                raise SystemExit(code)
            checkpoints[stage] = {"complete": True, "started_at": started,
                                  "wall_seconds": time.time() - started}
            write(folder / "checkpoints.json", checkpoints)
            emit(stage, 1, f"{label} complete", stage_status="complete")
        print('{"type":"complete"}', flush=True)
    finally:
        keep_awake.terminate()


if __name__ == "__main__":
    main()
