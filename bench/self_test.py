"""Self test of the speech engine: noise, thinking pauses, end of turn, interruptions, echo. No microphone, no Claude.

    python bench/self_test.py [--out bench/results/self_test.md] [--only noise,pause,...]

Starts the engine in injection mode (silent output; timing goes on), plays synthetic noise and spoken test utterances
into it (made by ``test_clips.py``: Pocket TTS, voice "michael", as in the predecessor's self test - not the agent's
voice) and simulates Claude's replies as a text stream. It checks the same cases as the predecessor, so the numbers stay
comparable, and in addition the provisional submit (a pause after a sentence that sounds finished, then more).
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from engine_driver import Engine, call
from paths import RESULTS, TEST_CLIPS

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
PARTS = ("would_like", "um", "overview")
KEYS = {"de": ("gern", "bersicht"), "en": ("like", "overview")}  # words the whole sentence must contain


def clip(lang: str, name: str) -> Path:
    return TEST_CLIPS / f"{lang}_{name}.wav"


def audio(path: Path) -> np.ndarray:
    return sf.read(path, dtype="float32")[0]


def silence(s: float) -> np.ndarray:
    return np.zeros(int(s * 16000), dtype=np.float32)


def write(name: str, a: np.ndarray) -> Path:
    p = TEST_CLIPS / f"_{name}.wav"
    sf.write(p, a, 16000)
    return p


def noise_clips() -> dict[str, Path]:
    rng = np.random.default_rng(7)
    sr = 16000
    clips = {"silence (4 s)": silence(4.0), "noise (4 s)": (rng.standard_normal(4 * sr) * 0.006).astype(np.float32)}
    typing = np.zeros(5 * sr, dtype=np.float32)
    pos = 2000
    while pos < len(typing) - 400:
        n = 160
        typing[pos:pos + n] += (rng.standard_normal(n) * np.exp(-np.arange(n) / 25.0) * 0.35).astype(np.float32)
        pos += int(rng.uniform(0.09, 0.3) * sr)
    clips["typing (5 s, synthetic clicks)"] = typing
    cough = np.zeros(4 * sr, dtype=np.float32)
    for start in (0.4, 1.6, 2.9):
        n = int(0.28 * sr)
        burst = np.convolve(rng.standard_normal(n), np.ones(6) / 6, mode="same")
        env = np.minimum(np.arange(n) / 200.0, 1.0) * np.exp(-np.arange(n) / (0.07 * sr))
        cough[int(start * sr): int(start * sr) + n] += (burst * env * 0.9).astype(np.float32)
    clips["coughing (3 bursts, synthetic)"] = cough
    return {name: write(f"noise_{i}", a) for i, (name, a) in enumerate(clips.items())}


def utterances(events: list[dict]) -> list[dict]:
    return [e for e in events if e["type"] == "utterance"]


def finals(events: list[dict]) -> list[dict]:
    """What finally reaches Claude: final and confirmed provisional utterances, without retracted ones."""
    retracted = {e["id"] for e in events if e["type"] == "utterance_retracted"}
    return [u for u in utterances(events) if u["id"] not in retracted]


class Results(list):
    def append(self, item) -> None:  # show every check at once, in case a later part breaks off
        super().append(item)
        print(("  ok   " if item[3] else "  FAIL ") + f"{item[0]}: {item[2]}", flush=True)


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
        results.append((f"no text from: {name}", "0 utterances", f"{len(u)}" + (f": {u[0]['text']!r}" if u else ""), not u))
    for lang in ("de", "en"):
        ev = run(eng, clip(lang, "real"), 2.0)
        u = finals(ev)
        results.append((f"counter-check ({lang}): real speech is recognized", "1 utterance, right language",
                        " | ".join(f"{x['text']!r} ({x['lang']})" for x in u) or "nothing",
                        len(u) == 1 and u[0]["lang"] == lang))


def test_pauses(eng: Engine, results: list) -> None:
    for lang in ("de", "en"):
        p1, p2, p3 = (audio(clip(lang, n)) for n in PARTS)
        for a, b in ((0.9, 0.8), (1.3, 1.2)):
            path = write(f"pause_{lang}_{a}", np.concatenate([p1, silence(a), p2, silence(b), p3]))
            ev = run(eng, path, 3.5)
            f = finals(ev)
            text = f[-1]["text"].lower() if f else ""
            ok = len(f) == 1 and all(k in text for k in KEYS[lang])
            label = '"Ich hätte gern ... ähm ... eine Übersicht ..."' if lang == "de" else '"I would like ... um ... an overview ..."'
            results.append((f"thinking pauses of {a} s and {b} s ({lang}): {label}", "1 utterance with the whole sentence",
                            f"{len(f)}: " + " | ".join(repr(x['text']) for x in f), ok))


def test_continue(eng: Engine, results: list) -> None:
    """A sentence that sounds finished, a 0.6 s pause, then more: submitted provisionally, retracted, submitted whole."""
    for lang in ("de", "en"):
        a, b = audio(clip(lang, "command")), audio(clip(lang, "question"))
        path = write(f"continue_{lang}", np.concatenate([a, silence(0.6), b]))
        ev = run(eng, path, 3.5)
        u = utterances(ev)
        retracted = [e for e in ev if e["type"] == "utterance_retracted"]
        f = finals(ev)
        ok = len(f) == 1 and len(f[0]["text"]) > 30
        results.append((f"speaking on after a 0.6 s pause ({lang})", "in the end 1 utterance with both sentences",
                        f"{len(u)} reported, {len(retracted)} retracted, reaching Claude: "
                        + " | ".join(repr(x['text']) for x in f), ok))


def test_decision(eng: Engine, results: list, stats: dict) -> None:
    """End-of-turn decision and first sound (acknowledgement) for finished utterances, several per language."""
    dec, first, conf = [], [], []
    for _ in range(2):
        for lang in ("de", "en"):
            for name in ("real", "question", "command"):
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
    stats["decision"], stats["first_sound"], stats["confirm"] = dec, first, conf
    med = statistics.median(dec) if dec else None
    results.append(("end of speech to decision, finished utterances (12)", "median <= 267 ms (predecessor)",
                    f"median {med:.0f} ms, max {max(dec)} ms" if dec else "none", med is not None and med <= 267))
    if first:
        mf = statistics.median(first)
        results.append(("end of speech to first sound (acknowledgement)", "median <= 298 ms (predecessor)",
                        f"median {mf:.0f} ms ({len(first)} acknowledgements)", mf <= 298))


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
            eng.inject(clip(lang, "stop"))
            pause = eng.wait("barge_pause", 5)
            u = eng.wait("utterance", 10)
            times.append((pause.get("since_inject_ms") if pause else None, bool(u and u.get("stop")), lang))
            call(eng.sock, "/stop")
    ok = times and all(t[0] is not None and t[0] <= 300 and t[1] for t in times)
    results.append((f"interrupting ({label}): first sound to silence", '<= 300 ms, "Stopp"/"Stop" recognized',
                    ", ".join(f"{t[0]} ms" for t in times) + f"; stop recognized {sum(t[1] for t in times)}/{len(times)}",
                    bool(ok)))
    return times


def test_noise_while_speaking(eng: Engine, results: list) -> None:
    noises = noise_clips()
    for name in ("typing (5 s, synthetic clicks)", "coughing (3 bursts, synthetic)"):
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
        results.append((f"{name.split(' (')[0]} while the voice speaks", "the reply plays to the end, no text",
                        f"{pauses} short pauses, {len(u)} utterances, complete: {'yes' if complete else 'no'}",
                        complete and not u))


def test_echo(results: list, stats: dict) -> None:
    eng = Engine("--mute-output", "--no-greeting", "--no-ack", "--aec", "on", "--echo-sim", "0.5", "0.05")
    try:
        eng.idle(10)
        eng.drain()
        turn = eng.reply(LONG["de"])
        done = eng.wait("reply_done", 90, reply=turn)
        ev = eng.drain()
        pauses = sum(e["type"] == "barge_pause" for e in ev)
        complete = bool(done) and not done.get("interrupted")
        results.append(("echo with echo cancellation: the agent hears itself (-6 dB, 50 ms)",
                        "0 self-interruptions, reply complete",
                        f"{pauses} pauses, complete: {'yes' if complete else 'no'}", pauses == 0 and complete))
        times = test_barge(eng, results, "despite loudspeaker echo", offsets=(1.0, 1.5, 2.0, 2.6, 3.3))
        stats["barge_echo"] = [t[0] for t in times if t[0] is not None]
    finally:
        eng.close()


def report(results: list, stats: dict, out: Path | None, voice: str) -> None:
    lines = ["# Self test of the speech engine", "",
             f"Run: {time.strftime('%Y-%m-%d %H:%M')}, voice: {voice}. Audio is injected instead of recorded (test "
             'utterances: Pocket TTS, voice "michael", as for the predecessor); echo, typing and coughing are '
             "synthetic, Claude's replies are simulated (text stream).", "",
             "| Check | Expected | Result | Passed |", "|---|---|---|---|"]
    for name, expect, got, ok in results:
        lines.append(f"| {name} | {expect} | {got} | {'yes' if ok else '**no**'} |")
    passed = sum(1 for r in results if r[3])
    lines += ["", f"**{passed} of {len(results)} checks passed.**", ""]
    for k, v in stats.items():
        if v:
            lines.append(f"- {k}: median {statistics.median(v):.0f} ms, min {min(v)}, max {max(v)} (n={len(v)})")
    text = "\n".join(lines) + "\n"
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        data = {"run": time.strftime("%Y-%m-%d %H:%M"), "voice": voice, "passed": passed, "checks": len(results),
                "results": [{"check": n, "expected": e, "result": g, "passed": bool(o)} for n, e, g, o in results],
                "stats": stats}
        out.with_suffix(".json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(text)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(RESULTS / "self_test.md"))
    ap.add_argument("--only", default="noise,pause,continue,decision,barge,speaking,echo")
    args = ap.parse_args()
    only = set(args.only.split(","))
    results: list = Results()
    stats: dict = {}
    eng = Engine("--mute-output", "--no-greeting", "--aec", "off")
    voice = eng.ready.get("voice", "?")
    try:
        if "noise" in only:
            print("noise ...", flush=True)
            test_noise(eng, results)
        if "pause" in only:
            print("thinking pauses ...", flush=True)
            test_pauses(eng, results)
        if "continue" in only:
            print("speaking on ...", flush=True)
            test_continue(eng, results)
        if "decision" in only:
            print("end-of-turn latency ...", flush=True)
            test_decision(eng, results, stats)
        if "barge" in only:
            print("interrupting (headphones) ...", flush=True)
            t = test_barge(eng, results, "headphones, no echo")
            stats["barge_headphones"] = [x[0] for x in t if x[0] is not None]
        if "speaking" in only:
            print("noise while the voice speaks ...", flush=True)
            test_noise_while_speaking(eng, results)
    finally:
        eng.close()
    if "echo" in only:
        print("echo ...", flush=True)
        test_echo(results, stats)
    report(results, stats, Path(args.out) if args.out else None, voice)


if __name__ == "__main__":
    main()
