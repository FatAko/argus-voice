"""Akzentmaß: Wie nah ist die Aussprache einer Stimme an einem Muttersprachler, der denselben Satz spricht?

    python bench/akzent.py ~/.claude/agent-voice-v2/kandidaten-thorsten/<system> [...] [--ref samples/referenz/thorsten-de] [--layers 8,12,16]

Methode nach Bartelds et al. (2022, „Neural representations for modeling variation in speech“): Beide Aufnahmen
desselben Satzes laufen durch ein mehrsprachiges Spracherkennungsnetz (hier Parakeets FastConformer-Encoder, der
Deutsch kann); die Merkmale einer mittleren Schicht (dort sitzt die Aussprache, weniger der Sprecher) werden per DTW
aufeinander abgebildet; der mittlere Kosinus-Abstand entlang des Pfades ist der Abstand. Bartelds fand damit r = −0,87
zur menschlich beurteilten Muttersprachlichkeit, auch mit nur einem Referenzsprecher (−0,86).

Ergebnis je System: mittlerer Abstand über alle Sätze (kleiner = näher an der Muttersprache), je Schicht und gemittelt.
Ein Teil des Abstands ist immer der andere Sprecher und die Synthese an sich; vergleichbar sind darum Stimmen
untereinander, geeicht an Ankern: eine muttersprachliche Stimme (Pocket ``juergen``) und klar englisch gefärbte
(Pocket ``alba`` auf Deutsch, das englische Phonon-Modell mit deutschem Text).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pruefstand import load_wav  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
_MODEL = None


def _encoder():
    global _MODEL
    if _MODEL is None:
        import mlx.core as mx
        from parakeet_mlx import from_pretrained

        _MODEL = from_pretrained("mlx-community/parakeet-tdt-0.6b-v3", dtype=mx.bfloat16)
        mx.set_cache_limit(256 * 1024**2)
    return _MODEL


def layer_features(audio16: np.ndarray, layers: list[int]) -> dict[int, np.ndarray]:
    """Ausgaben der gewünschten Encoder-Schichten (1-basiert), je [Rahmen, 1024], Rahmen à 80 ms."""
    import mlx.core as mx
    from parakeet_mlx.audio import get_logmel

    model = _encoder()
    mel = get_logmel(mx.array(audio16.astype(np.float32)), model.preprocessor_config)
    enc = model.encoder
    x = mel[None] if mel.ndim == 2 else mel
    lengths = mx.full((x.shape[0],), x.shape[-2], dtype=mx.int64)
    x, _ = enc.pre_encode(x, lengths)
    pos_emb = None
    if enc.pos_enc is not None:
        x, pos_emb = enc.pos_enc(x, offset=0)
    out = {}
    for i, layer in enumerate(enc.layers, start=1):
        x = layer(x, pos_emb=pos_emb, cache=None)
        if i in layers:
            out[i] = np.array(x[0].astype(mx.float32))
        if i >= max(layers):
            break
    return out


def trim_silence(audio: np.ndarray, sr: int, thresh_db: float = -40.0) -> np.ndarray:
    """Stille an Anfang und Ende weg (sonst vergleicht DTW Pausenlängen statt Aussprache)."""
    n = len(audio) // 160 * 160
    e = 20 * np.log10(np.sqrt((audio[:n].reshape(-1, 160) ** 2).mean(axis=1)) + 1e-9)
    idx = np.where(e > e.max() + thresh_db)[0]
    if len(idx) == 0:
        return audio
    a, b = max(0, idx[0] - 2) * 160, min(n, (idx[-1] + 3) * 160)
    return audio[a:b]


def dtw_distance(a: np.ndarray, b: np.ndarray) -> float:
    """Mittlerer Kosinus-Abstand entlang des besten DTW-Pfades (Schritte (1,0), (0,1), (1,1))."""
    an = a / (np.linalg.norm(a, axis=1, keepdims=True) + 1e-9)
    bn = b / (np.linalg.norm(b, axis=1, keepdims=True) + 1e-9)
    cost = 1.0 - an @ bn.T
    n, m = cost.shape
    acc = np.full((n + 1, m + 1), np.inf)
    steps = np.zeros((n + 1, m + 1))
    acc[0, 0] = 0.0
    for i in range(1, n + 1):
        ci = cost[i - 1]
        for j in range(1, m + 1):
            choices = (acc[i - 1, j], acc[i, j - 1], acc[i - 1, j - 1])
            k = int(np.argmin(choices))
            prev = ((i - 1, j), (i, j - 1), (i - 1, j - 1))[k]
            acc[i, j] = choices[k] + ci[j - 1]
            steps[i, j] = steps[prev] + 1
    return float(acc[n, m] / max(1.0, steps[n, m]))


def measure(system_dir: Path, ref_dir: Path, layers: list[int], cache: dict) -> dict:
    per = {}
    for ref_wav in sorted(ref_dir.glob("*.wav")):
        wav = system_dir / ref_wav.name
        if not wav.exists():
            continue
        key = ref_wav.stem
        if key not in cache:
            ra, rsr = load_wav(ref_wav, 16000)
            cache[key] = layer_features(trim_silence(ra, rsr), layers)
        sa, ssr = load_wav(wav, 16000)
        feats = layer_features(trim_silence(sa, ssr), layers)
        per[key] = {f"L{L}": round(dtw_distance(feats[L], cache[key][L]), 4) for L in layers}
    summary = {}
    for L in layers:
        vals = np.array([v[f"L{L}"] for v in per.values()])
        if len(vals):
            summary[f"L{L}"] = round(float(vals.mean()), 4)
    if summary:
        summary["mittel"] = round(float(np.mean(list(summary.values()))), 4)
    return {"system": system_dir.name, "referenz": ref_dir.name, "saetze": per, "zusammen": summary}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--ref", default=str(ROOT / "samples" / "referenz" / "thorsten-de"))
    ap.add_argument("--layers", default="8,12,16")
    args = ap.parse_args()
    layers = [int(x) for x in args.layers.split(",")]
    cache: dict = {}
    for d in args.dirs:
        res = measure(Path(d), Path(args.ref), layers, cache)
        (Path(d) / "akzent.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
        print(res["system"], json.dumps(res["zusammen"]), f"n={len(res['saetze'])}", flush=True)


if __name__ == "__main__":
    main()
