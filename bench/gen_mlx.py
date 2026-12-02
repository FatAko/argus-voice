"""Testsätze mit einem Sprachmodell aus mlx-audio erzeugen und dabei Tempo messen.

    python bench/gen_mlx.py --model mlx-community/ZONOS3-Mini --name zonos3 --lang de --voice Liesel_de_F_1 \
        [--kw temperature=0.75] [--interval 0.0667] [--ref-audio x.wav] [--ids k01,e01]

Schreibt ``~/.claude/agent-voice-v2/kandidaten/<name>-<sprache>-<stimme>/<id>.wav`` in der Abtastrate des Modells und
``zeiten.json``: erstes Audiostück (ms nach Aufruf), erster hörbarer Ton (Stille am Anfang übersprungen),
Echtzeitfaktor (Rechenzeit / Tondauer).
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


def parse_kw(items: list[str]) -> dict:
    out = {}
    for it in items:
        k, v = it.split("=", 1)
        try:
            out[k] = json.loads(v)
        except json.JSONDecodeError:
            out[k] = v
    return out


def first_audible(audio: np.ndarray, sr: int, thresh: float = 0.01) -> float | None:
    idx = np.where(np.abs(audio) >= thresh)[0]
    return None if len(idx) == 0 else idx[0] / sr


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--lang", choices=["de", "en"], required=True)
    ap.add_argument("--voice", default=None)
    ap.add_argument("--ref-audio", default=None)
    ap.add_argument("--ref-text", default=None)
    ap.add_argument("--tag", default=None, help="Name des Ausgabeordners statt der Stimme")
    ap.add_argument("--interval", type=float, default=None, help="streaming_interval in s")
    ap.add_argument("--no-stream", action="store_true")
    ap.add_argument("--lang-kw", default="lang_code", help="Name des Sprach-Arguments (lang_code, language, lang)")
    ap.add_argument("--ids", default=None)
    ap.add_argument("--corpus", default="saetze", help="Name in bench/corpus/ (saetze, thorsten)")
    ap.add_argument("--kw", nargs="*", default=[])
    ap.add_argument("--budget", type=float, default=None,
                    help="max_tokens = budget * UTF-8-Bytes + 25 (gegen Weiterplappern nach kurzen Sätzen)")
    args = ap.parse_args()

    import mlx.core as mx
    from mlx_audio.tts.utils import load_model

    mx.set_cache_limit(512 * 1024**2)
    t0 = time.perf_counter()
    model = load_model(args.model)
    load_s = time.perf_counter() - t0
    tag = args.tag or (args.voice or "ref")
    sub = "kandidaten" if args.corpus == "saetze" else f"kandidaten-{args.corpus}"
    out = MESSDATEN / sub / f"{args.name}-{args.lang}-{tag}"
    out.mkdir(parents=True, exist_ok=True)
    corpus = json.loads((ROOT / "bench" / "corpus" / f"{args.corpus}.json").read_text(encoding="utf-8"))["saetze"]
    if args.ids:
        keep = set(args.ids.split(","))
        corpus = [c for c in corpus if c["id"] in keep]

    kw = parse_kw(args.kw)
    if args.voice:
        kw["voice"] = args.voice
    if args.ref_audio:
        kw["ref_audio"] = args.ref_audio
    if args.ref_text:
        kw["ref_text"] = args.ref_text
    if args.lang_kw:
        kw[args.lang_kw] = args.lang
    stream = not args.no_stream
    if stream:
        kw["stream"] = True
        if args.interval:
            kw["streaming_interval"] = args.interval

    def run(text: str) -> tuple[np.ndarray, int, float | None]:
        t = time.perf_counter()
        first = None
        parts, sr = [], None
        extra = {"max_tokens": int(args.budget * len(text.encode()) + 25)} if args.budget else {}
        for res in model.generate(text=text, **kw, **extra):
            a = np.array(res.audio, dtype=np.float32).reshape(-1)
            if first is None and len(a):
                first = time.perf_counter() - t
            parts.append(a)
            sr = res.sample_rate
        audio = np.concatenate(parts) if parts else np.zeros(0, np.float32)
        return audio, int(sr or getattr(model, "sample_rate", 24000)), first

    run("Hallo, das ist ein kurzer Test." if args.lang == "de" else "Hello, this is a short test.")  # Aufwärmen
    times = {"_modell": {"load_s": round(load_s, 2), "kw": {k: v for k, v in kw.items() if k != "ref_audio"}}}
    for item in corpus:
        text = item[args.lang]
        t = time.perf_counter()
        audio, sr, first = run(text)
        total = time.perf_counter() - t
        sf.write(out / f"{item['id']}.wav", audio, sr)
        aud = first_audible(audio, sr)
        row = {"first_chunk_ms": None if first is None else round(first * 1000),
               "stille_anfang_ms": None if aud is None else round(aud * 1000),
               "rtf": round(total / max(1e-6, len(audio) / sr), 3), "dauer_s": round(len(audio) / sr, 2)}
        times[item["id"]] = row
        print(item["id"], row, flush=True)
    rows = [v for k, v in times.items() if not k.startswith("_")]
    fc = sorted(r["first_chunk_ms"] for r in rows if r["first_chunk_ms"] is not None)
    rtf = sorted(r["rtf"] for r in rows)
    times["_modell"]["first_chunk_median_ms"] = fc[len(fc) // 2] if fc else None
    times["_modell"]["rtf_median"] = rtf[len(rtf) // 2] if rtf else None
    times["_modell"]["peak_rss_gb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9, 2)
    times["_modell"]["mlx_peak_gb"] = round(mx.get_peak_memory() / 1e9, 2)
    (out / "zeiten.json").write_text(json.dumps(times, indent=1, ensure_ascii=False), encoding="utf-8")
    print("SUMMARY", json.dumps(times["_modell"], ensure_ascii=False))


if __name__ == "__main__":
    main()
