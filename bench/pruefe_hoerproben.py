"""Hörproben ganzer Antworten nachprüfen: Hört Parakeet genau den gesprochenen Text, und gibt es auffällige Pausen?

    python bench/pruefe_hoerproben.py [--dir samples/neu]

Je Datei: Dauer, längste Pause (unter −45 dBFS), Wortfehler gegen den Text, den die Engine gesprochen hat
(``bench/gespraech.py`` nach Zerleger, Sprechbarmachen und Normalisierung).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "bench"))


def longest_pause(audio: np.ndarray, rate: int, floor_db: float = -45.0) -> float:
    hop = int(0.01 * rate)
    frames = [audio[i:i + hop] for i in range(0, len(audio) - hop, hop)]
    quiet = [20 * np.log10(np.sqrt(np.mean(f ** 2)) + 1e-9) < floor_db for f in frames]
    # Stille am Anfang und Ende zählt nicht
    while quiet and quiet[0]:
        quiet.pop(0)
    while quiet and quiet[-1]:
        quiet.pop()
    best = run = 0
    for q in quiet:
        run = run + 1 if q else 0
        best = max(best, run)
    return best * 0.01


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(ROOT / "samples" / "neu"))
    args = ap.parse_args()
    import jiwer

    from agent_voice2.asr import ParakeetASR
    from agent_voice2.chunker import SentenceChunker
    from agent_voice2.speakable import CodeFenceFilter, speakable
    from agent_voice2.speech import normalize
    from gespraech import ANTWORTEN
    from pruefstand import norm_words

    asr = ParakeetASR()
    texts = {(("deutsch" if lang == "de" else "englisch"), name): (lang, text)
             for lang, items in ANTWORTEN.items() for name, text in items}
    for (folder, name), (lang, text) in texts.items():
        f = Path(args.dir) / folder / f"{name}.wav"
        if not f.exists():
            continue
        audio, rate = sf.read(str(f), dtype="float32")
        fence, chunker = CodeFenceFilter(), SentenceChunker(first_clause_words=4)
        spoken = [speakable(s, lang) for s in chunker.feed(fence.feed(text) + fence.flush()) + chunker.flush()]
        ref = " ".join(norm_words(normalize(" ".join(x for x in spoken if x), lang), lang))
        heard = asr.transcribe(soxr.resample(audio, rate, 16000).astype(np.float32)).text
        hyp = " ".join(norm_words(heard, lang)) or "∅"
        wer = jiwer.wer(ref, hyp)
        print(f"{folder}/{name}: {len(audio) / rate:4.1f} s, längste Pause {longest_pause(audio, rate):.2f} s, "
              f"WER {wer * 100:4.1f} % | {heard}", flush=True)


if __name__ == "__main__":
    main()
