#!/usr/bin/env python3
"""Exercise the real local front panel and retain screenshots for review.

Run this driver and the UI in the same network namespace. The driver checks
HTTP/input/clean shutdown; the captured LCD images establish the guest result.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "candidate", "seed", "out"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--library-path", type=Path)
    args = parser.parse_args()
    command = [sys.executable, str(Path(__file__).with_name("ui.py")), "--port", "0"]
    for name in ("binary", "candidate", "seed", "out", "library_path"):
        value = getattr(args, name)
        if value:
            command += ["--" + name.replace("_", "-"), str(value.resolve())]
    report = {"schema": "aspex.ui-smoke.v1", "screenshots": [], "rss_samples": []}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    stop_sample = threading.Event()
    process = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
    ready = token = None
    sampler = None
    try:
        line = process.stdout.readline()
        if not line:
            raise RuntimeError("UI exited before reporting readiness")
        ready = json.loads(line)
        url = ready["url"]

        def get(path):
            with opener.open(url + path, timeout=10) as response:
                return response.read()

        document = get("").decode()
        token = re.search(r'const token="([0-9a-f]+)"', document).group(1)

        def post(path, data):
            request = urllib.request.Request(
                url + path,
                data=json.dumps(data).encode(),
                headers={"Content-Type": "application/json", "X-Aspex-Token": token},
                method="POST",
            )
            with opener.open(request, timeout=90) as response:
                return json.loads(response.read())

        pid = json.loads((args.out / "session.json").read_text())["owned_pid"]

        def sample():
            start = time.monotonic()
            while not stop_sample.is_set():
                try:
                    status = Path(f"/proc/{pid}/status").read_text()
                    rss = int(re.search(r"VmRSS:\s+(\d+) kB", status).group(1))
                    report["rss_samples"].append(
                        {"seconds": round(time.monotonic() - start, 3), "KiB": rss}
                    )
                except (OSError, AttributeError):
                    pass
                stop_sample.wait(0.5)

        sampler = threading.Thread(target=sample, daemon=True)
        sampler.start()

        def capture(name):
            data = get("screen.png")
            (args.out / name).write_bytes(data)
            report["screenshots"].append({"path": name, "sha256": hashlib.sha256(data).hexdigest()})
            print(
                json.dumps(
                    {"captured": str(args.out / name), "status": json.loads(get("api/status"))}
                ),
                flush=True,
            )

        report["initial_status"] = json.loads(get("api/status"))
        capture("http-before.png")
        post("api/input", {"kind": "key", "key": "esc"})
        post("api/input", {"kind": "text", "text": "ASPEX(1,2,3)", "enter": True})
        started = time.monotonic()
        for deadline in (3, 8, 15, 30):
            time.sleep(max(0, started + deadline - time.monotonic()))
            capture(f"native-after-{deadline}s.png")
            if not json.loads(get("api/status"))["running"]:
                raise RuntimeError("Emulator stopped during native invocation")
        report["native_expected_result"] = 5
        report["native_result_requires_LCD_review"] = True
        # A new stock Home calculation verifies that front-panel input still works.
        post("api/input", {"kind": "key", "key": "esc"})
        for x, y in ((288, 1036), (488, 1036), (388, 1036), (488, 1104)):
            post("api/input", {"kind": "click", "x": x, "y": y})
        time.sleep(3)
        capture("stock-arithmetic-after-native.png")
        report["final_status"] = json.loads(get("api/status"))
        post("api/stop", {})
        report["driver_completed"] = True
    except Exception as error:
        report["error"] = repr(error)
        raise
    finally:
        if process.poll() is None:
            if not report.get("driver_completed"):
                process.terminate()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        stop_sample.set()
        if sampler:
            sampler.join(timeout=2)
        report["UI_exit_code"] = process.returncode
        report["sampled_QEMU_peak_RSS_KiB"] = max(
            (x["KiB"] for x in report["rss_samples"]), default=0
        )
        session_file = args.out / "session.json"
        if session_file.exists():
            report["session"] = json.loads(session_file.read_text())
            (args.out / "ui-smoke.json").write_text(json.dumps(report, indent=2) + "\n")
        print(
            json.dumps(
                {
                    "completed": report.get("driver_completed", False),
                    "UI_exit_code": process.returncode,
                    "sampled_QEMU_peak_RSS_KiB": report["sampled_QEMU_peak_RSS_KiB"],
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    main()
