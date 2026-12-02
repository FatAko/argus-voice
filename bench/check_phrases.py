"""Checks the cache of checked phrases again: does Parakeet hear exactly the phrase, and does a sound follow a pause?

    python bench/check_phrases.py
"""
from __future__ import annotations

import sys

import numpy as np
import soxr

from paths import ROOT

sys.path.insert(0, str(ROOT / "engine"))


def main() -> None:
    from argus_voice.__main__ import build_voice, state_dir
    from argus_voice.ack import Acknowledger, clip_problem
    from argus_voice.asr import ParakeetASR

    voice = build_voice()
    ack = Acknowledger(voice, asr=None, state_dir=state_dir(), enabled=True)
    ack.ready.wait(900)
    asr = ParakeetASR()
    bad = 0
    for (lang, phrase), audio in sorted(ack.clips.items()):
        rate = ack.rate(lang)
        heard = asr.transcribe(soxr.resample(audio, rate, 16000).astype(np.float32)).text
        problem = clip_problem(audio, rate, phrase, heard)
        if problem:
            bad += 1
            print(f"{lang} {phrase!r}: {problem} | heard: {heard!r}", flush=True)
    print(f"{bad} of {len(ack.clips)} phrases conspicuous")


if __name__ == "__main__":
    main()
