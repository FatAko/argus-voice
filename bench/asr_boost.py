"""Parakeet: greedy decoding against beam search with word boosting (technical terms, the project's file names).

    python bench/asr_boost.py [--sets anna,samantha,thorsten,corpus-de,corpus-en] [--beam 4] [--weights 0,2,4]

Measures the word error rate (the same normalization as the voice bench; "app.py" counts like "app punkt py") and the
compute time per utterance. The word list is the general one (``engine/argus_voice/vocab.py``) plus the file names of
the end-to-end test project, as the engine would take them from the project folder.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

from paths import CORPUS, ROOT, TEST_CLIPS, candidates, load_corpus
from voice_bench import norm_words

sys.path.insert(0, str(ROOT / "engine"))


def load16(path: Path) -> np.ndarray:
    a, sr = sf.read(str(path), dtype="float32", always_2d=True)
    a = a.mean(axis=1)
    return a if sr == 16000 else soxr.resample(a, sr, 16000).astype(np.float32)


def sets(names: list[str], reference: str) -> dict[str, tuple[str, list[tuple[np.ndarray, str]]]]:
    """Sets of (audio, text): the spoken requests of the end-to-end run (create them with ``end_to_end.py``), the
    native recordings of the accent measure, and the voice bench corpus spoken by a reference system."""
    from end_to_end import requests, synth

    out = {}
    for name, lang, voice in (("anna", "de", "Anna"), ("samantha", "en", "Samantha")):
        if name in names:
            texts = requests(lang)
            wavs = synth(voice, texts)
            out[name] = (lang, [(load16(w), t) for w, t in zip(wavs, texts)])
    if "thorsten" in names:
        pairs = []
        for it in load_corpus("thorsten"):
            f = CORPUS / "thorsten-de" / f"{it['id']}.wav"
            if f.exists():
                pairs.append((load16(f), it["de"]))
        out["thorsten"] = ("de", pairs)
    corpus = load_corpus("sentences")
    for lang in ("de", "en"):
        key = f"corpus-{lang}"
        if key in names:
            d = candidates() / f"{reference}-{lang}-butler"
            out[key] = (lang, [(load16(d / f"{c['id']}.wav"), c[lang]) for c in corpus if (d / f"{c['id']}.wav").exists()])
    return out


def canon(text: str, lang: str) -> list[str]:
    sep = " punkt " if lang == "de" else " dot "
    text = re.sub(r"(?<=[A-Za-zÄÖÜäöüß])\.(?=[A-Za-z])", sep, text)
    return norm_words(text, lang)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sets", default="anna,samantha,thorsten,corpus-de,corpus-en")
    ap.add_argument("--reference", default="qwen3tts", help="system whose recordings of the voice bench corpus are used")
    ap.add_argument("--beam", type=int, default=4)
    ap.add_argument("--weights", default="0,2,4")
    ap.add_argument("--files", default="app.py,README.md,notizen.txt")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    import jiwer
    import mlx.core as mx
    from parakeet_mlx import from_pretrained
    from parakeet_mlx.audio import get_logmel
    from parakeet_mlx.parakeet import Beam, DecodingConfig, Greedy

    from argus_voice.vocab import booster_for

    model = from_pretrained("mlx-community/parakeet-tdt-0.6b-v3", dtype=mx.bfloat16)
    TEST_CLIPS.mkdir(parents=True, exist_ok=True)
    data = sets(args.sets.split(","), args.reference)
    configs = [("greedy", None, 0.0)]
    for w in [float(x) for x in args.weights.split(",")]:
        configs.append((f"beam{args.beam}" + (f"+words{w:g}" if w else ""), args.beam, w))

    def run(audio, cfg):
        x = np.concatenate([audio, np.zeros(int(0.25 * 16000), np.float32)])
        if len(x) < 16000:
            x = np.pad(x, (0, 16000 - len(x)))
        mel = get_logmel(mx.array(x), model.preprocessor_config)
        t0 = time.perf_counter()
        res = model.generate(mel, decoding_config=cfg)[0]
        return res.text.strip(), (time.perf_counter() - t0) * 1000

    files = [f for f in args.files.split(",") if f]
    results = {}
    for name, beam, w in configs:
        if beam is None:
            cfg = DecodingConfig(decoding=Greedy())
        else:
            booster = booster_for(model.vocabulary, files, weight=w) if w else None
            cfg = DecodingConfig(decoding=Beam(beam_size=beam, booster=booster)) if booster is not None else \
                DecodingConfig(decoding=Beam(beam_size=beam))
        for setname, (lang, pairs) in data.items():
            if not pairs:
                continue
            run(pairs[0][0], cfg)  # warm up
            refs, hyps, ms = [], [], []
            for audio, text in pairs:
                hyp, t = run(audio, cfg)
                refs.append(" ".join(canon(text, lang)))
                hyps.append(" ".join(canon(hyp, lang)) or "∅")
                ms.append(t)
            wer = jiwer.wer(refs, hyps)
            results.setdefault(name, {})[setname] = {"wer": round(wer * 100, 2), "ms_median": round(statistics.median(ms)),
                                                     "ms_p90": round(sorted(ms)[int(0.9 * (len(ms) - 1))]),
                                                     "hyps": hyps}
            print(f"{name:16s} {setname:10s} WER {wer * 100:5.1f} %  {statistics.median(ms):5.0f} ms (p90 "
                  f"{sorted(ms)[int(0.9 * (len(ms) - 1))]:.0f})", flush=True)
    if args.out:
        Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
