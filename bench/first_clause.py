"""The first clause with and without a comma at the end: does the voice stop cleanly, and does it sound unfinished?

    python bench/first_clause.py [--takes 3] [--out file.json]

The sentence splitter hands the first clause of a reply to the voice early, at its first comma, so that the first
sound comes sooner. Per clause and variant this measures: duration, whether Parakeet recognizes exactly the words
(otherwise the voice added or swallowed something), and the pitch at the end (semitones, the last 300 ms against the
300 ms before; rising or flat sounds like more is coming, clearly falling sounds like the end of a sentence).
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

import numpy as np

from paths import ROOT

sys.path.insert(0, str(ROOT / "engine"))

CLAUSES = {
    "de": ["Die Hauptstadt von Australien ist Canberra", "Am wichtigsten ist der erste Tipp",
           "Eine Liste lässt sich verändern", "Wir haben uns das Projekt angesehen",
           "Der Server läuft auf Port dreitausend", "Ich habe die Tests laufen lassen",
           "Wenn du Git meinst", "Das kommt darauf an"],
    "en": ["The capital of Australia is Canberra", "The most important tip is the first one",
           "A list can be changed", "We looked at the project", "If you mean git", "That depends"],
}


def tail_slope(audio: np.ndarray, rate: int) -> float | None:
    import parselmouth

    snd = parselmouth.Sound(audio.astype(np.float64), sampling_frequency=rate)
    pitch = snd.to_pitch(time_step=0.01, pitch_floor=75, pitch_ceiling=500)
    f0 = pitch.selected_array["frequency"]
    t = pitch.xs()
    voiced = f0 > 0
    if voiced.sum() < 10:
        return None
    end = t[voiced][-1]
    last = f0[(t > end - 0.3) & voiced]
    before = f0[(t > end - 0.6) & (t <= end - 0.3) & voiced]
    if len(last) < 3 or len(before) < 3:
        return None
    return float(12 * np.log2(np.median(last) / np.median(before)))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--takes", type=int, default=3)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    import soxr

    from argus_voice.__main__ import build_voice
    from argus_voice.asr import ParakeetASR
    from argus_voice.speech import normalize
    from argus_voice.turn import words_of

    voice = build_voice()
    asr = ParakeetASR()
    rate = voice.sample_rate
    rows = []
    for lang, clauses in CLAUSES.items():
        for text in clauses:
            for variant, t in (("without comma", text), ("with comma", text + ",")):
                for _ in range(args.takes):
                    audio = np.concatenate(list(voice.stream(normalize(t, lang), lang, None)) or [np.zeros(1, np.float32)])
                    heard = asr.transcribe(soxr.resample(audio, rate, 16000).astype(np.float32)).text
                    exact = words_of(heard) == words_of(normalize(text, lang))
                    rows.append({"lang": lang, "text": text, "variant": variant, "duration": len(audio) / rate,
                                 "exact": exact, "heard": heard, "end_st": tail_slope(audio, rate)})
                    end = rows[-1]["end_st"]
                    print(f"{lang} {variant:13s} {len(audio) / rate:4.2f} s exact={exact!s:5s} end "
                          f"{end if end is None else round(end, 1)} st | {heard}", flush=True)
    print()
    for lang in CLAUSES:
        for variant in ("without comma", "with comma"):
            rs = [r for r in rows if r["lang"] == lang and r["variant"] == variant]
            slopes = [r["end_st"] for r in rs if r["end_st"] is not None]
            print(f"{lang} {variant:13s}: exact {sum(r['exact'] for r in rs)}/{len(rs)}, duration median "
                  f"{statistics.median(r['duration'] for r in rs):.2f} s, pitch at the end median "
                  f"{statistics.median(slopes):+.1f} st" if slopes else "")
    if args.out:
        Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
