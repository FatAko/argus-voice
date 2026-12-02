"""Sprachausgabe mit einer Ersatzstimme: Ansagen zählen nicht als Claudes Worte, Abbruch verstummt sofort,
„speaking“ gilt auch, während der erste Satz noch entsteht."""
import threading
import time

import numpy as np

from agent_voice2.speech import Speaker

RATE = 24000


class FakeVoice:
    sample_rate = RATE
    name = "fake"

    def __init__(self, delay: float = 0.0):
        self.delay = delay
        self.texts: list[str] = []
        self.firsts: list[bool] = []

    def rate_for(self, lang):
        return RATE

    def stream(self, text, lang, stop=None, first=True):
        self.texts.append(text)
        self.firsts.append(first)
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


def test_narration_is_not_claudes_first_words():
    sp, audio, voice, done = make()
    r = sp.begin("t1", kind="turn", lang="de")
    sp.narrate("t1", "Ich lese die README.")
    time.sleep(0.05)
    sp.feed("t1", "Die README beschreibt eine Einkaufsliste.")
    sp.end("t1")
    assert done.wait(5)
    assert r.t_narr_audible is not None and r.t_own_audible is not None
    assert r.t_narr_audible < r.t_own_audible
    assert r.t_first_own_text is not None and r.t_first_own_text > r.t_first_text
    assert r.t_first_own_sentence >= r.t_first_own_text
    assert r.spoken_sentences[0].startswith("Ich lese")
    sp.close()


def test_without_narration_own_equals_first():
    sp, audio, voice, done = make()
    r = sp.begin("t2", kind="turn", lang="de")
    sp.feed("t2", "Canberra ist die Hauptstadt.")
    sp.end("t2")
    assert done.wait(5)
    assert r.t_narr_audible is None
    assert r.t_own_audible is not None
    assert abs(r.t_first_own_text - r.t_first_text) < 0.001
    sp.close()


def test_speaking_covers_synthesis_of_first_sentence():
    sp, audio, voice, done = make(delay=0.3)
    sp.begin("t3", kind="turn", lang="de")
    sp.feed("t3", "Das ist ein Satz.")
    sp.end("t3")
    time.sleep(0.1)  # die Stimme rechnet noch, es ist noch nichts eingereiht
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
    assert voice.texts[0] == "Die Hauptstadt von Australien ist Canberra"  # ohne Komma an die Stimme
    silences = [len(p) for p in audio.parts if not np.any(p)]
    assert silences[0] == int(0.08 * RATE)  # nach dem Halbsatz nur eine Atempause
    assert silences[1] == int(0.22 * RATE)  # nach dem Satz die normale Pause
    sp.close()


def test_marker_only_when_buffer_runs_low():
    sp, audio, voice, done = make()
    audio.buffered_seconds = 3.0  # die Stimme ist gut im Vorlauf
    sp.begin("t7", kind="turn", lang="de")
    sp.feed("t7", "Erster Satz ist hier. Zweiter Satz folgt. Dritter Satz kommt.")
    sp.end("t7")
    assert done.wait(5)
    assert voice.firsts == [True, False, False]
    sp.close()
    sp, audio, voice, done = make()
    audio.buffered_seconds = 0.0  # Puffer leer, etwa nach einer Werkzeugpause
    sp.begin("t8", kind="turn", lang="de")
    sp.feed("t8", "Erster Satz ist hier. Zweiter Satz folgt.")
    sp.end("t8")
    assert done.wait(5)
    assert voice.firsts == [True, True]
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
    assert audio.flushes == before  # Claudes Satz steht noch im Puffer: nicht wegwerfen
    assert not turn.cancel.is_set()
    assert sp.audible_kind() == "turn"  # die verworfene Quittung zählt nicht mehr
    sp.close()
