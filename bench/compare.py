"""End-to-end measures of several runs side by side, as a Markdown table, straight from the round logs.

    python bench/compare.py "argus-voice=bench/results/end_to_end/de-<time>/rounds.jsonl" "before=<rounds.jsonl>" [...]

Each argument is ``name=path``. A round with at least one tool call counts as a tool round (``tools``); "Claude" is
always the first sound of Claude's own words, not the acknowledgement.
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


def table(runs: list[tuple[str, list[dict]]]) -> str:
    def direct(rs):
        return [r for r in rs if not r.get("tools")]

    def tools(rs):
        return [r for r in rs if r.get("tools")]

    def every(rs):
        return rs

    lines = ["| Measure (median) | " + " | ".join(n for n, _ in runs) + " |", "|---|" + "---|" * len(runs)]

    def row(label, pick, key):
        lines.append(f"| {label} | " + " | ".join(fmt(med(pick(rs), key)) for _, rs in runs) + " |")

    def n(pick):
        return " / ".join(str(len(pick(rs))) for _, rs in runs)

    row("end of speech to first sound (acknowledgement or Claude)", every, "first_sound_ms")
    row(f"end of speech to Claude's first sound, direct answers (rounds: {n(direct)})", direct, "latency_ms")
    row(f"... rounds with tools (rounds: {n(tools)})", tools, "latency_ms")
    row("end of speech to the decision \"finished\"", every, "end_to_decision_ms")
    row("decision to turn start", every, "decision_to_turn_ms")
    row("turn start to first text, direct answers (the model's thinking time)", direct, "turn_to_first_text_ms")
    row("first text to first sentence, direct answers", direct, "first_text_to_sentence_ms")
    row("first sentence to sound, direct answers", direct, "sentence_to_sound_ms")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+", help="name=path to a rounds.jsonl")
    args = ap.parse_args()
    runs = []
    for spec in args.runs:
        name, path = spec.split("=", 1)
        runs.append((name, rows(Path(path).expanduser())))
    print(table(runs))


if __name__ == "__main__":
    main()
