"""End-to-end measurement with Claude Code: spoken requests to a real agent, without a microphone.

    python bench/end_to_end.py [--model opus] [--language de|en] [--rounds 24] [--only 3,5]

The same 24 requests as in the predecessor's measurement (``corpus/requests.json``, spoken by the macOS voice Anna or
Samantha) and the same small test project (``corpus/test_project``), so the numbers stay comparable: ``claude -p``
(stream-json) with this plugin, voice mode switched on, one request injected per round. The engine measures itself
(``rounds.jsonl``); this script waits for each round to finish and writes a report.

Each run gets its own data folder (``runs/e2e-<lang>-<time>``, see ``paths.py``) with a copy of the state (levels and
checked phrases, as in daily use) and a link to the Python environment. The round log and the report are copied to
``bench/results/end_to_end/``; Claude's own log (``claude.jsonl``) stays in the run folder.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from engine_driver import call
from paths import CORPUS, DATA, RESULTS, ROOT, RUNS, TEST_CLIPS

VOICES = {"de": "Anna", "en": "Samantha"}
LOCALES = {"de": "de_DE.UTF-8", "en": "en_US.UTF-8"}  # the start language follows the system language


def requests(lang: str) -> list[str]:
    return [r[lang] for r in json.loads((CORPUS / "requests.json").read_text(encoding="utf-8"))["requests"]]


def synth(voice: str, texts: list[str]) -> list[Path]:
    """Speaks the requests with a macOS voice (16 kHz WAV); existing files are kept."""
    import soundfile as sf
    import soxr

    out = TEST_CLIPS / f"requests-{voice}"
    out.mkdir(parents=True, exist_ok=True)
    paths = [out / f"{i:02d}.wav" for i in range(len(texts))]
    for text, p in zip(texts, paths):
        if p.exists():
            continue
        aiff = p.with_suffix(".aiff")
        subprocess.run(["say", "-v", voice, "-o", str(aiff), text], check=True)
        a, sr = sf.read(str(aiff), dtype="float32")
        sf.write(p, soxr.resample(a, sr, 16000), 16000)
        aiff.unlink()
    return paths


def installed() -> bool:
    """Is argus-voice installed in Claude Code (``claude plugin install``)?"""
    try:
        data = json.loads((Path.home() / ".claude" / "plugins" / "installed_plugins.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return any(key.split("@")[0] == "argus-voice" for key in (data.get("plugins") or {}))


def model_id(run: Path) -> str | None:
    """The model Claude Code actually used, from the init event of its log."""
    try:
        for line in (run / "claude.jsonl").read_text(encoding="utf-8").splitlines():
            ev = json.loads(line) if line.startswith("{") else {}
            if ev.get("type") == "system" and ev.get("subtype") == "init":
                return ev.get("model")
    except OSError:
        pass
    return None


def claude_version() -> str | None:
    try:
        return subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.strip() or None
    except OSError:
        return None


def pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="opus")
    ap.add_argument("--language", choices=["de", "en"], default="de")
    ap.add_argument("--rounds", type=int, default=24)
    ap.add_argument("--only", default=None, help="comma-separated round numbers (1-based)")
    args = ap.parse_args()

    lang = args.language
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = RUNS / f"e2e-{lang}-{stamp}"
    home = out / "home"
    home.mkdir(parents=True, exist_ok=True)
    (home / "venv").symlink_to(DATA / "venv")
    if (DATA / "state").is_dir():  # levels and checked phrases, as in daily use
        shutil.copytree(DATA / "state", home / "state", ignore=shutil.ignore_patterns("rounds.jsonl", "engine.json"))
    work = Path(tempfile.mkdtemp(prefix="argus-voice-project-"))
    for f in (CORPUS / "test_project").iterdir():
        shutil.copy(f, work / f.name)
    texts = requests(lang)
    wavs = synth(VOICES[lang], texts)[: args.rounds]
    picked = list(range(len(wavs)))
    if args.only:
        picked = [int(x) - 1 for x in args.only.split(",")]
        wavs = [wavs[i] for i in picked]
    env = {**os.environ, "ARGUS_VOICE_INJECT": "1", "ARGUS_VOICE_HOME": str(home), "LANG": LOCALES[lang]}
    env.pop("LC_ALL", None)
    env.pop("LC_MESSAGES", None)
    # if the plugin is installed, every session loads it anyway; --plugin-dir on top would load it twice
    plugin_dir = [] if installed() else ["--plugin-dir", str(ROOT)]
    cmd = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
           *plugin_dir, "--model", args.model, "--permission-mode", "bypassPermissions"]
    print(f"project {work}\noutput {out}", flush=True)
    log = open(out / "claude.jsonl", "w")
    proc = subprocess.Popen(cmd, cwd=work, env=env, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT, text=True)
    proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": "/argus-voice"}}) + "\n")
    proc.stdin.flush()

    info = home / "state" / "engine.json"
    deadline = time.time() + 300
    sock = None
    while time.time() < deadline:
        if info.exists():
            sock = json.loads(info.read_text())["socket"]
            try:
                if call(sock, "/status").get("state"):
                    break
            except OSError:
                pass
        time.sleep(0.25)
    else:
        proc.kill()
        raise SystemExit("The engine did not start (see claude.jsonl).")
    print("engine ready, measuring.", flush=True)
    rows_file = home / "state" / "rounds.jsonl"
    time.sleep(2.0)

    def rows() -> list[dict]:
        if not rows_file.exists():
            return []
        return [json.loads(x) for x in rows_file.read_text().splitlines() if x.strip()]

    for i, wav in enumerate(wavs):
        before = len(rows())
        call(sock, "/inject", {"path": str(wav)})
        t0 = time.time()
        quiet = None
        while time.time() - t0 < 180:
            time.sleep(0.2)
            idle = call(sock, "/idle").get("idle")
            if idle and len(rows()) > before:
                quiet = quiet or time.time()
                if time.time() - quiet > 1.5:
                    break
            else:
                quiet = None
        r = rows()[before:]
        last = r[-1] if r else {}
        print(f"[{picked[i] + 1:2d}] {texts[picked[i]][:46]:46s} | Claude {last.get('latency_ms')} ms, first sound "
              f"{last.get('first_sound_ms')} ms, decision {last.get('end_to_decision_ms')} ms, tools "
              f"{last.get('tools')} | {str(last.get('reply', ''))[:60]}", flush=True)
    proc.stdin.close()
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()

    data = [r for r in rows() if r.get("user")]
    shutil.copy(rows_file, out / "rounds.jsonl")

    def col(k, rows_=None):
        return [r[k] for r in (data if rows_ is None else rows_) if r.get(k) is not None]

    direct = [r for r in data if not r.get("tools")]
    tools = [r for r in data if r.get("tools")]

    def line(name, xs):
        if not xs:
            return f"| {name} | – | – | – |"
        return f"| {name} | {statistics.median(xs):.0f} ms | {pct(xs, 0.95):.0f} ms | {min(xs):.0f} / {max(xs):.0f} ms |"

    words = [len(str(r.get("reply", "")).split()) for r in data]
    report = [f"# End-to-end run {stamp}", "",
              f"- language `{lang}`, requests spoken by the macOS voice {VOICES[lang]}",
              f"- model `{args.model}`; the first step of a spoken request thinks briefly (effort low), later steps "
              "with the session's effort",
              f"- rounds with a reply: {len(col('latency_ms'))} of {len(wavs)}; spoken words per reply: median "
              f"{statistics.median(words) if words else 0:.0f}", "",
              "| Measure | Median | 95th percentile | Min / max |", "|---|---|---|---|",
              line("end of speech to Claude's first sound", col("latency_ms")),
              line(f"of which direct answers ({len(direct)} rounds)", col("latency_ms", direct)),
              line(f"of which rounds with tools ({len(tools)} rounds)", col("latency_ms", tools)),
              line("end of speech to the first sound of any kind (acknowledgement or Claude)", col("first_sound_ms")),
              line("end of speech to acknowledgement (where played)", col("ack_ms")),
              line("end of speech to decision (recognition included)", col("end_to_decision_ms")),
              line("decision to turn start", col("decision_to_turn_ms")),
              line("turn start to Claude's first text", col("turn_to_first_text_ms")),
              line("first text to first sentence", col("first_text_to_sentence_ms")),
              line("first sentence to sound (voice)", col("sentence_to_sound_ms")), "",
              "| Round | recognized | status | tools | Claude ms | first sound ms | reply (beginning) |",
              "|---|---|---|---|---|---|---|"]
    for k, r in enumerate(data, 1):
        report.append(f"| {k} | {r.get('user', '')} | {r.get('status')} | {r.get('tools', 0)} | {r.get('latency_ms')} | "
                      f"{r.get('first_sound_ms')} | {str(r.get('reply', ''))[:90]} |")
    (out / "report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    keep = RESULTS / "end_to_end" / f"{lang}-{stamp}"
    keep.mkdir(parents=True, exist_ok=True)
    shutil.copy(out / "rounds.jsonl", keep / "rounds.jsonl")
    shutil.copy(out / "report.md", keep / "report.md")
    (keep / "run.json").write_text(json.dumps({"language": lang, "model": args.model, "model_id": model_id(out),
                                               "claude_code": claude_version(), "voice": VOICES[lang],
                                               "rounds": len(wavs), "started": stamp}, indent=1) + "\n", encoding="utf-8")
    print("\n".join(report[:20]))
    print(f"\nreport: {keep / 'report.md'}")


if __name__ == "__main__":
    main()
