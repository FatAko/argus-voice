"""Den Vorrat geprüfter Sätze nachprüfen: Hört Parakeet genau den Satz, und folgt nach einer Pause noch ein Laut?

    python bench/pruefe_vorrat.py [--backend mixed]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import soxr

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", default="mixed")
    args = ap.parse_args()
    from agent_voice2.__main__ import build_voice, state_dir
    from agent_voice2.ack import Acknowledger, clip_problem
    from agent_voice2.asr import ParakeetASR

    ns = argparse.Namespace(backend=args.backend, voice_de=None, voice_en=None, model_de=None, model_en=None,
                            tts_device="metal")
    voice = build_voice(ns)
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
            print(f"{lang} {phrase!r}: {problem} | gehört: {heard!r}", flush=True)
    print(f"{bad} von {len(ack.clips)} Sätzen auffällig")


if __name__ == "__main__":
    main()
