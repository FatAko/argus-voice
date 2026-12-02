"""Vergleichsbasis: die Testsätze mit der alten Stimme (Kyutai Pocket TTS, wie im Plugin agent-voice).

Läuft mit der Python-Umgebung des alten Plugins (dort ist pocket_tts installiert), ohne sie zu verändern:

    ~/.claude/agent-voice/venv/bin/python bench/gen_pocket_baseline.py --lang de --voice alba

Schreibt ``~/.claude/agent-voice-v2/kandidaten/pocket-<sprache>-<stimme>/<id>.wav`` (24 kHz) und ``zeiten.json`` (erster Ton, Echtzeitfaktor).
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from orte import MESSDATEN

ROOT = Path(__file__).resolve().parent.parent
MODELS = {"de": "german", "en": "english"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", choices=["de", "en"], required=True)
    ap.add_argument("--voice", default="alba")
    ap.add_argument("--corpus", default="saetze")
    args = ap.parse_args()

    import torch
    from pocket_tts import TTSModel

    torch.set_num_threads(4)
    model = TTSModel.load_model(language=MODELS[args.lang])
    state = model.get_state_for_audio_prompt(args.voice)
    sub = "kandidaten" if args.corpus == "saetze" else f"kandidaten-{args.corpus}"
    out = MESSDATEN / sub / f"pocket-{args.lang}-{args.voice}"
    out.mkdir(parents=True, exist_ok=True)
    corpus = json.loads((ROOT / "bench" / "corpus" / f"{args.corpus}.json").read_text(encoding="utf-8"))["saetze"]
    for _ in model.generate_audio_stream(state, "Hallo." if args.lang == "de" else "Hello."):
        pass  # Aufwärmen
    times = {}
    for item in corpus:
        text = item[args.lang]
        t0 = time.perf_counter()
        first = None
        parts = []
        for chunk in model.generate_audio_stream(state, text):
            if first is None:
                first = time.perf_counter() - t0
            parts.append(chunk.numpy().astype(np.float32))
        total = time.perf_counter() - t0
        audio = np.concatenate(parts)
        sf.write(out / f"{item['id']}.wav", audio, 24000)
        times[item["id"]] = {"first_chunk_ms": round(first * 1000), "rtf": round(total / (len(audio) / 24000), 3)}
        print(item["id"], times[item["id"]], flush=True)
    (out / "zeiten.json").write_text(json.dumps(times, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
