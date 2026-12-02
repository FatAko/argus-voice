"""Selbsttest der Sprach-Engine: Geräusche, Denkpausen, Satzende, Unterbrechen, Echo. Ohne Mikrofon, ohne Claude.

    python bench/selbsttest.py [--backend mixed|zonos|phonon] [--out docs/selbsttest.md] [--only noise,pause,…]

Startet die Engine im Einspeise-Modus (Lautsprecher stumm, Zeitmessung läuft), spielt synthetische Geräusche und
gesprochene Sätze ein (Pocket TTS, Stimme „michael“, wie im Selbsttest des Vorgängers: eine andere Stimme als die des
Agenten) und simuliert Antworten von Claude als Textstrom. Prüft dieselben Fälle wie der Vorgänger, damit die Zahlen
vergleichbar sind, und zusätzlich das vorläufige Einreichen (Pause nach fertig klingendem Satz, dann weiter).
"""
from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_driver import Engine, call  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CLIPS = Path.home() / ".claude" / "agent-voice-v2" / "testsaetze"
LONG = {
    "de": ("Köln hat eine Menge zu bieten. Der Dom ist natürlich das Wahrzeichen und lohnt sich auch von innen. "
           "Danach kannst du am Rhein entlang spazieren und in der Altstadt ein Kölsch trinken. "
           "Wer Kunst mag, geht ins Museum Ludwig gleich neben dem Dom. "
           "Und abends lohnt sich ein Blick vom Triangle-Turm auf die beleuchtete Stadt."),
    "en": ("Cologne has a lot to offer. The cathedral is of course the landmark, and it is worth going inside too. "
           "After that you can walk along the Rhine and have a beer in the old town. "
           "If you like art, the Museum Ludwig is right next to the cathedral. "
           "And in the evening, the view from the Triangle tower over the city lights is well worth it."),
}
PARTS = {"de": ("gern", "aehm", "uebersicht"), "en": ("like", "um", "overview")}
KEYS = {"de": ("gern", "bersicht"), "en": ("like", "overview")}
STOP = {"de": "stopp", "en": "stop"}
ASK = {"de": "koeln", "en": "cologne"}


def clip(lang: str, name: str) -> Path:
    return CLIPS / f"{lang}_{name}.wav"


def audio(path: Path) -> np.ndarray:
    return sf.read(path, dtype="float32")[0]


def silence(s: float) -> np.ndarray:
    return np.zeros(int(s * 16000), dtype=np.float32)


def write(name: str, a: np.ndarray) -> Path:
    p = CLIPS / f"_{name}.wav"
    sf.write(p, a, 16000)
    return p


def noise_clips() -> dict[str, Path]:
    rng = np.random.default_rng(7)
    sr = 16000
    clips = {"Stille (4 s)": silence(4.0), "Rauschen (4 s)": (rng.standard_normal(4 * sr) * 0.006).astype(np.float32)}
    typing = np.zeros(5 * sr, dtype=np.float32)
    pos = 2000
    while pos < len(typing) - 400:
        n = 160
        typing[pos:pos + n] += (rng.standard_normal(n) * np.exp(-np.arange(n) / 25.0) * 0.35).astype(np.float32)
        pos += int(rng.uniform(0.09, 0.3) * sr)
    clips["Tippen (5 s, synthetische Klicks)"] = typing
    cough = np.zeros(4 * sr, dtype=np.float32)
    for start in (0.4, 1.6, 2.9):
        n = int(0.28 * sr)
        burst = np.convolve(rng.standard_normal(n), np.ones(6) / 6, mode="same")
        env = np.minimum(np.arange(n) / 200.0, 1.0) * np.exp(-np.arange(n) / (0.07 * sr))
        cough[int(start * sr): int(start * sr) + n] += (burst * env * 0.9).astype(np.float32)
    clips["Husten (3 Stöße, synthetisch)"] = cough
    return {name: write(f"geraeusch_{i}", a) for i, (name, a) in enumerate(clips.items())}


def utterances(events: list[dict]) -> list[dict]:
    return [e for e in events if e["type"] == "utterance"]


def finals(events: list[dict]) -> list[dict]:
    """Was am Ende bei Claude ankommt: endgültige und bestätigte vorläufige Äußerungen, ohne zurückgezogene."""
    retracted = {e["id"] for e in events if e["type"] == "utterance_retracted"}
    return [u for u in utterances(events) if u["id"] not in retracted]


class Results(list):
    def append(self, item) -> None:  # jede Prüfung sofort zeigen, falls ein späterer Teil abbricht
        super().append(item)
        print(("  ok   " if item[3] else "  FEHL ") + f"{item[0]}: {item[2]}", flush=True)


def run(eng: Engine, path: Path, settle: float) -> list[dict]:
    eng.idle(20)
    eng.drain()
    eng.inject(path)
    time.sleep(sf.info(path).duration + settle)
    eng.idle(15)
    return eng.drain()


def test_noise(eng: Engine, results: list) -> None:
    for name, path in noise_clips().items():
        ev = run(eng, path, 1.5)
        u = utterances(ev)
        results.append((f"Kein Text aus: {name}", "0 Äußerungen", f"{len(u)}" + (f": {u[0]['text']!r}" if u else ""), not u))
    for lang in ("de", "en"):
        ev = run(eng, clip(lang, "real"), 2.0)
        u = finals(ev)
        results.append((f"Gegenprobe ({lang}): echte Sprache wird erkannt", "1 Äußerung, richtige Sprache",
                        " | ".join(f"{x['text']!r} ({x['lang']})" for x in u) or "nichts",
                        len(u) == 1 and u[0]["lang"] == lang))


def test_pauses(eng: Engine, results: list) -> None:
    for lang in ("de", "en"):
        p1, p2, p3 = (audio(clip(lang, n)) for n in PARTS[lang])
        for a, b in ((0.9, 0.8), (1.3, 1.2)):
            path = write(f"pause_{lang}_{a}", np.concatenate([p1, silence(a), p2, silence(b), p3]))
            ev = run(eng, path, 3.5)
            f = finals(ev)
            text = f[-1]["text"].lower() if f else ""
            ok = len(f) == 1 and all(k in text for k in KEYS[lang])
            label = "„Ich hätte gern … ähm … eine Übersicht …“" if lang == "de" else "„I would like … um … an overview …“"
            results.append((f"Denkpausen {a} s und {b} s ({lang}): {label}", "1 Äußerung mit dem ganzen Satz",
                            f"{len(f)}: " + " | ".join(repr(x['text']) for x in f), ok))


def test_continue(eng: Engine, results: list) -> None:
    """Neu: fertig klingender Satz, 0,6 s Pause, dann geht es weiter. Vorläufig eingereicht, zurückgezogen, ganz neu."""
    for lang in ("de", "en"):
        a, b = audio(clip(lang, "befehl")), audio(clip(lang, "frage"))
        path = write(f"weiter_{lang}", np.concatenate([a, silence(0.6), b]))
        ev = run(eng, path, 3.5)
        u = utterances(ev)
        retracted = [e for e in ev if e["type"] == "utterance_retracted"]
        f = finals(ev)
        ok = len(f) == 1 and len(f[0]["text"]) > 30
        results.append((f"Weitersprechen nach 0,6 s Pause ({lang})", "am Ende 1 Äußerung mit beiden Sätzen",
                        f"{len(u)} gemeldet, {len(retracted)} zurückgezogen, bei Claude: "
                        + " | ".join(repr(x['text']) for x in f), ok))


def test_decision(eng: Engine, results: list, stats: dict) -> None:
    """Satzende-Entscheidung und erster Laut (Quittung) bei fertigen Äußerungen, je Sprache mehrfach."""
    dec, first, conf = [], [], []
    for _ in range(2):
        for lang in ("de", "en"):
            for name in ("real", "frage", "befehl"):
                eng.idle(20)
                eng.drain()
                eng.inject(clip(lang, name))
                u = eng.wait("utterance", 20)
                if not u:
                    continue
                dec.append(u["decision_ms"])
                if u["status"] == "provisional":
                    c = eng.wait("utterance_confirmed", 6, id=u["id"])
                    if c:
                        conf.append(c["confirm_ms"])
                a = eng.wait("reply_audio_start", 3, kind="ack")
                if a and a.get("latency_ms") is not None:
                    first.append(a["latency_ms"])
                call(eng.sock, "/stop")
    stats["decision"], stats["first"], stats["confirm"] = dec, first, conf
    med = statistics.median(dec) if dec else None
    results.append(("Sprechende bis Entscheidung, fertige Äußerungen (12)", "Median ≤ 267 ms (Vorgänger)",
                    f"Median {med:.0f} ms, max {max(dec)} ms" if dec else "keine", med is not None and med <= 267))
    if first:
        mf = statistics.median(first)
        results.append(("Sprechende bis erster Laut (Quittung)", "Median ≤ 298 ms (Vorgänger)",
                        f"Median {mf:.0f} ms ({len(first)} Quittungen)", mf <= 298))


def test_barge(eng: Engine, results: list, label: str, offsets=(1.2, 1.6, 1.9, 2.3)) -> list:
    times = []
    for lang in ("de", "en"):
        for k, off in enumerate(offsets[:2] if lang == "en" else offsets):
            eng.idle(20)
            eng.drain()
            turn = eng.reply(LONG[lang])
            if not eng.wait("reply_audio_start", 20, reply=turn):
                continue
            time.sleep(off)
            eng.inject(clip(lang, STOP[lang]))
            pause = eng.wait("barge_pause", 5)
            u = eng.wait("utterance", 10)
            times.append((pause.get("since_inject_ms") if pause else None, bool(u and u.get("stop")), lang))
            call(eng.sock, "/stop")
    ok = times and all(t[0] is not None and t[0] <= 300 and t[1] for t in times)
    results.append((f"Unterbrechen ({label}): erster Laut bis Verstummen", "≤ 300 ms, „Stopp“/„Stop“ erkannt",
                    ", ".join(f"{t[0]} ms" for t in times) + f"; Stopp erkannt {sum(t[1] for t in times)}/{len(times)}",
                    bool(ok)))
    return times


def test_noise_while_speaking(eng: Engine, results: list) -> None:
    noises = noise_clips()
    for name in ("Tippen (5 s, synthetische Klicks)", "Husten (3 Stöße, synthetisch)"):
        eng.idle(20)
        eng.drain()
        turn = eng.reply(LONG["de"])
        if not eng.wait("reply_audio_start", 20, reply=turn):
            continue
        time.sleep(0.8)
        eng.inject(noises[name])
        done = eng.wait("reply_done", 90, reply=turn)
        ev = eng.drain()
        pauses = sum(e["type"] == "barge_pause" for e in ev)
        u = utterances(ev)
        complete = bool(done) and not done.get("interrupted")
        results.append((f"{name.split(' (')[0]}, während die Stimme spricht", "Antwort läuft zu Ende, kein Text",
                        f"{pauses} kurze Pausen, {len(u)} Äußerungen, vollständig: {'ja' if complete else 'nein'}",
                        complete and not u))


def test_echo(backend_flags: list, results: list, stats: dict) -> None:
    eng = Engine(*backend_flags, "--mute-output", "--no-greeting", "--no-ack", "--aec", "on", "--echo-sim", "0.5", "0.05")
    try:
        eng.idle(10)
        eng.drain()
        turn = eng.reply(LONG["de"])
        done = eng.wait("reply_done", 90, reply=turn)
        ev = eng.drain()
        pauses = sum(e["type"] == "barge_pause" for e in ev)
        complete = bool(done) and not done.get("interrupted")
        results.append(("Echo mit Echounterdrückung: Agent hört sich selbst (−6 dB, 50 ms)",
                        "0 Selbstunterbrechungen, Antwort vollständig",
                        f"{pauses} Pausen, vollständig: {'ja' if complete else 'nein'}", pauses == 0 and complete))
        times = test_barge(eng, results, "trotz Lautsprecher-Echo", offsets=(1.0, 1.5, 2.0, 2.6, 3.3))
        stats["barge_echo"] = [t[0] for t in times if t[0] is not None]
    finally:
        eng.close()


def report(results: list, stats: dict, out: Path | None, backend: str) -> None:
    lines = ["# Selbsttest der Sprach-Engine", "",
             f"Zeitpunkt: {time.strftime('%Y-%m-%d %H:%M')}, Stimme: {backend}. Audio wird eingespeist statt "
             "aufgenommen (Testsätze: Pocket TTS, Stimme „michael“, wie beim Vorgänger); Echo, Tippen und Husten "
             "sind synthetisch, Antworten von Claude simuliert (Textstrom).", "",
             "| Prüfung | Erwartung | Ergebnis | bestanden |", "|---|---|---|---|"]
    for name, expect, got, ok in results:
        lines.append(f"| {name} | {expect} | {got} | {'ja' if ok else '**nein**'} |")
    passed = sum(1 for r in results if r[3])
    lines += ["", f"**{passed} von {len(results)} Prüfungen bestanden.**", ""]
    for k, v in stats.items():
        if v:
            lines.append(f"- {k}: Median {statistics.median(v):.0f} ms, min {min(v)}, max {max(v)} (n={len(v)})")
    text = "\n".join(lines) + "\n"
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    print(text)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", default="mixed", choices=["mixed", "zonos", "phonon"])
    ap.add_argument("--out", default=str(ROOT / "docs" / "selbsttest.md"))
    ap.add_argument("--only", default="noise,pause,continue,decision,barge,speaking,echo")
    args = ap.parse_args()
    only = set(args.only.split(","))
    flags = ["--backend", args.backend]
    results: list = Results()
    stats: dict = {}
    eng = Engine(*flags, "--mute-output", "--no-greeting", "--aec", "off")
    backend = eng.ready.get("voice", args.backend)
    try:
        if "noise" in only:
            print("Geräusche …", flush=True)
            test_noise(eng, results)
        if "pause" in only:
            print("Denkpausen …", flush=True)
            test_pauses(eng, results)
        if "continue" in only:
            print("Weitersprechen …", flush=True)
            test_continue(eng, results)
        if "decision" in only:
            print("Satzende-Latenz …", flush=True)
            test_decision(eng, results, stats)
        if "barge" in only:
            print("Unterbrechen (Kopfhörer) …", flush=True)
            t = test_barge(eng, results, "Kopfhörer, kein Echo")
            stats["barge_headphones"] = [x[0] for x in t if x[0] is not None]
        if "speaking" in only:
            print("Geräusche während die Stimme spricht …", flush=True)
            test_noise_while_speaking(eng, results)
    finally:
        eng.close()
    if "echo" in only:
        print("Echo …", flush=True)
        test_echo(flags, results, stats)
    report(results, stats, Path(args.out) if args.out else None, backend)


if __name__ == "__main__":
    main()
