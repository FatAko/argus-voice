"""Übersicht über alle gemessenen Systeme: Mittelwerte je System mit 95-%-Bootstrap-Konfidenzintervall.

    python bench/bericht.py [--dir ~/.claude/agent-voice-v2/kandidaten] [--out docs/pruefstand.md]

Liest ``messung.json`` (Prüfstand) und ``zeiten.json`` (Erzeugung) aus jedem Unterordner ``<system>-<sprache>-<stimme>``.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from orte import MESSDATEN

ROOT = Path(__file__).resolve().parent.parent

# Spalte, Überschrift, Richtung (+1: größer ist besser, -1: kleiner ist besser, 0: beschreibend), Nachkommastellen
COLUMNS = [
    ("utmos", "UTMOS", +1, 2),
    ("dnsmos_ovr", "DNSMOS", +1, 2),
    ("lid_logodds", "Sprach-ID (log-odds)", +1, 1),
    ("cer", "CER %", -1, 1),
    ("wer", "WER %", -1, 1),
    ("sprecher_konstanz", "Konstanz", +1, 3),
    ("f0_umfang_ht", "Tonumfang HT", 0, 1),
    ("silben_pro_s", "Silben/s", 0, 1),
    ("bandbreite_khz", "Bandbr. kHz", 0, 1),
]
PERCENT = {"cer", "wer"}


def bootstrap_ci(vals: np.ndarray, n: int = 2000, seed: int = 0) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(vals), size=(n, len(vals)))
    means = vals[idx].mean(axis=1)
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def load(d: Path) -> dict | None:
    f = d / "messung.json"
    if not f.exists():
        return None
    m = json.loads(f.read_text(encoding="utf-8"))
    z = d / "zeiten.json"
    m["zeiten"] = json.loads(z.read_text(encoding="utf-8")) if z.exists() else {}
    return m


def col_values(m: dict, key: str) -> np.ndarray:
    if key == "sprecher_konstanz":
        embs = [np.array(v["_spk"]) for v in m["saetze"].values() if "_spk" in v]
        if len(embs) < 3:
            return np.array([])
        mean = np.mean(embs, axis=0)
        mean /= np.linalg.norm(mean) + 1e-9
        return np.array([float(e @ mean) for e in embs])
    vals = [v[key] for v in m["saetze"].values() if isinstance(v.get(key), (int, float))]
    return np.array(vals, dtype=np.float64)


def fmt(vals: np.ndarray, key: str, digits: int) -> str:
    if len(vals) == 0:
        return "–"
    scale = 100.0 if key in PERCENT else 1.0
    mean = vals.mean() * scale
    lo, hi = bootstrap_ci(vals)
    return f"{mean:.{digits}f} <small>[{lo * scale:.{digits}f}–{hi * scale:.{digits}f}]</small>"


def timing(m: dict) -> str:
    z = m.get("zeiten") or {}
    meta = z.get("_modell") or {}
    rows = [v for k, v in z.items() if not k.startswith("_")]
    if not rows:
        return "– | –"
    fc = sorted(r["first_chunk_ms"] for r in rows if r.get("first_chunk_ms") is not None)
    rtf = sorted(r["rtf"] for r in rows if r.get("rtf") is not None)
    fcs = f"{fc[len(fc) // 2]}" if fc else "–"
    rts = f"{rtf[len(rtf) // 2]:.2f}" if rtf else "–"
    mem = meta.get("mlx_peak_gb")
    return f"{fcs} | {rts}" + (f" | {mem}" if mem is not None else " | –")


def table(systems: list[tuple[str, dict]], lang: str) -> str:
    head = ["System"] + [c[1] for c in COLUMNS] + ["1. Stück ms", "RTF", "GB"]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for name, m in systems:
        cells = [f"`{name}`"]
        for key, _, _, digits in COLUMNS:
            cells.append(fmt(col_values(m, key), key, digits))
        cells.append(timing(m))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(MESSDATEN / "kandidaten"))
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    base = Path(args.dir)
    out = ["# Hörprüfstand: Übersicht", "",
           "Mittelwert je System über alle Testsätze, in Klammern das 95-%-Bootstrap-Konfidenzintervall. "
           "UTMOS: geschätzte Natürlichkeit (1–5). DNSMOS: Signalqualität/Artefakte (1–5). Sprach-ID: "
           "log p(Zielsprache) − log p(andere Sprache), fällt mit fremdem Akzent. CER/WER: Parakeet erkennt die Aufnahme wieder. "
           "Konstanz: Ähnlichkeit jedes Satzes zur mittleren Stimme (ECAPA). 1. Stück: erstes Audiostück nach Aufruf (Median), "
           "RTF: Rechenzeit/Tondauer (Median), GB: Spitzenspeicher MLX.", ""]
    for lang, title in (("de", "Deutsch"), ("en", "Englisch")):
        systems = []
        for d in sorted(base.iterdir()):
            if not d.is_dir() or f"-{lang}-" not in d.name:
                continue
            m = load(d)
            if m and m.get("sprache") == lang:
                systems.append((d.name, m))
        if not systems:
            continue
        systems.sort(key=lambda s: -float(np.mean(col_values(s[1], "utmos")) if len(col_values(s[1], "utmos")) else 0))
        out += [f"## {title}", "", table(systems, lang), ""]
    text = "\n".join(out)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
