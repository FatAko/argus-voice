"""Kommandozeile der Sprach-Engine.

    python -m agent_voice2 serve --socket PATH [--voice-de NAME] [--voice-en NAME] [--input X] [--output Y] [--inject]
    python -m agent_voice2 say "Text" [--lang de|en]
    python -m agent_voice2 devices
    python -m agent_voice2 setup          lädt die Modelle (JSON-Zeilen mit Fortschritt auf stdout)
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path

DEFAULTS = {
    # Sprache: (Modell, Stimme). Siehe docs/STIMME.md für die Auswahl.
    "de": ("hf://gradium/phonon-40m-de", "Annika"),
    "en": ("hf://gradium/phonon-31m-en", "Spencer"),
}


def state_dir() -> Path:
    base = os.environ.get("AGENT_VOICE2_HOME") or str(Path.home() / ".claude" / "agent-voice-v2")
    d = Path(base).expanduser() / "zustand"
    d.mkdir(parents=True, exist_ok=True)
    return d


def build_voice(args, events=None):
    backend = getattr(args, "backend", "phonon")
    from .qwen_voice import QwenVoice, qwen_ref

    # Standard (Backend mixed): der Butler (Qwen3-TTS) für beide Sprachen, eine Stimme, ein Modell; fehlt seine
    # Aufnahme, wie bisher ZONOS3/Phonon
    vde = getattr(args, "voice_de", None) or ("butler" if backend == "mixed" else None)
    ven = getattr(args, "voice_en", None) or ("butler" if backend == "mixed" else None)
    qref = qwen_ref(vde, state_dir())
    qref_en = qwen_ref(ven, state_dir())
    if qref is not None and qref.exists() and qref_en is not None and qref_en.exists():
        return QwenVoice({"de": qref, "en": qref_en}, state_dir=state_dir())
    if qref is not None and qref.exists():  # Deutsch: Qwen3-TTS (Butler), Englisch wie im gewählten Backend
        de = QwenVoice({"de": qref}, state_dir=state_dir())
        if backend == "zonos":
            from .zonos_voice import ZonosVoice

            en = ZonosVoice({"en": args.voice_en or "savannah"}, state_dir=state_dir())
        else:
            from .voice import PhononVoice, VoiceRouter, VoiceSpec

            en = PhononVoice([VoiceSpec("en", args.model_en or DEFAULTS["en"][0], args.voice_en or DEFAULTS["en"][1])],
                             device=args.tts_device, state_dir=state_dir())
        from .voice import VoiceRouter

        return VoiceRouter({"de": de, "en": en})
    if backend == "zonos":
        from .zonos_voice import ZonosVoice

        return ZonosVoice({"de": args.voice_de or "liesel", "en": args.voice_en or "savannah"}, state_dir=state_dir())
    if backend == "mixed":  # Deutsch: ZONOS3, Englisch: Phonon
        from .voice import PhononVoice, VoiceRouter, VoiceSpec
        from .zonos_voice import ZonosVoice

        de = ZonosVoice({"de": args.voice_de or "liesel"}, state_dir=state_dir())
        en = PhononVoice([VoiceSpec("en", args.model_en or DEFAULTS["en"][0], args.voice_en or DEFAULTS["en"][1])],
                         device=args.tts_device, state_dir=state_dir())
        return VoiceRouter({"de": de, "en": en})
    from .voice import PhononVoice, VoiceRouter, VoiceSpec

    specs = []
    for lang in ("de", "en"):
        model = getattr(args, f"model_{lang}") or DEFAULTS[lang][0]
        voice = getattr(args, f"voice_{lang}") or DEFAULTS[lang][1]
        specs.append(VoiceSpec(lang, model, voice))
    usable, missing = [], []
    for s in specs:  # nur, was schon auf der Platte liegt: kein Netzzugriff und keine Wartezeit beim Start
        (usable if _model_cached(s.model) else missing).append(s)
    voice = None
    if usable:
        try:
            voice = PhononVoice(usable, device=args.tts_device, state_dir=state_dir())
        except Exception:
            ok = []
            for s in usable:
                try:
                    PhononVoice([s], device=args.tts_device, state_dir=state_dir())
                    ok.append(s)
                except Exception:
                    missing.append(s)
            voice = PhononVoice(ok, device=args.tts_device, state_dir=state_dir()) if ok else None
    if not any(s.lang == "de" for s in missing):
        if voice is None:
            raise RuntimeError("Keine Phonon-Stimme verfügbar")
        return voice
    # Phonon Deutsch fehlt (zugangsbeschränkt, Hugging-Face-Anmeldung nötig). Nie das englische Modell Deutsch sprechen
    # lassen (gemessen: starker Akzent, 50 % Wortfehler): Deutsch spricht dann ZONOS3 wie in „mixed“.
    from .zonos_voice import ZonosVoice

    zname = args.voice_de if args.voice_de and _zonos_voice_known(args.voice_de) else "liesel"
    if events:
        events.emit("notice", text=f"Phonon Deutsch ist nicht geladen (zugangsbeschränkt); Deutsch spricht ZONOS3 ({zname}).")
    de = ZonosVoice({"de": zname}, state_dir=state_dir())
    if voice is None:
        return de
    return VoiceRouter({"de": de, "en": voice})


def _zonos_voice_known(name: str) -> bool:
    """Ist ``name`` eine ZONOS3-Stimme (mitgeliefert, z. B. „wolfgang“) oder eine eigene Aufnahme (.wav/.flac/.npy)?"""
    if name.lower().endswith((".wav", ".flac", ".mp3", ".npy")):
        return Path(name).expanduser().exists()
    hub = Path(os.environ.get("HF_HUB_CACHE") or Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub")
    snaps = hub / "models--mlx-community--ZONOS3-Mini" / "snapshots"
    if not snaps.is_dir():
        return False
    return any(f.name.lower().startswith(name.lower() + "_") for f in snaps.glob("*/voices/*.embedding.npz"))


def _model_cached(model: str) -> bool:
    """Liegt ein Hugging-Face-Modell (``hf://org/name``) schon im Cache? Andere Pfade gelten als vorhanden."""
    if not model.startswith("hf://"):
        return True
    repo = model[len("hf://"):].strip("/")
    hub = Path(os.environ.get("HF_HUB_CACHE") or Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub")
    snaps = hub / f"models--{repo.replace('/', '--')}" / "snapshots"
    return snaps.is_dir() and any(snaps.iterdir())


def cmd_serve(args) -> int:
    from .ack import Acknowledger
    from .asr import ParakeetASR
    from .audio_io import AudioIO, looks_like_headphones, pick_devices
    from .engine import PROTOCOL, Engine, Events, log, serve_socket
    from .listen import ListenConfig
    from .vad import SileroVAD, SmartTurn

    stop = threading.Event()
    events = Events(on_broken=stop.set)
    events.emit("state", state="loading")
    t0 = time.monotonic()
    in_dev, out_dev, notes = (None, None, []) if args.inject else pick_devices(args.input, args.output)
    import sounddevice as sd

    out_name = sd.query_devices(out_dev)["name"] if out_dev is not None and out_dev >= 0 else ""
    in_name = sd.query_devices(in_dev)["name"] if in_dev is not None and in_dev >= 0 else ""
    headphones = looks_like_headphones(out_name)
    aec = {"on": True, "off": False}.get(args.aec, not headphones)
    # Erkennung und Stimme parallel laden (beide brauchen Sekunden, unabhängig voneinander)
    phases: dict[str, float] = {}
    loaded: dict[str, object] = {}

    def load_asr():
        t = time.monotonic()
        asr = ParakeetASR(lang_fallback=args.lang, beam=args.asr_beam, boost_weight=args.asr_boost)
        if args.project and args.asr_beam:
            from .vocab import project_terms

            asr.set_terms(project_terms(args.project))
        loaded["asr"] = asr
        phases["asr_s"] = round(time.monotonic() - t, 1)

    th = threading.Thread(target=load_asr, name="load-asr")
    th.start()
    t_voice = time.monotonic()
    voice = build_voice(args, events)
    phases["voice_s"] = round(time.monotonic() - t_voice, 1)
    th.join()
    asr = loaded["asr"]
    ack = Acknowledger(voice, asr=asr, state_dir=state_dir(), enabled=not args.no_ack)
    audio = AudioIO(lambda *_: None, input_device=in_dev, output_device=out_dev, aec=aec, inject=args.inject,
                    echo_sim=tuple(args.echo_sim) if args.echo_sim else None, mute_output=args.mute_output,
                    effect=args.effect)
    audio.follow_default_output = not args.output  # kein Ausgang eingestellt: dem macOS-Standard folgen
    audio.aec_auto = args.aec == "auto"

    def device_changed(name: str, phones: bool) -> None:
        # Lautsprecher: eigenes Echo vom Einwurf unterscheiden; Kopfhörer: nicht nötig
        engine.listener.cfg.echo_check = not phones
        events.emit("log", text=f"Ausgabe gewechselt zu „{name}“ (Echounterdrückung {'aus' if phones and audio.aec_auto else 'an' if audio.apm is not None else 'aus'}).")

    audio.on_device_change = device_changed
    cfg = ListenConfig(echo_check=not headphones)
    engine = Engine(SileroVAD(), SmartTurn(), asr, voice, audio, events, ack=ack, listen_cfg=cfg,
                    state_dir=state_dir(), lang=args.lang, greeting=not args.no_greeting, project=args.project)
    server = serve_socket(engine, args.socket)
    engine.start()
    try:  # für Messläufe: wo der Socket liegt
        (state_dir() / "engine.json").write_text(json.dumps({"socket": args.socket, "pid": os.getpid()}), encoding="utf-8")
    except OSError:
        pass
    for n in notes:
        events.emit("log", text=n)
    t_ack = time.monotonic()
    # Nicht auf den Vorrat warten: im laufenden Engine-Prozess brauchte das Laden aus dem Cache gemessen 120 s
    # (allein 0,05 s). Fehlende Clips werden bis dahin live gesprochen bzw. übersprungen (alle Zugriffe per dict.get).
    ack.ready.wait(2.0)
    phases["ack_s"] = round(time.monotonic() - t_ack, 1)
    if not ack.ready.is_set():
        phases["ack_pending"] = True
    events.emit("ready", protocol=PROTOCOL, asr="parakeet-tdt-0.6b-v3", voice=voice.name, languages=voice.languages(),
                input=in_name, output=out_name, aec=aec, headphones=headphones, load_s=round(time.monotonic() - t0, 1),
                phases=phases)
    log(f"bereit nach {time.monotonic() - t0:.1f} s: {voice.name}; Ein: {in_name or '-'}, Aus: {out_name or '-'}, AEC {aec}")

    def _term(*_):
        stop.set()

    signal.signal(signal.SIGTERM, _term)
    signal.signal(signal.SIGINT, _term)
    while not stop.wait(0.5):
        pass
    events.emit("state", state="stopped")
    engine.stop()
    server.shutdown()
    _remove_socket(args.socket)
    return 0


def _remove_socket(path: str) -> None:
    """Socket und seinen eigenen Ordner wegräumen (der Mod legt je Start einen an); fremde Ordner bleiben."""
    p = Path(path)
    try:
        p.unlink(missing_ok=True)
        if p.parent.name.startswith(("agent-voice-2-", "av2-")) and not any(p.parent.iterdir()):
            p.parent.rmdir()
    except OSError:
        pass


def cmd_say(args) -> int:
    import numpy as np
    import sounddevice as sd

    from .speech import normalize

    voice = build_voice(args)
    audio = voice.synthesize(normalize(args.text, args.lang), args.lang)
    if args.out:
        import soundfile as sf

        sf.write(args.out, audio, voice.sample_rate)
    else:
        sd.play(np.asarray(audio), voice.sample_rate)
        sd.wait()
    return 0


def cmd_setup(args) -> int:
    """Lädt alle Modelle einmalig (danach läuft alles ohne Netz). JSON-Zeilen mit Fortschritt auf stdout."""
    from huggingface_hub import snapshot_download

    def say(text: str) -> None:
        print(json.dumps({"type": "setup", "text": text}, ensure_ascii=False), flush=True)

    say("Lade Parakeet TDT 0.6B v3 (Spracherkennung, 2,3 GB, meist schon vorhanden) …")
    snapshot_download("mlx-community/parakeet-tdt-0.6b-v3")
    say("Lade Qwen3-TTS 0.6B (deutsche Stimme Butler, 1,7 GB) …")
    snapshot_download("mlx-community/Qwen3-TTS-12Hz-0.6B-Base-4bit")
    say("Lade ZONOS3-Mini (weitere deutsche Stimmen, 1,3 GB) …")
    snapshot_download("mlx-community/ZONOS3-Mini")
    say("Lade Phonon 31M (englische Stimme, 0,1 GB) und die Stimmen …")
    snapshot_download("gradium/phonon-31m-en", allow_patterns=["*.json", "*.safetensors", "tokenizer*", "LICENSE"])
    snapshot_download("gradium/phonon-voices", allow_patterns=["voices/*", "README.md", "*.jsonl"])
    try:  # optional, zugangsbeschränkt (Bedingungen auf Hugging Face akzeptieren, `hf auth login`)
        snapshot_download("gradium/phonon-40m-de", allow_patterns=["*.json", "*.safetensors", "tokenizer*"])
        say("Phonon 40M Deutsch geladen (Einstellung backend: phonon nutzt es).")
    except Exception:
        say("Phonon 40M Deutsch nicht geladen (zugangsbeschränkt, optional).")
    # Vorrat an geprüften Sätzen (Quittungen, Kurzsätze, Werkzeug-Ansagen) jetzt rechnen, nicht beim ersten Start
    say("Bereite den Vorrat an Quittungen, Kurzsätzen und Ansagen vor (einmalig, einige Minuten) …")
    from .ack import Acknowledger
    from .asr import ParakeetASR

    voice = build_voice(args)
    asr = ParakeetASR()
    done = {"n": 0}

    def progress(lang: str, phrase: str) -> None:
        done["n"] += 1
        if done["n"] % 10 == 0:
            say(f"Vorrat: {done['n']} Sätze berechnet und geprüft …")

    ack = Acknowledger(voice, asr=asr, state_dir=state_dir(), enabled=True, progress=progress)
    ack.ready.wait()
    say(f"Vorrat bereit ({len(ack.clips)} Sätze, {ack.made} neu berechnet).")
    say("Fertig.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="agent_voice2")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def voice_args(p):
        p.add_argument("--lang", choices=["de", "en"], default="de", help="Sprache, bis der Nutzer etwas sagt")
        for lang in ("de", "en"):
            p.add_argument(f"--model-{lang}", default=None)
            p.add_argument(f"--voice-{lang}", default=None)
        p.add_argument("--tts-device", default="metal", choices=["metal", "cpu"])
        p.add_argument("--effect", type=float, default=0.0)
        p.add_argument("--backend", default="mixed", choices=["phonon", "zonos", "mixed"],
                       help="Stimm-Backend: mixed = Deutsch ZONOS3, Englisch Phonon (Standard)")

    s = sub.add_parser("serve")
    s.add_argument("--socket", required=True)
    s.add_argument("--project", default=None, help="Projektordner (Dateinamen werden bevorzugt erkannt)")
    s.add_argument("--asr-beam", type=int, default=0, help="Beam-Breite der Erkennung am Satzende (0: gierig)")
    s.add_argument("--asr-boost", type=float, default=0.0, help="Gewicht der Wortverstärkung (0: aus)")
    s.add_argument("--input", default=None)
    s.add_argument("--output", default=None)
    s.add_argument("--aec", choices=["auto", "on", "off"], default="auto")
    s.add_argument("--inject", action="store_true", help="Messläufe: Audio einspeisen statt Mikrofon")
    s.add_argument("--echo-sim", nargs=2, type=float, default=None, metavar=("GAIN", "DELAY"))
    s.add_argument("--no-ack", action="store_true")
    s.add_argument("--mute-output", action="store_true", help="Messläufe: Lautsprecher stumm (Zeitmessung läuft weiter)")
    s.add_argument("--no-greeting", action="store_true")
    voice_args(s)
    s.set_defaults(func=cmd_serve)

    y = sub.add_parser("say")
    y.add_argument("text")
    y.add_argument("--out", default=None)
    voice_args(y)
    y.set_defaults(func=cmd_say)

    d = sub.add_parser("devices")
    d.set_defaults(func=lambda a: print(__import__("agent_voice2.audio_io", fromlist=["x"]).list_devices()) or 0)

    u = sub.add_parser("setup")
    voice_args(u)
    u.set_defaults(func=cmd_setup)

    args = ap.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
