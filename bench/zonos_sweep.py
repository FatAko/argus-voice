"""Stimm- und Einstellungs-Suche für ZONOS3: eigene Stimmen aus Referenzaufnahmen gegen die mitgelieferten,
Startmarke ja/nein, Temperatur. Je Variante die Testsätze erzeugen; gemessen wird danach mit dem Prüfstand.

    python bench/zonos_sweep.py --lang de --configs liesel:never:0.75 eva:never:0.75 …

Stimme: Name einer mitgelieferten Stimme oder Name einer Datei in ~/.claude/agent-voice-v2/stimmen/<sprache>_*_<name>.wav.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from orte import MESSDATEN

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))
STIMMEN = Path.home() / ".claude" / "agent-voice-v2" / "stimmen"


def resolve(lang: str, name: str) -> str:
    hits = sorted(STIMMEN.glob(f"{lang}_*_{name}.wav"))
    return str(hits[0]) if hits else name


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", default="de")
    ap.add_argument("--configs", nargs="+", required=True, help="stimme:marker:temperatur, marker = always|never")
    ap.add_argument("--corpus", default="saetze")
    args = ap.parse_args()

    from agent_voice2.speech import normalize
    from agent_voice2.zonos_voice import ZonosVoice

    corpus = json.loads((ROOT / "bench" / "corpus" / f"{args.corpus}.json").read_text(encoding="utf-8"))["saetze"]
    voice = None
    for cfg in args.configs:
        name, marker, temp = cfg.split(":")
        v = resolve(args.lang, name)
        if voice is None:
            voice = ZonosVoice({args.lang: v}, start_marker=marker, temperature=float(temp))
        else:  # Modell behalten, nur Stimme und Einstellungen tauschen
            voice.voices = {args.lang: v}
            voice.embeddings = {}
            if v.endswith(".wav"):
                voice.embeddings[args.lang] = np.asarray(voice.model.extract_speaker_embedding(v), dtype=np.float32)
            voice.start_marker, voice.temperature = marker, float(temp)
        sub = "kandidaten" if args.corpus == "saetze" else f"kandidaten-{args.corpus}"
        out = MESSDATEN / sub / f"zsweep-{args.lang}-{name}-{marker}-t{temp}"
        out.mkdir(parents=True, exist_ok=True)
        times = {"_modell": {"voice": v, "marker": marker, "temperature": float(temp)}}
        t_all = time.perf_counter()
        for item in corpus:
            text = normalize(item[args.lang], args.lang)
            t0 = time.perf_counter()
            first, parts = None, []
            for c in voice.stream(text, args.lang, first=True):
                if first is None and len(c) and np.abs(c).max() > 0.01:
                    first = time.perf_counter() - t0
                parts.append(c)
            audio = np.concatenate(parts) if parts else np.zeros(1, np.float32)
            sf.write(out / f"{item['id']}.wav", audio, voice.sample_rate)
            times[item["id"]] = {"first_chunk_ms": None if first is None else round(first * 1000),
                                 "rtf": round((time.perf_counter() - t0) / max(1e-6, len(audio) / voice.sample_rate), 3)}
        (out / "zeiten.json").write_text(json.dumps(times, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"{out.name}: {time.perf_counter() - t_all:.0f} s", flush=True)


if __name__ == "__main__":
    main()
