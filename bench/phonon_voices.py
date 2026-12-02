"""Alle englischen Phonon-Katalogstimmen (bzw. deutschen, sobald das Modell verfügbar ist) auf denselben Sätzen messen
und nach geschätzter Natürlichkeit (UTMOS) und Artefakten (DNSMOS) ordnen.

    python bench/phonon_voices.py --lang en --model hf://gradium/phonon-31m-en [--ids e01,e02,…]
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bench"))
sys.path.insert(0, str(ROOT / "engine"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", default="en")
    ap.add_argument("--model", default="hf://gradium/phonon-31m-en")
    ap.add_argument("--ids", default="e01,e02,e03,f01,f02,g01,g02,t01,z01,l01")
    args = ap.parse_args()
    import ptts
    import soxr

    from agent_voice2.speech import normalize
    from metriken import dnsmos, utmos
    from pruefstand import load_corpus, metric_wer

    voices = [v for v in ptts.catalog_voices() if v["language"] == args.lang and "character" not in v.get("description", "").lower()]
    tts = ptts.TTS(args.model, device="metal", lang=args.lang)
    corpus = [c for c in load_corpus() if c["id"] in set(args.ids.split(","))]
    rows = []
    for v in voices:
        u, d, c = [], [], []
        for item in corpus:
            audio = np.asarray(tts.synth(normalize(item[args.lang], args.lang), voice=v["name"]), dtype=np.float32)
            a16 = soxr.resample(audio, tts.sample_rate, 16000).astype(np.float32)
            u.append(utmos(a16))
            d.append(dnsmos(a16)["dnsmos_ovr"])
            c.append(metric_wer(audio, tts.sample_rate, item[args.lang], args.lang).get("cer", 0.0))
        rows.append({"name": v["name"], "id": v["voice_id"], "utmos": round(statistics.fmean(u), 3),
                     "dnsmos": round(statistics.fmean(d), 3), "cer": round(statistics.fmean(c), 4),
                     "beschreibung": v["description"][:90]})
        print(rows[-1], flush=True)
    rows.sort(key=lambda r: -r["utmos"])
    out = ROOT / "docs" / f"phonon-stimmen-{args.lang}.json"
    out.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    print("\nRangfolge:")
    for r in rows:
        print(f"{r['name']:12s} UTMOS {r['utmos']:.2f}  DNSMOS {r['dnsmos']:.2f}  CER {100*r['cer']:.1f} %  {r['beschreibung']}")


if __name__ == "__main__":
    main()
