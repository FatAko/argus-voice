"""Nachstellen einer Werkzeugrunde mit der echten Stimme: Quittung, Ansage, Pause (Werkzeug läuft), dann Claudes
eigener Text. Misst je Satz: Einreihen in die Sprachausgabe, erstes Audiostück der Stimme, hörbar ab.

    python bench/nachstellen_werkzeug.py [--backend mixed] [--pause 1.5]
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))

RATE_OUT = 48000


class RealtimeSink:
    """Wie AudioIO ohne Gerät: ein Takt zieht den Puffer in Echtzeit leer (10-ms-Schritte)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.buf = 0.0  # Sekunden im Puffer
        self.out_latency = 0.0
        self.first_out_time = None
        self.response_played_seconds = 0.0
        self._token = 0
        self._stop = False
        threading.Thread(target=self._clock, daemon=True).start()

    def _clock(self):
        last = time.monotonic()
        while not self._stop:
            time.sleep(0.01)
            now = time.monotonic()
            with self.lock:
                self.buf = max(0.0, self.buf - (now - last))
            last = now

    @property
    def buffered_seconds(self):
        with self.lock:
            return self.buf

    @property
    def audible(self):
        return self.buffered_seconds > 0

    def begin_response(self):
        self._token += 1
        return self._token

    def play(self, chunk, rate, token=None):
        with self.lock:
            self.buf += len(chunk) / rate

    def flush(self):
        with self.lock:
            self.buf = 0.0
        self._token += 1

    def pause(self):
        pass

    def resume(self):
        pass


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", default="mixed")
    ap.add_argument("--pause", type=float, default=1.5)
    ap.add_argument("--rounds", type=int, default=3)
    args = ap.parse_args()
    from agent_voice2.__main__ import build_voice, state_dir
    from agent_voice2.ack import Acknowledger
    from agent_voice2.speech import Speaker

    ns = argparse.Namespace(backend=args.backend, voice_de=None, voice_en=None, model_de=None, model_en=None,
                            tts_device="metal")
    voice = build_voice(ns)
    ack = Acknowledger(voice, asr=None, state_dir=state_dir(), enabled=True)
    ack.ready.wait(600)

    # Zeitstempel je Aufruf der Stimme mitschreiben
    log: list = []
    orig = voice.stream

    def traced(text, lang, stop=None, first=True):
        t0 = time.monotonic()
        n = 0
        for chunk in orig(text, lang, stop, first=first):
            if n == 0:
                log.append((text[:40], first, round((time.monotonic() - t0) * 1000)))
            n += 1
            yield chunk

    voice.stream = traced
    sink = RealtimeSink()
    texts = [
        ("Ich schaue in den Ordner.", "Hier liegen zwei Dateien: eine Python-Datei namens app Punkt py und eine README."),
        ("Ich lese nach.", "In der Datei steht nur ein Satz, nämlich Milch und Brot kaufen."),
        ("Ich führe einen Befehl aus.", "Installiert ist Python 3.15.2, aufrufbar mit python3."),
    ]
    for k in range(args.rounds):
        narr, own = texts[k % len(texts)]
        done = threading.Event()
        sp = Speaker(sink, voice, on_event=lambda kind, reply=None, **kw: done.set() if kind == "reply_text_done" else None,
                     lang="de", phrases=ack)
        r = sp.begin(f"t{k}", kind="turn", lang="de")
        t0 = time.monotonic()
        sp.narrate(r.rid, narr)
        time.sleep(args.pause)
        t_own = time.monotonic()
        for i in range(0, len(own), 6):
            sp.feed(r.rid, own[i:i + 6])
        sp.end(r.rid)
        done.wait(60)
        print(f"Runde {k + 1}: Ansage hörbar {1000 * (r.t_narr_audible - t0):.0f} ms nach Start, eigener Text bei "
              f"{1000 * (t_own - t0):.0f} ms, erster eigener Satz bei {1000 * (r.t_first_own_sentence - t0):.0f} ms, "
              f"hörbar bei {1000 * (r.t_own_audible - t0):.0f} ms (Satz bis Ton "
              f"{1000 * (r.t_own_audible - r.t_first_own_sentence):.0f} ms)", flush=True)
        sp.close()
        time.sleep(1.0)
    print("Stimme, erstes Stück je Aufruf (Text, mit Startmarke, ms):")
    for row in log:
        print("  ", row)


if __name__ == "__main__":
    main()
