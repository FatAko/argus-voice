"""Erster Halbsatz mit und ohne Komma am Ende: Hört die Stimme sauber auf, und klingt es weiterführend?

    python bench/halbsatz.py [--backend mixed] [--takes 3]

Je Halbsatz und Fassung: Dauer, ob Parakeet genau die Wörter wiedererkennt (sonst hat die Stimme etwas angehängt oder
verschluckt), und der Tonhöhenverlauf am Ende (Halbtöne, letzte 300 ms gegen die 300 ms davor; steigend oder flach
klingt weiterführend, deutlich fallend klingt nach Satzende).
"""
from __future__ import annotations

import argparse
import statistics
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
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
    ap.add_argument("--backend", default="mixed")
    ap.add_argument("--takes", type=int, default=3)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    import soxr

    from agent_voice2.__main__ import build_voice
    from agent_voice2.asr import ParakeetASR
    from agent_voice2.speech import normalize
    from agent_voice2.turn import words_of

    ns = argparse.Namespace(backend=args.backend, voice_de=None, voice_en=None, model_de=None, model_en=None,
                            tts_device="metal")
    voice = build_voice(ns)
    asr = ParakeetASR()
    rows = []
    for lang, clauses in CLAUSES.items():
        rate = voice.rate_for(lang) if hasattr(voice, "rate_for") else voice.sample_rate
        for text in clauses:
            for variant, t in (("ohne Komma", text), ("mit Komma", text + ",")):
                for k in range(args.takes):
                    audio = np.concatenate(list(voice.stream(normalize(t, lang), lang, None, first=True)) or [np.zeros(1, np.float32)])
                    heard = asr.transcribe(soxr.resample(audio, rate, 16000).astype(np.float32)).text
                    exact = words_of(heard) == words_of(normalize(text, lang))
                    rows.append({"lang": lang, "text": text, "variante": variant, "dauer": len(audio) / rate,
                                 "exakt": exact, "gehört": heard, "ende_ht": tail_slope(audio, rate)})
                    print(f"{lang} {variant:10s} {len(audio) / rate:4.2f} s exakt={exact!s:5s} Ende "
                          f"{rows[-1]['ende_ht'] if rows[-1]['ende_ht'] is None else round(rows[-1]['ende_ht'], 1)} HT | {heard}",
                          flush=True)
    print()
    for lang in CLAUSES:
        for variant in ("ohne Komma", "mit Komma"):
            rs = [r for r in rows if r["lang"] == lang and r["variante"] == variant]
            slopes = [r["ende_ht"] for r in rs if r["ende_ht"] is not None]
            print(f"{lang} {variant:10s}: exakt {sum(r['exakt'] for r in rs)}/{len(rs)}, Dauer Median "
                  f"{statistics.median(r['dauer'] for r in rs):.2f} s, Tonhöhe am Ende Median "
                  f"{statistics.median(slopes):+.1f} HT" if slopes else "")
    if args.out:
        import json

        Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
