"""Checks the listening samples of whole replies: does Parakeet hear exactly the spoken text, and are there odd pauses?

    python bench/check_samples.py [--dir samples]

Per file: duration, longest pause (below -45 dBFS), word error rate against the text the engine spoke
(``conversation_samples.py`` after the sentence splitter, making it speakable and normalization).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

from paths import ROOT

sys.path.insert(0, str(ROOT / "engine"))


def longest_pause(audio: np.ndarray, rate: int, floor_db: float = -45.0) -> float:
    hop = int(0.01 * rate)
    frames = [audio[i:i + hop] for i in range(0, len(audio) - hop, hop)]
    quiet = [20 * np.log10(np.sqrt(np.mean(f ** 2)) + 1e-9) < floor_db for f in frames]
    # silence at the start and the end does not count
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
    ap.add_argument("--dir", default=str(ROOT / "samples"))
    args = ap.parse_args()
    import jiwer

    from argus_voice.asr import ParakeetASR
    from argus_voice.chunker import SentenceChunker
    from argus_voice.speakable import CodeFenceFilter, speakable
    from argus_voice.speech import normalize
    from conversation_samples import FOLDERS, REPLIES
    from voice_bench import norm_words

    asr = ParakeetASR()
    for lang, items in REPLIES.items():
        for name, text in items:
            f = Path(args.dir) / FOLDERS[lang] / f"{name}.wav"
            if not f.exists():
                continue
            audio, rate = sf.read(str(f), dtype="float32")
            fence, chunker = CodeFenceFilter(), SentenceChunker(first_clause_words=4)
            spoken = [speakable(s, lang) for s in chunker.feed(fence.feed(text) + fence.flush()) + chunker.flush()]
            ref = " ".join(norm_words(normalize(" ".join(x for x in spoken if x), lang), lang))
            heard = asr.transcribe(soxr.resample(audio, rate, 16000).astype(np.float32)).text
            hyp = " ".join(norm_words(heard, lang)) or "∅"
            wer = jiwer.wer(ref, hyp)
            print(f"{FOLDERS[lang]}/{name}: {len(audio) / rate:4.1f} s, longest pause {longest_pause(audio, rate):.2f} s, "
                  f"WER {wer * 100:4.1f} % | {heard}", flush=True)


if __name__ == "__main__":
    main()
