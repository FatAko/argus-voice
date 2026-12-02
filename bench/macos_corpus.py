"""Testsätze mit einer macOS-Stimme (``say``) erzeugen: Anker für den Prüfstand (alte, klar synthetische Technik).

    python bench/gen_macos.py --lang de --voice Anna [--corpus thorsten]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import soundfile as sf

from orte import MESSDATEN

ROOT = Path(__file__).resolve().parent.parent

ap = argparse.ArgumentParser()
ap.add_argument("--lang", choices=["de", "en"], required=True)
ap.add_argument("--voice", required=True)
ap.add_argument("--corpus", default="saetze")
args = ap.parse_args()
sub = "kandidaten" if args.corpus == "saetze" else f"kandidaten-{args.corpus}"
out = MESSDATEN / sub / f"macos-{args.lang}-{args.voice.lower()}"
out.mkdir(parents=True, exist_ok=True)
corpus = json.loads((ROOT / "bench" / "corpus" / f"{args.corpus}.json").read_text(encoding="utf-8"))["saetze"]
with tempfile.TemporaryDirectory() as tmp:
    aiff = Path(tmp) / "x.aiff"
    for item in corpus:
        subprocess.run(["say", "-v", args.voice, "-o", str(aiff), item[args.lang]], check=True)
        audio, sr = sf.read(aiff, dtype="float32")
        sf.write(out / f"{item['id']}.wav", audio, sr)
print(out)
