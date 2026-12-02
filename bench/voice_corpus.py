"""Speaks a test corpus with the engine's voice, the way the engine speaks (normalization, silence gate, level).

    python bench/voice_corpus.py --lang de [--corpus sentences|thorsten] [--name qwen3tts]

Writes ``<candidates>/<name>-<lang>-butler/<id>.wav`` and ``timing.json`` (first audio chunk, real-time factor and
duration per sentence, peak memory) for the voice bench (``voice_bench.py``) and the accent measure (``accent.py``).
"""
from __future__ import annotations

import argparse
import json
import resource
import sys
import time

import numpy as np
import soundfile as sf

from paths import ROOT, candidates, load_corpus

sys.path.insert(0, str(ROOT / "engine"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", choices=["de", "en"], required=True)
    ap.add_argument("--corpus", default="sentences")
    ap.add_argument("--name", default="qwen3tts")
    args = ap.parse_args()

    from argus_voice.__main__ import build_voice
    from argus_voice.speech import normalize

    voice = build_voice()
    out = candidates(args.corpus) / f"{args.name}-{args.lang}-butler"
    out.mkdir(parents=True, exist_ok=True)
    times: dict = {"_model": {"voice": voice.name}}
    for item in load_corpus(args.corpus):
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
                             "duration_s": round(len(audio) / voice.sample_rate, 2)}
    rows = [v for k, v in times.items() if not k.startswith("_")]
    fc = sorted(r["first_chunk_ms"] for r in rows if r["first_chunk_ms"] is not None)
    rtf = sorted(r["rtf"] for r in rows)
    times["_model"].update({"first_chunk_median_ms": fc[len(fc) // 2], "rtf_median": rtf[len(rtf) // 2],
                            "peak_rss_gb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9, 2)})
    (out / "timing.json").write_text(json.dumps(times, indent=1, ensure_ascii=False), encoding="utf-8")
    print("SUMMARY", out.name, json.dumps(times["_model"], ensure_ascii=False))


if __name__ == "__main__":
    main()
