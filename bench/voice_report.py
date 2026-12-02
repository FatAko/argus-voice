"""Overview of all measured voices: the mean per system with a 95 % bootstrap confidence interval.

    python bench/voice_report.py [--dir bench/results/voices] [--out bench/results/voices.md]
    python bench/voice_report.py --collect     copies the results of the recordings folders into bench/results/voices

Reads ``measurement.json`` (voice bench), ``timing.json`` (generation) and ``accent.json`` (accent measure) of every
system folder ``<system>-<lang>-<voice>``.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from paths import RESULTS, candidates

# column, heading, direction (+1: higher is better, -1: lower is better, 0: descriptive), decimals
COLUMNS = [
    ("utmos", "UTMOS", +1, 2),
    ("dnsmos_ovr", "DNSMOS", +1, 2),
    ("lid_logodds", "language ID (log-odds)", +1, 1),
    ("cer", "CER %", -1, 1),
    ("wer", "WER %", -1, 1),
    ("speaker_consistency", "consistency", +1, 3),
    ("f0_range_st", "pitch range st", 0, 1),
    ("syllables_per_s", "syllables/s", 0, 1),
    ("bandwidth_khz", "bandwidth kHz", 0, 1),
]
PERCENT = {"cer", "wer"}


def bootstrap_ci(vals: np.ndarray, n: int = 2000, seed: int = 0) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(vals), size=(n, len(vals)))
    means = vals[idx].mean(axis=1)
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def load(d: Path) -> dict | None:
    f = d / "measurement.json"
    if not f.exists():
        return None
    m = json.loads(f.read_text(encoding="utf-8"))
    for name, key in (("timing.json", "timing"), ("accent.json", "accent")):
        p = d / name
        m[key] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    return m


def speaker_similarities(sentences: dict) -> dict[str, float]:
    """Cosine similarity of every sentence's speaker embedding to the mean voice of all sentences."""
    embs = {k: np.array(v["_spk"]) for k, v in sentences.items() if "_spk" in v}
    if len(embs) < 3:
        return {}
    mean = np.mean(list(embs.values()), axis=0)
    mean /= np.linalg.norm(mean) + 1e-9
    return {k: round(float(e @ mean), 4) for k, e in embs.items()}


def col_values(m: dict, key: str) -> np.ndarray:
    if key == "speaker_consistency":
        sims = speaker_similarities(m["sentences"]) or {
            k: v["speaker_similarity"] for k, v in m["sentences"].items() if "speaker_similarity" in v}
        return np.array(list(sims.values()), dtype=np.float64)
    vals = [v[key] for v in m["sentences"].values() if isinstance(v.get(key), (int, float))]
    return np.array(vals, dtype=np.float64)


def fmt(vals: np.ndarray, key: str, digits: int) -> str:
    if len(vals) == 0:
        return "–"
    scale = 100.0 if key in PERCENT else 1.0
    mean = vals.mean() * scale
    lo, hi = bootstrap_ci(vals)
    return f"{mean:.{digits}f} [{lo * scale:.{digits}f}–{hi * scale:.{digits}f}]"


def timing(m: dict) -> str:
    z = m.get("timing") or {}
    meta = z.get("_model") or {}
    rows = [v for k, v in z.items() if not k.startswith("_")]
    if not rows:
        return "– | – | –"
    fc = sorted(r["first_chunk_ms"] for r in rows if r.get("first_chunk_ms") is not None)
    rtf = sorted(r["rtf"] for r in rows if r.get("rtf") is not None)
    fcs = f"{fc[len(fc) // 2]}" if fc else "–"
    rts = f"{rtf[len(rtf) // 2]:.2f}" if rtf else "–"
    mem = meta.get("peak_rss_gb", meta.get("mlx_peak_gb"))
    return f"{fcs} | {rts} | {mem if mem is not None else '–'}"


def table(systems: list[tuple[str, dict]]) -> str:
    head = ["system"] + [c[1] for c in COLUMNS] + ["accent", "1st chunk ms", "RTF", "GB"]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for name, m in systems:
        cells = [f"`{name}`"]
        for key, _, _, digits in COLUMNS:
            cells.append(fmt(col_values(m, key), key, digits))
        acc = (m.get("accent") or {}).get("summary", {}).get("mean")
        cells.append("–" if acc is None else f"{acc:.3f}")
        cells.append(timing(m))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _portable(text: str) -> str:
    """Local paths in result files are written relative to the home folder."""
    return text.replace(str(Path.home()), "~")


def collect(target: Path) -> None:
    """Copies the result files of every recordings folder (without audio) into ``target``: voice bench and timing
    from the test sentences, the accent measure from the Thorsten corpus. Speaker embeddings are replaced by their
    similarity to the mean voice, which is all the report needs."""
    for base in (candidates(), candidates("thorsten")):
        for d in sorted(p for p in base.iterdir() if p.is_dir()):
            out = target / d.name
            m = d / "measurement.json"
            if m.is_file():
                data = json.loads(m.read_text(encoding="utf-8"))
                if base == candidates("thorsten") and (out / "measurement.json").exists():
                    continue  # the test sentences come first; the Thorsten corpus only where nothing else exists
                sims = speaker_similarities(data["sentences"])
                for k, v in data["sentences"].items():
                    v.pop("_spk", None)
                    if k in sims:
                        v["speaker_similarity"] = sims[k]
                out.mkdir(parents=True, exist_ok=True)
                (out / "measurement.json").write_text(_portable(json.dumps(data, indent=1, ensure_ascii=False)) + "\n",
                                                      encoding="utf-8")
            for name in ("timing.json", "accent.json"):
                src = d / name
                if src.is_file() and not (name == "timing.json" and base == candidates("thorsten")):
                    out.mkdir(parents=True, exist_ok=True)
                    (out / name).write_text(_portable(src.read_text(encoding="utf-8")), encoding="utf-8")
            if out.exists():
                print(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(RESULTS / "voices"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--collect", action="store_true")
    args = ap.parse_args()
    base = Path(args.dir)
    if args.collect:
        collect(base)
        return
    out = ["# Voice bench: overview", "",
           "Mean per system over all test sentences, in brackets the 95 % bootstrap confidence interval. UTMOS: "
           "estimated naturalness (1-5). DNSMOS: signal quality and artifacts (1-5). Language ID: log p(target "
           "language) - log p(other language), falls with a foreign accent. CER/WER: Parakeet recognizes the recording "
           "again. Consistency: similarity of every sentence to the mean voice (ECAPA). Accent: distance to a native "
           "speaker (German only, smaller is closer). 1st chunk: first audio chunk after the call (median), RTF: "
           "compute time per second of audio (median), GB: peak memory.", ""]
    for lang, title in (("de", "German"), ("en", "English")):
        systems = []
        for d in sorted(base.iterdir()):
            if not d.is_dir() or f"-{lang}-" not in d.name:
                continue
            m = load(d)
            if m and m.get("lang") == lang:
                systems.append((d.name, m))
        if not systems:
            continue
        systems.sort(key=lambda s: -float(np.mean(col_values(s[1], "utmos")) if len(col_values(s[1], "utmos")) else 0))
        out += [f"## {title}", "", table(systems), ""]
    text = "\n".join(out)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
