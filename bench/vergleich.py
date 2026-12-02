"""Ende-zu-Ende-Kennzahlen neu gegen alt als Markdown-Tabelle, direkt aus den Messdateien (``runden.jsonl``).

    python bench/vergleich.py --neu <messung>/runden.jsonl --alt "Name=<runden.jsonl>" [--alt "Name=…"]

Alt und neu schreiben dieselben Felder je Runde (der Vorgänger hat sie eingeführt). Werkzeugrunden sind Runden mit
Werkzeug-Ansage; „Claude“ ist immer der erste Ton von Claudes eigenen Worten.
"""
from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def med(rs: list[dict], key: str) -> float | None:
    xs = [r[key] for r in rs if r.get(key) is not None]
    return statistics.median(xs) if xs else None


def fmt(x: float | None) -> str:
    return "–" if x is None else f"{x:.0f} ms"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--neu", required=True)
    ap.add_argument("--alt", action="append", default=[], help="Name=Pfad zu runden.jsonl des Vorgängers")
    args = ap.parse_args()
    runs = [("agent-voice-2", rows(Path(args.neu)))]
    for spec in args.alt:
        name, path = spec.split("=", 1)
        runs.append((name, rows(Path(path).expanduser())))

    def direct(rs):
        return [r for r in rs if r.get("ansage_ms") is None]

    def tools(rs):
        return [r for r in rs if r.get("ansage_ms") is not None]

    lines = ["| Kennzahl (Median) | " + " | ".join(n for n, _ in runs) + " |", "|---|" + "---|" * len(runs)]

    def row(label, pick, key):
        lines.append(f"| {label} | " + " | ".join(fmt(med(pick(rs), key)) for _, rs in runs) + " |")

    def n(pick):
        return " / ".join(str(len(pick(rs))) for _, rs in runs)

    every = lambda rs: rs  # noqa: E731
    row("Sprechende bis erster Laut (Quittung, Ansage oder Claude)", every, "erster_laut_ms")
    row(f"Sprechende bis erster Ton von Claude, direkte Antworten (Runden: {n(direct)})", direct, "latenz_ms")
    row(f"… Runden mit Werkzeugen (Runden: {n(tools)})", tools, "latenz_ms")
    row("Sprechende bis Werkzeug-Ansage", tools, "ansage_ms")
    row("Sprechende bis Entscheidung „fertig“", every, "ende_bis_entscheidung_ms")
    row("Entscheidung bis Turn-Start", every, "entscheidung_bis_turn_ms")
    row("Turn-Start bis erster Text, direkte Antworten (Denkzeit des Modells)", direct, "turn_bis_erster_text_ms")
    row("erster Text bis erster Satz, direkte Antworten", direct, "erster_text_bis_satz_ms")
    row("erster Satz bis Ton, direkte Antworten", direct, "satz_bis_ton_ms")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
