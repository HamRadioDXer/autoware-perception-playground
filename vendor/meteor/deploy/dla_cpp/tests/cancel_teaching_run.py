#!/usr/bin/env python3
"""Bounded cooperative-cancellation acceptance for trusted course assets."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import time


def main():
    parser = argparse.ArgumentParser()
    for name in ("binary", "assets", "scene", "output", "raw-cache", "lock"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    command = ["flock", "-n", "-F", str(args.lock), str(args.binary),
               "--assets", str(args.assets), "--scene", str(args.scene),
               "--output", str(args.output), "--raw-cache", str(args.raw_cache),
               "--mode", "baseline"]
    with (args.output / "process.log").open("w") as log:
        proc = subprocess.Popen(command, stdout=log, stderr=log, start_new_session=True)
        deadline = time.monotonic() + 20
        try:
            while time.monotonic() < deadline:
                assert proc.poll() is None, "Native process exited before cancellation"
                live = args.output / "live.json"
                if live.exists() and json.loads(live.read_text()).get("completed_frames", 0) >= 1:
                    break
                time.sleep(.05)
            else:
                raise AssertionError("No complete frame within 20 seconds")
            cancelled = time.monotonic()
            os.killpg(proc.pid, signal.SIGTERM)
            code = proc.wait(timeout=10)
            result = json.loads((args.output / "native_result.json").read_text())
            assert code == 130 and result["status"] == "cancelled"
            assert 0 < result["completed_frames"] < result["total_frames"]
            report = {"success": True, "exit_code": code,
                      "cancel_to_exit_s": time.monotonic() - cancelled,
                      "completed_frames": result["completed_frames"],
                      "total_frames": result["total_frames"]}
            (args.output / "cancellation_acceptance.json").write_text(json.dumps(report, indent=2))
            print(json.dumps(report))
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()


if __name__ == "__main__":
    main()
