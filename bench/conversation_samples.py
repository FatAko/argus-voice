"""Listening samples "as in a conversation": whole replies of Claude through the engine's real speech output
(sentence splitter, normalization, cached short phrases, pauses between sentences), recorded instead of played.

    python bench/conversation_samples.py [--out samples]
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

from paths import ROOT

sys.path.insert(0, str(ROOT / "engine"))

REPLIES = {
    "de": [
        ("01_greeting", "Ich höre. Was kann ich für dich tun?"),
        ("02_tests", "Klar. Ich habe die Tests laufen lassen: 42 bestanden, 2 fehlgeschlagen, beide im Modul für die "
                     "Anmeldung. Soll ich mir das genauer ansehen?"),
        ("03_explanation", "Ein Rebase nimmt die Commits deines Branches und setzt sie nacheinander auf den aktuellen "
                           "Stand von main. Die Historie bleibt dadurch gerade, aber die Commits bekommen neue Kennungen. "
                           "Bei geteilten Branches solltest du deshalb vorsichtig sein."),
        ("04_numbers", "Der Server läuft auf Port 3000, die Antwortzeit liegt bei 1,25 s, und 17 % von 3.000 € sind 510 €."),
        ("05_date", "Das Release ist für den 14.11.2026 um 18:57 Uhr geplant, Version 2.1.4."),
        ("06_question", "Hm, das ist seltsam. Meinst du die Datei `app.py` im Hauptordner oder die im Unterordner für "
                        "die Tests?"),
        ("07_empathy", "Oh, das tut mir leid. Lass uns das in Ruhe zusammen anschauen, das kriegen wir hin."),
        ("08_markdown", "**Fertig.** Ich habe drei Dateien geändert:\n- `package.json`\n- `README.md`\n- `src/index.ts`\n"
                        "```ts\nconsole.log('nicht vorlesen')\n```\nDer Code steht im Terminal."),
    ],
    "en": [
        ("01_greeting", "I'm listening. What can I do for you?"),
        ("02_tests", "Sure. I ran the tests: 42 passed, 2 failed, both in the login module. Should I take a closer look?"),
        ("03_explanation", "A rebase takes the commits of your branch and replays them one by one on top of the current "
                           "state of main. That keeps the history linear, but the commits get new hashes. So be careful "
                           "with shared branches."),
        ("04_numbers", "The server runs on port 3000, the response time is 1.25 s, and 17% of €3,000 is €510."),
        ("05_date", "The release is planned for 2026-11-14 at 6:57 PM, version v2.1.4."),
        ("06_question", "Hmm, that's strange. Do you mean `app.py` in the main folder or the one in the tests folder?"),
        ("07_empathy", "Oh, I'm sorry about that. Let's take a calm look at it together, we'll sort it out."),
        ("08_markdown", "**Done.** I changed three files:\n- `package.json`\n- `README.md`\n- `src/index.ts`\n"
                        "```ts\nconsole.log('do not read')\n```\nThe code is in the terminal."),
    ],
}
FOLDERS = {"de": "german", "en": "english"}


class Sink:
    """Instead of a loudspeaker: a timeline in real time, as a device would play it (48 kHz).

    Audio is queued from the moment it arrives; if the buffer runs empty, silence appears there as in real playback.
    ``buffered_seconds`` is what is still pending, as with the real device.
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.parts: list[np.ndarray] = []
        self.audible = False
        self.out_latency = 0.0
        self.first_out_time = None
        self.response_played_seconds = 0.0
        self.t0: float | None = None
        self.end = 0.0  # seconds on the timeline up to which audio is queued
        self._token = 0
        self._rs: dict[int, soxr.ResampleStream] = {}

    @property
    def buffered_seconds(self) -> float:
        with self.lock:
            if self.t0 is None:
                return 0.0
            return max(0.0, self.end - (time.monotonic() - self.t0))

    def begin_response(self) -> int:
        self._token += 1
        return self._token

    def play(self, chunk, rate, token=None):
        rs = self._rs.get(rate)
        if rs is None:
            rs = self._rs[rate] = soxr.ResampleStream(rate, 48000, 1, dtype="float32", quality="HQ")
        x = rs.resample_chunk(np.asarray(chunk, dtype=np.float32))
        with self.lock:
            now = time.monotonic()
            if self.t0 is None:
                self.t0 = now
            pos = now - self.t0
            if pos > self.end:  # the buffer ran empty: that long, silence would be heard
                self.parts.append(np.zeros(int((pos - self.end) * 48000), dtype=np.float32))
                self.end = pos
            self.parts.append(x)
            self.end += len(x) / 48000

    def flush(self):
        pass

    def pause(self):
        pass

    def resume(self):
        pass


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "samples"))
    args = ap.parse_args()
    from argus_voice.__main__ import build_voice, state_dir
    from argus_voice.ack import Acknowledger
    from argus_voice.speech import Speaker

    voice = build_voice()
    ack = Acknowledger(voice, asr=None, state_dir=state_dir(), enabled=True)
    ack.ready.wait(600)
    out = Path(args.out)
    for lang, items in REPLIES.items():
        (out / FOLDERS[lang]).mkdir(parents=True, exist_ok=True)
        for name, text in items:
            sink = Sink()
            done = threading.Event()
            speaker = Speaker(sink, voice, on_event=lambda kind, reply=None, **k: done.set() if kind == "reply_text_done" else None,
                              lang=lang, phrases=ack)
            reply = speaker.begin(kind="turn", lang=lang)
            for k in range(0, len(text), 7):  # like Claude: in small pieces, about 140 characters per second
                speaker.feed(reply.rid, text[k:k + 7])
                time.sleep(0.05)
            speaker.end(reply.rid)
            done.wait(120)
            time.sleep(0.2)
            while sink.buffered_seconds > 0:  # "play" to the end
                time.sleep(0.05)
            audio = np.concatenate(sink.parts) if sink.parts else np.zeros(1, np.float32)
            audio = soxr.resample(audio, 48000, 24000, quality="VHQ")  # the voice's own rate: nothing is lost
            sf.write(out / FOLDERS[lang] / f"{name}.wav", np.clip(audio, -1.0, 1.0), 24000, subtype="PCM_16")
            print(lang, name, f"{len(audio) / 24000:.1f} s", flush=True)
            speaker.close()


if __name__ == "__main__":
    main()
