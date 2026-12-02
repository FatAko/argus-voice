"""Command line of the speech engine.

    python -m argus_voice serve --socket PATH [--lang de|en] [--inject] ...
    python -m argus_voice say "Text" [--lang de|en] [--out file.wav]
    python -m argus_voice devices
    python -m argus_voice setup          downloads the models (progress as JSON lines on stdout)

There is one voice, the butler (Qwen3-TTS), and nothing to choose: the flags below exist for the measurement tools
under ``bench/``.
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

ASR_MODEL = "mlx-community/parakeet-tdt-0.6b-v3"


def home_dir() -> Path:
    """Where the Python environment and the state live: outside the plugin, which Claude Code copies into its cache."""
    return Path(os.environ.get("ARGUS_VOICE_HOME") or Path.home() / ".claude" / "argus-voice").expanduser()


def state_dir() -> Path:
    d = home_dir() / "state"
    d.mkdir(parents=True, exist_ok=True)
    return d


def build_voice():
    from .voice import Voice

    return Voice(state_dir=state_dir())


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
    in_dev, out_dev, notes = (None, None, []) if args.inject else pick_devices(None, None)
    import sounddevice as sd

    out_name = sd.query_devices(out_dev)["name"] if out_dev is not None and out_dev >= 0 else ""
    in_name = sd.query_devices(in_dev)["name"] if in_dev is not None and in_dev >= 0 else ""
    headphones = looks_like_headphones(out_name)
    aec = {"on": True, "off": False}.get(args.aec, not headphones)
    # load recognition and voice in parallel (each takes seconds, independently of the other)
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
    voice = build_voice()
    phases["voice_s"] = round(time.monotonic() - t_voice, 1)
    th.join()
    asr = loaded["asr"]
    ack = Acknowledger(voice, asr=asr, state_dir=state_dir(), enabled=not args.no_ack)
    audio = AudioIO(lambda *_: None, input_device=in_dev, output_device=out_dev, aec=aec, inject=args.inject,
                    echo_sim=tuple(args.echo_sim) if args.echo_sim else None, mute_output=args.mute_output)
    audio.follow_default_output = True  # follow the macOS default output, also when it changes while running
    audio.aec_auto = args.aec == "auto"

    def device_changed(name: str, phones: bool) -> None:
        # loudspeakers: tell the own echo from an interruption; headphones: not needed
        engine.listener.cfg.echo_check = not phones
        aec_state = "off" if phones and audio.aec_auto else "on" if audio.apm is not None else "off"
        events.emit("log", text=f"Output changed to \"{name}\" (echo cancellation {aec_state}).")

    audio.on_device_change = device_changed
    cfg = ListenConfig(echo_check=not headphones)
    engine = Engine(SileroVAD(), SmartTurn(), asr, voice, audio, events, ack=ack, listen_cfg=cfg,
                    state_dir=state_dir(), lang=args.lang, greeting=not args.no_greeting, project=args.project)
    server = serve_socket(engine, args.socket)
    engine.start()
    try:  # for measurement runs: where the socket is
        (state_dir() / "engine.json").write_text(json.dumps({"socket": args.socket, "pid": os.getpid()}), encoding="utf-8")
    except OSError:
        pass
    for n in notes:
        events.emit("log", text=n)
    t_ack = time.monotonic()
    # Do not wait for the phrase cache: inside the running engine, loading it from disk once took 120 s (0.05 s on
    # its own). Until it is there, missing clips are spoken live or skipped (every access goes through dict.get).
    ack.ready.wait(2.0)
    phases["ack_s"] = round(time.monotonic() - t_ack, 1)
    if not ack.ready.is_set():
        phases["ack_pending"] = True
    events.emit("ready", protocol=PROTOCOL, asr="parakeet-tdt-0.6b-v3", voice=voice.name, languages=voice.languages(),
                input=in_name, output=out_name, aec=aec, headphones=headphones, load_s=round(time.monotonic() - t0, 1),
                phases=phases)
    log(f"ready after {time.monotonic() - t0:.1f} s: {voice.name}; in: {in_name or '-'}, out: {out_name or '-'}, AEC {aec}")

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
    """Removes the socket and its own folder (the mod creates one per start); other folders stay."""
    p = Path(path)
    try:
        p.unlink(missing_ok=True)
        if p.parent.name.startswith("argus-voice-") and not any(p.parent.iterdir()):
            p.parent.rmdir()
    except OSError:
        pass


def cmd_say(args) -> int:
    import numpy as np
    import sounddevice as sd

    from .speech import normalize

    voice = build_voice()
    audio = voice.synthesize(normalize(args.text, args.lang), args.lang)
    if args.out:
        import soundfile as sf

        sf.write(args.out, audio, voice.sample_rate)
    else:
        sd.play(np.asarray(audio), voice.sample_rate)
        sd.wait()
    return 0


def cmd_setup(args) -> int:
    """Downloads every model once (after that, nothing needs the network). Progress as JSON lines on stdout."""
    from huggingface_hub import snapshot_download

    from .voice import MODEL_ID

    def say(text: str) -> None:
        print(json.dumps({"type": "setup", "text": text}, ensure_ascii=False), flush=True)

    say("Downloading Parakeet TDT 0.6B v3 (speech recognition, 2.5 GB) ...")
    snapshot_download(ASR_MODEL)
    say("Downloading Qwen3-TTS 0.6B (the voice, 1.7 GB) ...")
    snapshot_download(MODEL_ID)
    # the cache of checked phrases (acknowledgements, frequent short sentences): now, not at the first start
    say("Preparing the acknowledgements and short phrases (once, a few minutes) ...")
    from .ack import Acknowledger
    from .asr import ParakeetASR

    voice = build_voice()
    asr = ParakeetASR()
    done = {"n": 0}

    def progress(lang: str, phrase: str) -> None:
        done["n"] += 1
        if done["n"] % 10 == 0:
            say(f"Phrases: {done['n']} generated and checked ...")

    ack = Acknowledger(voice, asr=asr, state_dir=state_dir(), enabled=True, progress=progress)
    ack.ready.wait()
    say(f"Phrases ready ({len(ack.clips)}, {ack.made} new).")
    say("Done.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="argus_voice")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve")
    s.add_argument("--socket", required=True)
    s.add_argument("--lang", choices=["de", "en"], default="de", help="language until the user says something")
    s.add_argument("--project", default=None, help="project folder (its file names are recognized preferentially)")
    s.add_argument("--asr-beam", type=int, default=0, help="beam width of the recognition at the end (0: greedy)")
    s.add_argument("--asr-boost", type=float, default=0.0, help="weight of the word boosting (0: off)")
    s.add_argument("--aec", choices=["auto", "on", "off"], default="auto")
    s.add_argument("--inject", action="store_true", help="measurement runs: injected audio instead of the microphone")
    s.add_argument("--echo-sim", nargs=2, type=float, default=None, metavar=("GAIN", "DELAY"))
    s.add_argument("--no-ack", action="store_true")
    s.add_argument("--mute-output", action="store_true", help="measurement runs: silent output (timing goes on)")
    s.add_argument("--no-greeting", action="store_true")
    s.set_defaults(func=cmd_serve)

    y = sub.add_parser("say")
    y.add_argument("text")
    y.add_argument("--lang", choices=["de", "en"], default="de")
    y.add_argument("--out", default=None)
    y.set_defaults(func=cmd_say)

    d = sub.add_parser("devices")
    d.set_defaults(func=lambda a: print(__import__("argus_voice.audio_io", fromlist=["x"]).list_devices()) or 0)

    u = sub.add_parser("setup")
    u.set_defaults(func=cmd_setup)

    args = ap.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
