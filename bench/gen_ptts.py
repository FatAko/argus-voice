"""Testsätze mit Gradiums Phonon-Laufzeit ``ptts`` (Rust, CPU oder Metal) erzeugen und Tempo messen.

    python bench/gen_ptts.py --model hf://gradium/phonon-31m-en --lang en --voice Zoey [--device cpu] [--quant q8_0]

Schreibt ``~/.claude/agent-voice-v2/kandidaten/<name>-<sprache>-<stimme>/<id>.wav`` (24 kHz) und ``zeiten.json``.
"""
from __future__ import annotations

import argparse
import json
import resource
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from orte import MESSDATEN

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--lang", choices=["de", "en"], required=True)
    ap.add_argument("--voice", required=True, help="Katalogname (Zoey) oder Pfad zu einer .safetensors")
    ap.add_argument("--tag", default=None)
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--quant", default=None)
    ap.add_argument("--threads", type=int, default=None)
    ap.add_argument("--temperature", type=float, default=0.3)
    ap.add_argument("--corpus", default="saetze")
    ap.add_argument("--ids", default=None)
    args = ap.parse_args()

    import ptts

    if args.threads:
        ptts.set_num_threads(args.threads)
    t0 = time.perf_counter()
    tts = ptts.TTS(args.model, device=args.device, quant=args.quant, lang=args.lang, temperature=args.temperature)
    voice = args.voice
    if voice.endswith(".safetensors"):
        tts.add_voice("v", voice)
        voice = "v"
    load_s = time.perf_counter() - t0
    tag = args.tag or Path(args.voice).stem.lower()
    sub = "kandidaten" if args.corpus == "saetze" else f"kandidaten-{args.corpus}"
    out = MESSDATEN / sub / f"{args.name}-{args.lang}-{tag}"
    out.mkdir(parents=True, exist_ok=True)
    corpus = json.loads((ROOT / "bench" / "corpus" / f"{args.corpus}.json").read_text(encoding="utf-8"))["saetze"]
    if args.ids:
        keep = set(args.ids.split(","))
        corpus = [c for c in corpus if c["id"] in keep]

    def run(text: str):
        t = time.perf_counter()
        first, parts = None, []
        for chunk in tts.stream(text, voice=voice):
            a = np.asarray(chunk, dtype=np.float32).reshape(-1)
            if first is None and len(a):
                first = time.perf_counter() - t
            parts.append(a)
        return (np.concatenate(parts) if parts else np.zeros(0, np.float32)), first

    run("Hallo, das ist ein Test." if args.lang == "de" else "Hello, this is a test.")
    times = {"_modell": {"load_s": round(load_s, 2), "device": tts.device, "quant": tts.quant, "voice": args.voice}}
    for item in corpus:
        t = time.perf_counter()
        audio, first = run(item[args.lang])
        total = time.perf_counter() - t
        sr = tts.sample_rate
        sf.write(out / f"{item['id']}.wav", audio, sr)
        idx = np.where(np.abs(audio) >= 0.01)[0]
        times[item["id"]] = {"first_chunk_ms": None if first is None else round(first * 1000),
                             "stille_anfang_ms": round(idx[0] / sr * 1000) if len(idx) else None,
                             "rtf": round(total / max(1e-6, len(audio) / sr), 3), "dauer_s": round(len(audio) / sr, 2)}
    rows = [v for k, v in times.items() if not k.startswith("_")]
    fc = sorted(r["first_chunk_ms"] for r in rows if r["first_chunk_ms"] is not None)
    rtf = sorted(r["rtf"] for r in rows)
    times["_modell"].update({"first_chunk_median_ms": fc[len(fc) // 2], "rtf_median": rtf[len(rtf) // 2],
                             "peak_rss_gb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9, 2)})
    (out / "zeiten.json").write_text(json.dumps(times, indent=1, ensure_ascii=False), encoding="utf-8")
    print("SUMMARY", json.dumps(times["_modell"], ensure_ascii=False))


if __name__ == "__main__":
    main()
