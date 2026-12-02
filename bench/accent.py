"""Accent measure: how close is the pronunciation of a voice to a native speaker saying the same sentence?

    python bench/accent.py <candidates-thorsten>/<system> [...] [--ref bench/corpus/thorsten-de] [--layers 8,12,16]

Method after Bartelds et al. (2022, "Neural representations for modeling variation in speech"): both recordings of the
same sentence run through a multilingual speech recognition network (here the FastConformer encoder of Parakeet, which
knows German); the features of a middle layer (where pronunciation sits, less the speaker) are aligned with DTW; the
mean cosine distance along the path is the distance. Bartelds found r = -0.87 with human ratings of nativeness, also
with a single reference speaker (-0.86).

Result per system: mean distance over all sentences (smaller = closer to the native speaker), per layer and averaged.
Part of the distance is always the other speaker and synthesis as such; voices are therefore comparable with each
other, calibrated on anchors: a native voice and clearly English-coloured ones.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from paths import CORPUS
from voice_bench import load_wav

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
    """Outputs of the requested encoder layers (1-based), each [frames, 1024], frames of 80 ms."""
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
    """Drops the silence at the start and the end (otherwise DTW compares pause lengths, not pronunciation)."""
    n = len(audio) // 160 * 160
    e = 20 * np.log10(np.sqrt((audio[:n].reshape(-1, 160) ** 2).mean(axis=1)) + 1e-9)
    idx = np.where(e > e.max() + thresh_db)[0]
    if len(idx) == 0:
        return audio
    a, b = max(0, idx[0] - 2) * 160, min(n, (idx[-1] + 3) * 160)
    return audio[a:b]


def dtw_distance(a: np.ndarray, b: np.ndarray) -> float:
    """Mean cosine distance along the best DTW path (steps (1,0), (0,1), (1,1))."""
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
        summary["mean"] = round(float(np.mean(list(summary.values()))), 4)
    return {"system": system_dir.name, "reference": ref_dir.name, "sentences": per, "summary": summary}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--ref", default=str(CORPUS / "thorsten-de"))
    ap.add_argument("--layers", default="8,12,16")
    args = ap.parse_args()
    layers = [int(x) for x in args.layers.split(",")]
    cache: dict = {}
    for d in args.dirs:
        res = measure(Path(d), Path(args.ref), layers, cache)
        (Path(d) / "accent.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
        print(res["system"], json.dumps(res["summary"]), f"n={len(res['sentences'])}", flush=True)


if __name__ == "__main__":
    main()
