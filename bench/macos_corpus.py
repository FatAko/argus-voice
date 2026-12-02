"""Speaks a test corpus with a macOS voice (``say``): an anchor for the voice bench (older, clearly synthetic technology).

    python bench/macos_corpus.py --lang de --voice Anna [--corpus thorsten]
"""
from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path

import soundfile as sf

from paths import candidates, load_corpus


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", choices=["de", "en"], required=True)
    ap.add_argument("--voice", required=True)
    ap.add_argument("--corpus", default="sentences")
    args = ap.parse_args()
    out = candidates(args.corpus) / f"macos-{args.lang}-{args.voice.lower()}"
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        aiff = Path(tmp) / "x.aiff"
        for item in load_corpus(args.corpus):
            subprocess.run(["say", "-v", args.voice, "-o", str(aiff), item[args.lang]], check=True)
            audio, sr = sf.read(aiff, dtype="float32")
            sf.write(out / f"{item['id']}.wav", audio, sr)
    print(out)


if __name__ == "__main__":
    main()
