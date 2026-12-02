"""Parakeet: gierige Dekodierung gegen Beam-Suche mit Wortverstärkung (Fachwörter, Dateinamen des Projekts).

    python bench/asr_boost.py [--sets anna,thorsten,korpus-de,korpus-en] [--beam 4] [--weights 0,2,4]

Misst Wortfehler (gleiche Normalisierung wie der Prüfstand; „app.py“ zählt wie „app punkt py“) und Rechenzeit je
Äußerung. Die Wortliste ist allgemein (``engine/agent_voice2/vocab.py``) plus die Dateinamen des Testprojekts der
Ende-zu-Ende-Messung, so wie die Engine sie im echten Projekt aus dem Projektordner nähme.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import statistics
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "bench"))
from pruefstand import norm_words  # noqa: E402
from orte import MESSDATEN  # noqa: E402

HOME = Path.home() / ".claude" / "agent-voice-v2"


def old_prompts():
    spec = importlib.util.spec_from_file_location("alt_bench", Path.home() / "dev/agent-voice/engine/scripts/bench_claude.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.PROMPTS, mod.PROMPTS_EN


def load16(path: Path) -> np.ndarray:
    a, sr = sf.read(str(path), dtype="float32", always_2d=True)
    a = a.mean(axis=1)
    return a if sr == 16000 else soxr.resample(a, sr, 16000).astype(np.float32)


def say_all(voice: str, prompts: list[str], out: Path) -> None:
    """Fehlende Testanfragen mit einer macOS-Stimme sprechen lassen (wie die Ende-zu-Ende-Messung)."""
    import subprocess

    out.mkdir(parents=True, exist_ok=True)
    for i, text in enumerate(prompts):
        wav = out / f"{i:02d}.wav"
        if wav.exists():
            continue
        aiff = wav.with_suffix(".aiff")
        subprocess.run(["say", "-v", voice, "-o", str(aiff), text], check=True)
        a, sr = sf.read(str(aiff), dtype="float32")
        sf.write(wav, soxr.resample(a, sr, 16000), 16000)
        aiff.unlink()


def sets(names: list[str]) -> dict[str, tuple[str, list[tuple[np.ndarray, str]]]]:
    out = {}
    de, en = old_prompts()
    corpus = json.loads((ROOT / "bench/corpus/saetze.json").read_text(encoding="utf-8"))["saetze"]
    if "anna" in names:
        d = HOME / "testsaetze" / "claude-Anna"
        out["anna"] = ("de", [(load16(d / f"{i:02d}.wav"), t) for i, t in enumerate(de) if (d / f"{i:02d}.wav").exists()])
    if "samantha" in names:
        d = HOME / "testsaetze" / "claude-Samantha"
        say_all("Samantha", en, d)
        out["samantha"] = ("en", [(load16(d / f"{i:02d}.wav"), t) for i, t in enumerate(en) if (d / f"{i:02d}.wav").exists()])
    if "thorsten" in names:
        th = json.loads((ROOT / "bench/corpus/thorsten.json").read_text(encoding="utf-8"))
        items = th["saetze"] if isinstance(th, dict) else th
        d = ROOT / "samples/referenz/thorsten-de"
        pairs = []
        for it in items:
            f = d / f"{it['id']}.wav"
            if f.exists():
                pairs.append((load16(f), it["text"] if "text" in it else it["de"]))
        out["thorsten"] = ("de", pairs)
    for lang, sysname in (("de", "voxtral-de-de_female"), ("en", "voxtral-en-casual_female")):
        key = f"korpus-{lang}"
        if key in names:
            d = MESSDATEN / "kandidaten" / sysname
            out[key] = (lang, [(load16(d / f"{c['id']}.wav"), c[lang]) for c in corpus if (d / f"{c['id']}.wav").exists()])
    return out


def canon(text: str, lang: str) -> list[str]:
    sep = " punkt " if lang == "de" else " dot "
    text = re.sub(r"(?<=[A-Za-zÄÖÜäöüß])\.(?=[A-Za-z])", sep, text)
    return norm_words(text, lang)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sets", default="anna,samantha,thorsten,korpus-de,korpus-en")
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

    from agent_voice2.vocab import booster_for

    model = from_pretrained("mlx-community/parakeet-tdt-0.6b-v3", dtype=mx.bfloat16)
    data = sets(args.sets.split(","))
    configs = [("gierig", None, 0.0)]
    for w in [float(x) for x in args.weights.split(",")]:
        configs.append((f"beam{args.beam}" + (f"+wörter{w:g}" if w else ""), args.beam, w))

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
            run(pairs[0][0], cfg)  # aufwärmen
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
