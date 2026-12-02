"""Ende-zu-Ende-Messung mit Claude Code: gesprochene Anfragen an einen echten Agenten, ohne Mikrofon.

    python bench/bench_claude.py [--model opus] [--language de|en] [--rounds 24] [--backend zonos|phonon]

Wie die Messung des Vorgängers (dieselben 24 Anfragen, gesprochen von der macOS-Stimme Anna bzw. Samantha, dasselbe
kleine Testprojekt), damit die Zahlen direkt vergleichbar sind: ``claude -p`` (stream-json) mit diesem Plugin,
Sprachmodus einschalten, Runde für Runde eine Anfrage einspeisen. Die Engine misst selbst (``runden.jsonl``).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_driver import call  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OLD = Path.home() / "dev" / "agent-voice" / "engine" / "scripts"
sys.path.insert(0, str(OLD))
from bench_claude import APP, PROMPTS, PROMPTS_EN, README  # noqa: E402  (dieselben Anfragen wie beim Vorgänger)


def synth(voice: str, prompts: list[str]) -> list[Path]:
    import soundfile as sf
    import soxr

    out = Path.home() / ".claude" / "agent-voice-v2" / "testsaetze" / f"claude-{voice}"
    out.mkdir(parents=True, exist_ok=True)
    paths = [out / f"{i:02d}.wav" for i in range(len(prompts))]
    for text, p in zip(prompts, paths):
        if p.exists():
            continue
        aiff = p.with_suffix(".aiff")
        subprocess.run(["say", "-v", voice, "-o", str(aiff), text], check=True)
        a, sr = sf.read(str(aiff), dtype="float32")
        sf.write(p, soxr.resample(a, sr, 16000), 16000)
        aiff.unlink()
    return paths


def installed() -> bool:
    """Ist agent-voice-2 in Claude Code installiert (``claude plugin install``)?"""
    try:
        data = json.loads((Path.home() / ".claude" / "plugins" / "installed_plugins.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return any(key.split("@")[0] == "agent-voice-2" for key in (data.get("plugins") or {}))


def pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="opus")
    ap.add_argument("--language", choices=["de", "en"], default="de")
    ap.add_argument("--rounds", type=int, default=24)
    ap.add_argument("--only", default=None)
    ap.add_argument("--effort", default="fast")
    ap.add_argument("--backend", default="")
    ap.add_argument("--no-ack", action="store_true")
    args = ap.parse_args()

    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = Path.home() / ".claude" / "agent-voice-v2" / f"messung-{stamp}"
    home = out / "home"
    home.mkdir(parents=True, exist_ok=True)
    real = Path.home() / ".claude" / "agent-voice-v2"
    (home / "venv").symlink_to(real / "venv")
    if (real / "zustand").is_dir():  # Pegel und Quittungen wie im Alltag
        shutil.copytree(real / "zustand", home / "zustand", ignore=shutil.ignore_patterns("runden.jsonl", "engine.json"))
    work = Path(tempfile.mkdtemp(prefix="av2-projekt-"))
    (work / "README.md").write_text(README)
    (work / "app.py").write_text(APP)
    prompts = PROMPTS_EN if args.language == "en" else PROMPTS
    wavs = synth("Samantha" if args.language == "en" else "Anna", prompts)[: args.rounds]
    picked = list(range(len(wavs)))
    if args.only:
        picked = [int(x) - 1 for x in args.only.split(",")]
        wavs = [wavs[i] for i in picked]
    options = {"effort": args.effort, "acknowledge": not args.no_ack, "greeting": False, "language": args.language}
    if args.backend:
        options["backend"] = args.backend
    settings = {"pluginConfigs": {"agent-voice-2": {"options": options}}}
    env = {**os.environ, "AGENT_VOICE2_INJECT": "1", "AGENT_VOICE2_HOME": str(home)}
    # Ist das Plugin installiert, lädt es jede Sitzung ohnehin; zusätzlich --plugin-dir hieße doppelt laden
    plugin_dir = [] if installed() else ["--plugin-dir", str(ROOT)]
    cmd = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
           *plugin_dir, "--model", args.model, "--permission-mode", "bypassPermissions",
           "--settings", json.dumps(settings)]
    print(f"Projekt {work}\nAusgabe {out}", flush=True)
    log = open(out / "claude.jsonl", "w")
    proc = subprocess.Popen(cmd, cwd=work, env=env, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT, text=True)
    proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": "/agent-voice-2"}}) + "\n")
    proc.stdin.flush()

    info = home / "zustand" / "engine.json"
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
        raise SystemExit("Die Engine ist nicht gestartet (siehe claude.jsonl).")
    print("Engine bereit, Messung beginnt.", flush=True)
    rows_file = home / "zustand" / "runden.jsonl"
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
        print(f"[{picked[i] + 1:2d}] {prompts[picked[i]][:46]:46s} | Claude {last.get('latenz_ms')} ms, Ansage "
              f"{last.get('ansage_ms')} ms, erster Laut {last.get('erster_laut_ms')} ms, Entscheidung "
              f"{last.get('ende_bis_entscheidung_ms')} ms | {str(last.get('antwort', ''))[:60]}", flush=True)
    proc.stdin.close()
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()

    data = [r for r in rows() if r.get("nutzer")]
    shutil.copy(rows_file, out / "runden.jsonl")

    def col(k, rows_=None):
        return [r[k] for r in (data if rows_ is None else rows_) if r.get(k) is not None]

    # Runden mit Werkzeug-Ansage gelten als Werkzeugrunden; „erster Ton von Claude“ sind immer Claudes eigene Worte
    direct = [r for r in data if r.get("ansage_ms") is None]
    tools = [r for r in data if r.get("ansage_ms") is not None]

    def line(name, xs):
        if not xs:
            return f"| {name} | – | – | – |"
        return f"| {name} | {statistics.median(xs):.0f} ms | {pct(xs, 0.95):.0f} ms | {min(xs):.0f} / {max(xs):.0f} ms |"

    report = [f"# Messung {stamp}", "",
              f"- Sprache `{args.language}`, Anfragen gesprochen von macOS-{'Samantha' if args.language == 'en' else 'Anna'}",
              f"- Modell `{args.model}`, Denkaufwand `{args.effort}`, Quittung {'aus' if args.no_ack else 'an'}, "
              f"Stimme `{args.backend or 'Standard'}`",
              f"- Runden mit Antwort: {len(col('latenz_ms'))} von {len(wavs)}", "",
              "| Kennzahl | Median | 95. Perzentil | Min / Max |", "|---|---|---|---|",
              line("Sprechende bis erster Ton von Claude (eigene Worte)", col("latenz_ms")),
              line(f"davon direkte Antworten ({len(direct)} Runden)", col("latenz_ms", direct)),
              line(f"davon Runden mit Werkzeugen ({len(tools)} Runden)", col("latenz_ms", tools)),
              line("Sprechende bis Werkzeug-Ansage (wo gespielt)", col("ansage_ms")),
              line("Sprechende bis erster Laut (Quittung, Ansage oder Claude)", col("erster_laut_ms")),
              line("Sprechende bis Quittung (wo gespielt)", col("quittung_ms")),
              line("Sprechende bis Entscheidung (inkl. Erkennung)", col("ende_bis_entscheidung_ms")),
              line("Entscheidung bis Turn-Start", col("entscheidung_bis_turn_ms")),
              line("Turn-Start bis erster Text von Claude", col("turn_bis_erster_text_ms")),
              line("erster Text bis erster Satz", col("erster_text_bis_satz_ms")),
              line("erster Satz bis Ton (Stimme)", col("satz_bis_ton_ms")), "",
              "| Runde | erkannt | Status | Claude | Ansage | erster Laut | Antwort (Anfang) |", "|---|---|---|---|---|---|---|"]
    for k, r in enumerate(data, 1):
        report.append(f"| {k} | {r.get('nutzer', '')} | {r.get('status')} | {r.get('latenz_ms')} | {r.get('ansage_ms')} | "
                      f"{r.get('erster_laut_ms')} | {str(r.get('antwort', ''))[:90]} |")
    (out / "bericht.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report[:20]))
    print(f"\nBericht: {out / 'bericht.md'}")


if __name__ == "__main__":
    main()
