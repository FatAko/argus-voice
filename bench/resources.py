"""Resources of the engine: start time, memory in operation, size of a fresh Python environment.

    python bench/resources.py [--out bench/results/resources.json]

Starts the engine in injection mode, lets it answer one simulated reply in each language, and reads the physical
footprint of the process (``vmmap --summary``: it counts the GPU memory of MLX, which the resident set size does not).
Then builds the plugin's environment from the lock file into a temporary folder (``uv sync --no-dev``), as the setup
does, and measures it.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

from engine_driver import Engine
from paths import RESULTS, ROOT


def footprint_gb(pid: int) -> tuple[float | None, float | None]:
    """(current, peak) physical footprint of a process in GB."""
    text = subprocess.run(["vmmap", "--summary", str(pid)], capture_output=True, text=True).stdout

    def grab(label: str) -> float | None:
        m = re.search(rf"^{re.escape(label)}:\s+([\d.]+)([KMG])", text, flags=re.M)
        if not m:
            return None
        return float(m.group(1)) * {"K": 1e-6, "M": 1e-3, "G": 1.0}[m.group(2)]

    return grab("Physical footprint"), grab("Physical footprint (peak)")


def venv_gb() -> float | None:
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(Path(tmp) / "venv")}
        res = subprocess.run(["uv", "sync", "--frozen", "--no-dev", "--no-install-project", "--project",
                              str(ROOT / "engine")], env=env, capture_output=True, text=True)
        if res.returncode != 0:
            return None
        kb = int(subprocess.run(["du", "-sk", str(Path(tmp) / "venv")], capture_output=True, text=True).stdout.split()[0])
        return round(kb * 1024 / 1e9, 2)


def models_gb() -> dict:
    """Size of the two models in the Hugging Face cache (following the cache's links to the blobs)."""
    from huggingface_hub import snapshot_download

    sizes = {}
    for repo in ("mlx-community/parakeet-tdt-0.6b-v3", "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-4bit"):
        try:
            path = snapshot_download(repo, local_files_only=True)
        except Exception:
            continue
        kb = int(subprocess.run(["du", "-skL", path], capture_output=True, text=True).stdout.split()[0])
        sizes[repo] = round(kb * 1024 / 1e9, 2)
    return sizes


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(RESULTS / "resources.json"))
    args = ap.parse_args()
    t0 = time.monotonic()
    eng = Engine("--mute-output", "--no-greeting")
    start_s = eng.ready.get("load_s")
    wall_s = round(time.monotonic() - t0, 1)
    try:
        for text in ("Köln hat eine Menge zu bieten. Der Dom ist natürlich das Wahrzeichen.",
                     "Cologne has a lot to offer. The cathedral is of course the landmark."):
            turn = eng.reply(text)
            eng.wait("reply_done", 60, reply=turn)
        now, peak = footprint_gb(eng.proc.pid)
    finally:
        eng.close()
    data = {"measured": time.strftime("%Y-%m-%d %H:%M"), "start_s": start_s, "start_wall_s": wall_s,
            "phases": eng.ready.get("phases"), "engine_footprint_gb": now, "engine_footprint_peak_gb": peak,
            "venv_gb": venv_gb(), "models_gb": models_gb()}
    Path(args.out).write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(data, indent=1))


if __name__ == "__main__":
    main()
