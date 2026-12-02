"""Speech output with a stand-in voice: announcements do not count as Claude's words, cancelling goes silent at once,
"speaking" also holds while the first sentence is still being generated."""
import threading
import time

import numpy as np

from argus_voice.speech import Speaker

RATE = 24000


class FakeVoice:
    sample_rate = RATE
    name = "fake"

    def __init__(self, delay: float = 0.0):
        self.delay = delay
        self.texts: list[str] = []

    def stream(self, text, lang, stop=None):
        self.texts.append(text)
        time.sleep(self.delay)
        for _ in range(3):
            yield np.full(2400, 0.1, dtype=np.float32)


class FakeAudio:
    def __init__(self):
        self.parts: list = []
        self.audible = False
        self.out_latency = 0.0
        self.first_out_time = None
        self.response_played_seconds = 0.0
        self.buffered_seconds = 0.0
        self.flushes = 0
        self._token = 0

    def begin_response(self):
        self._token += 1
        return self._token

    def play(self, chunk, rate, token=None):
        if token is not None and token != self._token:
            return
        self.parts.append(np.asarray(chunk))

    def flush(self):
        self.flushes += 1
        self._token += 1

    def pause(self):
        pass

    def resume(self):
        pass


def make(delay=0.0):
    done = threading.Event()
    events = []

    def on_event(kind, reply=None, **k):
        events.append(kind)
        if kind == "reply_text_done":
            done.set()

    audio = FakeAudio()
    voice = FakeVoice(delay)
    return Speaker(audio, voice, on_event=on_event, lang="de"), audio, voice, done


def test_latency_marks_follow_the_first_words():
    sp, audio, voice, done = make()
    r = sp.begin("t2", kind="turn", lang="de")
    sp.feed("t2", " ")  # whitespace alone is not the first text
    sp.feed("t2", "Canberra ist die Hauptstadt.")
    sp.end("t2")
    assert done.wait(5)
    assert r.t_first_text is not None
    assert r.t_first_text <= r.t_first_sentence <= r.t_first_audible
    sp.close()


def test_speaking_covers_synthesis_of_first_sentence():
    sp, audio, voice, done = make(delay=0.3)
    sp.begin("t3", kind="turn", lang="de")
    sp.feed("t3", "Das ist ein Satz.")
    sp.end("t3")
    time.sleep(0.1)  # the voice is still computing, nothing is queued yet
    assert not audio.parts
    assert sp.speaking
    assert done.wait(5)
    sp.close()


def test_cancel_flushes_started_reply():
    sp, audio, voice, done = make()
    r = sp.begin("t4", kind="turn", lang="de")
    sp.feed("t4", "Erster Satz ist da. Zweiter Satz folgt gleich.")
    sp.end("t4")
    assert done.wait(5)
    before = audio.flushes
    sp.cancel("t4")
    assert audio.flushes == before + 1
    assert r.cancel.is_set()
    sp.close()


def test_cancel_of_held_reply_does_not_flush():
    sp, audio, voice, done = make()
    sp.begin("t5", kind="turn", lang="de", held=True)
    sp.feed("t5", "Gehaltener Satz.")
    time.sleep(0.1)
    before = audio.flushes
    sp.cancel("t5")
    assert audio.flushes == before
    sp.close()


def test_clause_piece_gets_short_pause():
    sp, audio, voice, done = make()
    sp.begin("t6", kind="turn", lang="de")
    sp.feed("t6", "Die Hauptstadt von Australien ist Canberra, nicht Sydney, wie viele denken.")
    sp.end("t6")
    assert done.wait(5)
    assert voice.texts[0] == "Die Hauptstadt von Australien ist Canberra"  # sent to the voice without the comma
    silences = [len(p) for p in audio.parts if not np.any(p)]
    assert silences[0] == int(0.08 * RATE)  # after the clause only a breath pause
    assert silences[1] == int(0.22 * RATE)  # after the sentence the normal pause
    sp.close()


def test_drop_clips_flushes_when_only_ack_is_queued():
    sp, audio, voice, done = make()
    ack = sp.begin("a1", kind="ack", lang="de")
    sp.feed("a1", "Mach ich.")
    sp.end("a1")
    assert done.wait(5)
    audio.audible = True
    assert sp.audible_kind() == "ack"
    before = audio.flushes
    sp.drop_clips()
    assert ack.cancel.is_set()
    assert audio.flushes == before + 1
    assert sp.audible_kind() is None
    sp.close()


def test_drop_clips_keeps_claudes_audio_queued_after_ack():
    sp, audio, voice, done = make()
    sp.begin("a2", kind="ack", lang="de")
    sp.feed("a2", "Mach ich.")
    sp.end("a2")
    assert done.wait(5)
    done.clear()
    turn = sp.begin("t9", kind="turn", lang="de")
    sp.feed("t9", "Hier ist die Antwort.")
    sp.end("t9")
    assert done.wait(5)
    before = audio.flushes
    sp.drop_clips()
    assert audio.flushes == before  # Claude's sentence is still in the buffer: do not throw it away
    assert not turn.cancel.is_set()
    assert sp.audible_kind() == "turn"  # the dropped acknowledgement no longer counts
    sp.close()
