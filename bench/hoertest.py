"""Blind-Hörtest bauen: ausgewählte Sätze je System als MP3 plus eine Seite zum Bewerten.

    python bench/hoertest.py --out <ordner>

Die Seite mischt je Satz die Fassungen blind (A, B, C …, feste Reihenfolge je Satz, damit ein Neuladen nichts
ändert), nimmt Bewertungen 1–5 (Natürlichkeit) und für Deutsch „Akzent hörbar?“ entgegen und speichert sie in der
Datenbank des Artefakts (Sammlung ``bewertungen``). Erst „Auflösen“ zeigt, welches System welches war, mit den
Mittelwerten der Bewertungen und den Messwerten des Prüfstands daneben.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from orte import MESSDATEN

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = MESSDATEN / "kandidaten"

SYSTEMS = {
    "de": [
        ("pocket-de-alba", "Pocket TTS, alba (bisheriger Standard)", "alt"),
        ("pocket-de-juergen", "Pocket TTS, juergen (bisher einzige deutsche Stimme)", "alt"),
        ("zonos3s-de-liesel", "ZONOS3-Mini, Liesel, mit Startmarke (so klingt der erste Satz jeder Antwort)", "neu"),
        ("zsweep-de-liesel-never-t0.75", "ZONOS3-Mini, Liesel, ohne Startmarke (so klingen alle weiteren Sätze)", "neu"),
        ("zsweep-de-eva-never-t0.75", "ZONOS3-Mini, eigene Stimme aus HUI-Aufnahmen (Eva K, CC0)", "versuch"),
        ("voxtral-de-de_female", "Voxtral 4B, de_female (Referenz, zu langsam für live)", "referenz"),
    ],
    "en": [
        ("pocket-en-alba", "Pocket TTS, alba (bisheriger Standard)", "alt"),
        ("phonon31-en-hadley", "Phonon 31M, Hadley (neuer Standard)", "neu"),
        ("phonon31-en-zoey", "Phonon 31M, Zoey", "neu"),
        ("zonos3s-en-savannah", "ZONOS3-Mini, Savannah (mit Startmarke)", "neu"),
        ("voxtral-en-casual_female", "Voxtral 4B, casual_female (Referenz, zu langsam für live)", "referenz"),
    ],
}
SENTENCES = ["e01", "e02", "f02", "g01", "g02", "t01", "z02", "l01"]


def metrics(system: str) -> dict:
    f = SAMPLES / system / "messung.json"
    if not f.exists():
        return {}
    z = json.loads(f.read_text(encoding="utf-8")).get("zusammen", {})
    pick = {k: z[k]["mittel"] for k in ("utmos", "dnsmos_ovr", "cer") if k in z}
    return pick


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    out = Path(args.out)
    (out / "audio").mkdir(parents=True, exist_ok=True)
    corpus = {c["id"]: c for c in json.loads((ROOT / "bench" / "corpus" / "saetze.json").read_text(encoding="utf-8"))["saetze"]}
    data = {"sprachen": {}, "systeme": {}}
    for lang, systems in SYSTEMS.items():
        items = []
        for sid in SENTENCES:
            versions = []
            for sys_name, label, group in systems:
                wav = SAMPLES / sys_name / f"{sid}.wav"
                if not wav.exists():
                    continue
                key = hashlib.sha1(f"{sys_name}/{sid}".encode()).hexdigest()[:10]
                mp3 = out / "audio" / f"{key}.mp3"
                if not mp3.exists():
                    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(wav), "-ac", "1", "-codec:a",
                                    "libmp3lame", "-b:a", "160k", str(mp3)], check=True)
                versions.append({"system": sys_name, "datei": f"audio/{key}.mp3"})
            # feste, aber gemischte Reihenfolge je Satz
            versions.sort(key=lambda v: hashlib.sha1(f"{lang}{sid}{v['system']}".encode()).hexdigest())
            items.append({"id": sid, "text": corpus[sid][lang], "fassungen": versions})
        data["sprachen"][lang] = items
        for sys_name, label, group in systems:
            data["systeme"][sys_name] = {"name": label, "gruppe": group, "messung": metrics(sys_name)}
    (out / "daten.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    n = sum(len(i["fassungen"]) for items in data["sprachen"].values() for i in items)
    print(f"{n} Hörproben in {out}")


if __name__ == "__main__":
    main()
