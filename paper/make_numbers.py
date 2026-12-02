#!/usr/bin/env python3
"""Write numbers.tex from the result files under bench/results/.

Every number in the report comes from a measurement that is stored in the repository. A number whose result file is
missing is printed as "??", so the report never shows a value that was not measured.

    ~/.claude/argus-voice/venv/bin/python make_numbers.py && tectonic argus-voice.tex

Runs with the plugin's Python environment (the word error rate uses the same normalization as the voice bench).
Names of the macros: ``Self...`` the latest self test, ``HSelf...`` the self test of 2026-11-17, ``EDe...``/``EEn...``
the latest end-to-end run per language, ``HDe...``/``HEn...`` the runs of 2026-11-17, ``V<Lang><Voice>...`` the voice
bench, ``Res...`` resources.
"""
from __future__ import annotations

import json
import re
import statistics
import subprocess
import sys
from datetime import date
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
RESULTS = REPO / "bench" / "results"
sys.path.insert(0, str(REPO / "bench"))
MISSING = "??"
MONTHS = "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split()

# voice bench systems shown in the report: (macro name, folder under bench/results/voices)
VOICES = {
    "de": [("Butler", "qwen3tts-de-butler"), ("Liesel", "zsweep-de-liesel-never-t0.75"), ("Alba", "pocket-de-alba"),
           ("Voxtral", "voxtral-de-de_female"), ("Anna", "macos-de-anna")],
    "en": [("Butler", "qwen3tts-en-butler"), ("Hadley", "phonon31-en-hadley"), ("Alba", "pocket-en-alba"),
           ("Voxtral", "voxtral-en-casual_female"), ("Samantha", "macos-en-samantha")],
}
ACCENT = {"Butler": "qwen3tts-de-butler", "Liesel": "zonos3-de-liesel", "Alba": "pocket-de-alba",
          "Voxtral": "voxtral-de-de_female", "Anna": "macos-de-anna"}

out: dict[str, str] = {}


def de_num(x: float | int | None, digits: int = 0) -> str:
    """German number format for LaTeX: decimal comma, thin space between thousands."""
    if x is None:
        return MISSING
    s = f"{x:,.{digits}f}"
    return s.replace(",", "\\,").replace(".", "{,}")


def put(name: str, value) -> None:
    out[name] = MISSING if value is None else str(value)


def median(xs) -> float | None:
    """Median of a list of values, or the stored median of a summary ({"median": ...})."""
    if isinstance(xs, dict):
        return xs.get("median")
    return statistics.median(xs) if xs else None


def read_json(path: Path) -> dict | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def read_rows(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


# ------------------------------------------------------------------------------------------ general
def general() -> None:
    plugin = read_json(REPO / ".claude-plugin" / "plugin.json") or {}
    put("Version", plugin.get("version"))
    today = date.today()
    put("Stand", f"{today.day}.~{MONTHS[today.month - 1]} {today.year}")
    try:
        res = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
                             cwd=REPO / "engine", capture_output=True, text=True, timeout=300)
        m = re.search(r"(\d+) tests? collected", res.stdout)
        put("EngineTests", de_num(int(m.group(1))) if m else None)
    except Exception:
        put("EngineTests", None)
    mod = (REPO / "hooks" / "voice.test.tsx").read_text(encoding="utf-8")
    put("ModTests", len(re.findall(r"^test\(", mod, flags=re.M)))


# ------------------------------------------------------------------------------------------ self test
def self_test() -> None:
    d = read_json(RESULTS / "self_test.json")
    names = ["SelfPassed", "SelfChecks", "SelfDecision", "SelfFirstSound", "SelfBargeEcho", "SelfBargeHeadRange",
             "SelfNoise", "SelfPauses", "SelfContinue", "SelfEcho"]
    if not d:
        for n in names:
            put(n, None)
        return
    put("SelfPassed", d["passed"])
    put("SelfChecks", d["checks"])
    stats = d.get("stats", {})
    put("SelfDecision", de_num(median(stats.get("decision", []))))
    put("SelfFirstSound", de_num(median(stats.get("first_sound", []))))
    put("SelfBargeEcho", de_num(median(stats.get("barge_echo", []))))
    head = stats.get("barge_headphones", [])
    put("SelfBargeHeadRange", f"{min(head)}--{max(head)}" if head else None)
    rs = d["results"]

    def checks(prefix: str) -> list[dict]:
        return [r for r in rs if r["check"].startswith(prefix)]

    noise = checks("no text from")
    put("SelfNoise", sum(int(r["result"].split(":")[0]) for r in noise) if noise else None)
    pauses = checks("thinking pauses")
    put("SelfPauses", "je 1 Äußerung" if pauses and all(r["passed"] for r in pauses) else
        f"{sum(r['passed'] for r in pauses)} von {len(pauses)} bestanden")
    cont = checks("speaking on")
    put("SelfContinue", "1 Äußerung" if cont and all(r["passed"] for r in cont) else
        f"{sum(r['passed'] for r in cont)} von {len(cont)} bestanden")
    echo = checks("echo with echo cancellation")
    put("SelfEcho", "0" if echo and echo[0]["passed"] else (echo[0]["result"] if echo else None))

    def barge(result: dict | None) -> tuple[list[int], int, int]:
        """(times in ms, stops recognized, attempts) from the result text of an interruption check."""
        if not result:
            return [], 0, 0
        times = [int(x) for x in re.findall(r"(\d+) ms", result["result"])]
        m = re.search(r"stop recognized (\d+)/(\d+)", result["result"])
        return times, int(m.group(1)) if m else 0, int(m.group(2)) if m else 0

    head_check = next(iter(checks("interrupting (headphones")), None)
    echo_check = next(iter(checks("interrupting (despite")), None)
    _, ok, n = barge(head_check)
    put("SelfStopHead", f"{ok} von {n}" if n else None)
    times, ok, n = barge(echo_check)
    put("SelfStopEcho", f"{ok} von {n}" if n else None)
    put("SelfBargeEchoOver", sum(t > 300 for t in times))
    put("SelfBargeEchoN", len(times))
    # the interruption under echo was repeated twice on its own (bench/results/self_test_echo)
    all_times, all_ok, all_n, runs = list(times), ok, n, 1
    for f in sorted((RESULTS / "self_test_echo").glob("run-*.json")):
        rd = read_json(f) or {}
        t, o, k = barge(next((r for r in rd.get("results", []) if r["check"].startswith("interrupting (despite")), None))
        all_times += t
        all_ok += o
        all_n += k
        runs += 1
    put("SelfEchoRuns", runs)
    put("SelfBargeEchoAllMedian", de_num(median(all_times)))
    put("SelfBargeEchoAllRange", f"{min(all_times)}--{max(all_times)}" if all_times else None)
    put("SelfBargeEchoAllOver", f"{sum(t > 300 for t in all_times)} von {len(all_times)}")
    put("SelfStopEchoAll", f"{all_ok} von {all_n}" if all_n else None)

    h = read_json(RESULTS / "history" / "self_test-2026-11-17.json") or {}
    hs = h.get("stats", {})
    put("HSelfDecision", de_num(median(hs.get("decision", []))))
    put("HSelfFirstSound", de_num(median(hs.get("first_sound", []))))
    hh = hs.get("barge_headphones", [])
    put("HSelfBargeHead", f"{min(hh)}--{max(hh)}" if hh else None)
    put("HSelfBargeEcho", de_num(median(hs.get("barge_echo", []))))


# ------------------------------------------------------------------------------------------ end to end
def requests(lang: str) -> list[str]:
    return [r[lang] for r in json.loads((REPO / "bench" / "corpus" / "requests.json").read_text())["requests"]]


def wer(rows: list[dict], lang: str) -> float | None:
    """Word error rate of the recognized requests against what was said (first utterance of each round)."""
    try:
        import jiwer

        from asr_boost import canon
    except Exception:
        return None
    asked = requests(lang)
    refs, hyps = [], []
    for i, r in enumerate(rows[: len(asked)]):
        refs.append(" ".join(canon(asked[i], lang)))
        hyps.append(" ".join(canon(str(r.get("user", "")), lang)) or "∅")
    return jiwer.wer(refs, hyps) * 100 if refs else None


def announced(r: dict) -> bool:
    """Did the spoken reply start with a tool announcement? (Only the runs of November had them.)"""
    return r.get("announcement_ms") is not None


RAW: dict[str, float | None] = {}  # unformatted medians, for differences between runs


def e2e(prefix: str, rows: list[dict], lang: str) -> None:
    if not rows:
        for n in ("FirstSound", "LatencyDirect", "LatencyTools", "DirectN", "ToolsN", "Decision", "DecisionToTurn",
                  "Think", "TextToSentence", "SentenceToSound", "Words", "Announced", "Wer", "Rounds"):
            put(prefix + n, None)
        return
    direct = [r for r in rows if not r.get("tools")]
    tools = [r for r in rows if r.get("tools")]

    def med(key: str, rs: list[dict], name: str | None = None) -> str:
        value = median([r[key] for r in rs if r.get(key) is not None])
        if name:
            RAW[prefix + name] = value
        return de_num(value)

    put(prefix + "Rounds", len(rows))
    put(prefix + "FirstSound", med("first_sound_ms", rows))
    put(prefix + "LatencyDirect", med("latency_ms", direct, "LatencyDirect"))
    put(prefix + "LatencyTools", med("latency_ms", tools, "LatencyTools"))
    put(prefix + "DirectN", len(direct))
    put(prefix + "ToolsN", len(tools))
    put(prefix + "Decision", med("end_to_decision_ms", rows))
    put(prefix + "DecisionToTurn", med("decision_to_turn_ms", rows))
    put(prefix + "Think", med("turn_to_first_text_ms", direct, "Think"))
    put(prefix + "TextToSentence", med("first_text_to_sentence_ms", direct, "TextToSentence"))
    put(prefix + "SentenceToSound", med("sentence_to_sound_ms", direct, "SentenceToSound"))
    words = [len(str(r.get("reply", "")).split()) for r in rows if r.get("reply")]
    put(prefix + "Words", de_num(median(words)))
    put(prefix + "WordsMax", max(words) if words else None)
    put(prefix + "Announced", f"{sum(announced(r) for r in rows)} von {len(rows)}")
    put(prefix + "Wer", de_num(wer(rows, lang), 1))


def end_to_end() -> None:
    base = RESULTS / "end_to_end"
    for lang, prefix in (("de", "EDe"), ("en", "EEn")):
        runs = sorted(p for p in base.glob(f"{lang}-*") if (p / "rounds.jsonl").is_file())
        rows = read_rows(runs[-1] / "rounds.jsonl") if runs else []
        e2e(prefix, [r for r in rows if r.get("user")], lang)
    runs = sorted(p for p in base.glob("*-*") if (p / "run.json").is_file())
    info = read_json(runs[-1] / "run.json") if runs else {}
    put("EModel", (info or {}).get("model_id"))
    put("EClaudeCode", ((info or {}).get("claude_code") or "").replace(" (Claude Code)", "") or None)
    hist = base / "history"
    e2e("HDe", read_rows(hist / "2026-11-17-zonos3-liesel-de.jsonl"), "de")
    e2e("HEn", read_rows(hist / "2026-11-17-phonon-hadley-en.jsonl"), "en")
    for lang in ("De", "En"):  # how much earlier than in November (positive: earlier now)
        for name in ("LatencyDirect", "LatencyTools", "Think", "TextToSentence"):
            new, old = RAW.get(f"E{lang}{name}"), RAW.get(f"H{lang}{name}")
            put(f"Gain{lang}{name}", de_num(old - new) if new is not None and old is not None else None)


# ------------------------------------------------------------------------------------------ voices
def bootstrap_ci(vals: np.ndarray, n: int = 2000, seed: int = 0) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(vals), size=(n, len(vals)))
    means = vals[idx].mean(axis=1)
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def column(m: dict | None, key: str) -> np.ndarray:
    if not m:
        return np.array([])
    return np.array([v[key] for v in m["sentences"].values() if isinstance(v.get(key), (int, float))], dtype=float)


def mean_ci(m: dict | None, key: str, digits: int, scale: float = 1.0, ci: bool = True) -> str:
    vals = column(m, key)
    if not len(vals):
        return MISSING
    if not ci:
        return de_num(vals.mean() * scale, digits)
    lo, hi = bootstrap_ci(vals)
    return (f"{de_num(vals.mean() * scale, digits)} {{\\scriptsize[{de_num(lo * scale, digits)}--"
            f"{de_num(hi * scale, digits)}]}}")


def timing(system: str) -> tuple[float | None, float | None]:
    t = read_json(RESULTS / "voices" / system / "timing.json") or {}
    rows = [v for k, v in t.items() if not k.startswith("_")]
    fc = [r["first_chunk_ms"] for r in rows if r.get("first_chunk_ms") is not None]
    rtf = [r["rtf"] for r in rows if r.get("rtf") is not None]
    return median(fc), median(rtf)


def voices() -> None:
    for lang, systems in VOICES.items():
        lp = "VDe" if lang == "de" else "VEn"
        for name, folder in systems:
            m = read_json(RESULTS / "voices" / folder / "measurement.json")
            p = lp + name
            put(p + "Utmos", mean_ci(m, "utmos", 2))
            put(p + "Dnsmos", mean_ci(m, "dnsmos_ovr", 2, ci=False))
            put(p + "Lid", mean_ci(m, "lid_logodds", 1, ci=False))
            put(p + "Cer", mean_ci(m, "cer", 1, scale=100.0, ci=False))
            fc, rtf = timing(folder)
            put(p + "Chunk", de_num(fc) if fc is not None else "--")  # the macOS anchors have no timing
            put(p + "Rtf", de_num(rtf, 2) if rtf is not None else "--")
            if lang == "de":
                a = read_json(RESULTS / "voices" / ACCENT.get(name, folder) / "accent.json")
                mean = (a or {}).get("summary", {}).get("mean")
                put(p + "Accent", de_num(mean, 3) if mean is not None else None)
    put("VDeLieselMarkerChunk", de_num(timing("zonos3s-de-liesel")[0]))
    fc, rtf = timing("qwen3tts-de-butler")
    put("ButlerDeFirstChunk", de_num(fc))
    put("ButlerDeRtf", de_num(rtf, 2))
    ref = read_json(RESULTS / "voices" / "human-de-thorsten" / "measurement.json")
    put("VRefUtmos", mean_ci(ref, "utmos", 2, ci=False))
    put("VRefLid", mean_ci(ref, "lid_logodds", 1, ci=False))


# ------------------------------------------------------------------------------------------ resources
def resources() -> None:
    r = read_json(RESULTS / "resources.json") or {}
    put("ResEngineGb", de_num(r.get("engine_footprint_gb"), 1))
    put("ResEnginePeakGb", de_num(r.get("engine_footprint_peak_gb"), 1))
    put("ResStartS", de_num(r.get("start_s"), 1))
    put("ResVenvGb", de_num(r.get("venv_gb"), 1))
    models = r.get("models_gb") or {}
    parakeet = models.get("mlx-community/parakeet-tdt-0.6b-v3")
    qwen = models.get("mlx-community/Qwen3-TTS-12Hz-0.6B-Base-4bit")
    put("ResParakeetGb", de_num(parakeet, 1))
    put("ResQwenGb", de_num(qwen, 1))
    put("ResModelsGb", de_num(parakeet + qwen, 1) if parakeet and qwen else None)


def main() -> None:
    general()
    self_test()
    end_to_end()
    voices()
    resources()
    lines = ["% Generated by make_numbers.py from bench/results/ - do not edit."]
    lines += [f"\\newcommand{{\\{k}}}{{{v}}}" for k, v in sorted(out.items())]
    (HERE / "numbers.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")
    missing = sorted(k for k, v in out.items() if v == MISSING)
    print(f"{len(out)} numbers written, {len(missing)} missing" + (f": {', '.join(missing[:20])}" if missing else ""))


if __name__ == "__main__":
    main()
