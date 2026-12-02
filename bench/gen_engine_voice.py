"""Testsätze mit einem Stimm-Backend der Engine erzeugen (so, wie die Engine spricht: Normalisierung, Stille-Gate).

    python bench/gen_engine_voice.py --backend zonos --lang de --voice liesel [--corpus thorsten]
    python bench/gen_engine_voice.py --backend phonon --lang en --voice Hadley --model hf://gradium/phonon-31m-en
"""
from __future__ import annotations

import argparse
import json
import resource
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))

ap = argparse.ArgumentParser()
ap.add_argument("--backend", choices=["zonos", "phonon"], required=True)
ap.add_argument("--lang", choices=["de", "en"], required=True)
ap.add_argument("--voice", required=True)
ap.add_argument("--model", default=None)
ap.add_argument("--name", default=None)
ap.add_argument("--tag", default=None)
ap.add_argument("--corpus", default="saetze")
ap.add_argument("--device", default="metal")
args = ap.parse_args()

from agent_voice2.speech import normalize  # noqa: E402
from orte import MESSDATEN  # noqa: E402

if args.backend == "zonos":
    from agent_voice2.zonos_voice import ZonosVoice

    voice = ZonosVoice({args.lang: args.voice})
    name = args.name or "zonos3s"
else:
    from agent_voice2.voice import PhononVoice, VoiceSpec

    voice = PhononVoice([VoiceSpec(args.lang, args.model, args.voice)], device=args.device)
    name = args.name or "phonon"
tag = args.tag or Path(args.voice).stem.lower()
sub = "kandidaten" if args.corpus == "saetze" else f"kandidaten-{args.corpus}"
out = MESSDATEN / sub / f"{name}-{args.lang}-{tag}"
out.mkdir(parents=True, exist_ok=True)
corpus = json.loads((ROOT / "bench" / "corpus" / f"{args.corpus}.json").read_text(encoding="utf-8"))["saetze"]
times = {"_modell": {"voice": voice.name}}
for item in corpus:
    text = normalize(item[args.lang], args.lang)
    t0 = time.perf_counter()
    first, parts = None, []
    for c in voice.stream(text, args.lang):
        if first is None and len(c) and np.abs(c).max() > 0.01:
            first = time.perf_counter() - t0
        parts.append(c)
    total = time.perf_counter() - t0
    audio = np.concatenate(parts) if parts else np.zeros(1, np.float32)
    sf.write(out / f"{item['id']}.wav", audio, voice.sample_rate)
    times[item["id"]] = {"first_chunk_ms": None if first is None else round(first * 1000),
                         "rtf": round(total / max(1e-6, len(audio) / voice.sample_rate), 3),
                         "dauer_s": round(len(audio) / voice.sample_rate, 2)}
rows = [v for k, v in times.items() if not k.startswith("_")]
fc = sorted(r["first_chunk_ms"] for r in rows if r["first_chunk_ms"] is not None)
rtf = sorted(r["rtf"] for r in rows)
times["_modell"].update({"first_chunk_median_ms": fc[len(fc) // 2], "rtf_median": rtf[len(rtf) // 2],
                         "peak_rss_gb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9, 2)})
(out / "zeiten.json").write_text(json.dumps(times, indent=1, ensure_ascii=False), encoding="utf-8")
print("SUMMARY", out.name, json.dumps(times["_modell"], ensure_ascii=False))
