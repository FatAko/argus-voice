"""Sprachausgabe: Aus dem Textstrom des Modells wird Ton, Satz für Satz, während der Text noch entsteht.

    Text-Deltas ─► Codeblöcke weg ─► Satz-Zerleger ─► sprechbar ─► Sprache je Satz ─► Normalisierung ─► Stimme
                                                                                                         │
                                                                         Lautsprecher ◄─ Tonsitzung ◄────┘

Eine *Antwort* (``Reply``) ist alles, was zu einem Turn von Claude gehört (über alle Schritte und Werkzeuge hinweg),
oder ein fester Text (Begrüßung, Quittung, Werkzeug-Ansage, Hinweis). Alle Antworten laufen in einer *Tonsitzung*
nacheinander: Quittung, Ansage und Claudes Antwort schließen nahtlos aneinander an. ``stop`` beendet die Sitzung.

Neu gegenüber dem Vorgänger:
- **Zweisprachig:** Jeder Satz wird in seiner Sprache gesprochen (``langid``, Rückfall: Sprache der Antwort).
- **Halten:** Eine Antwort auf eine *vorläufige* Äußerung wird schon berechnet, aber erst nach ``release`` hörbar.
  Wird die Äußerung zurückgezogen, verschwindet die Antwort spurlos (``cancel``).
"""
from __future__ import annotations

import itertools
import json
import os
import queue
import re
import threading
import time
from dataclasses import dataclass, field

import numpy as np

from .chunker import SentenceChunker
from .langid import detect
from .speakable import CodeFenceFilter, speakable

_WORD = re.compile(r"[A-Za-zÄÖÜäöüß0-9]{2,}")


def normalize(text: str, lang: str) -> str:
    """Zahlen, Daten, Einheiten, Abkürzungen ausschreiben, in der Sprache des Satzes."""
    try:
        if lang == "en":
            from .normalize_en import normalize_en

            return normalize_en(text)
        from .normalize_de import normalize_de

        return normalize_de(text)
    except Exception:
        return text


@dataclass
class Clip:
    """Fertig berechneter Ton (Quittung), der ohne Stimme sofort abgespielt wird."""

    text: str
    audio: np.ndarray
    rate: int


@dataclass
class Session:
    """Eine zusammenhängende Tonausgabe (eine Marke im Wiedergabepuffer)."""

    token: int
    sentences: list = field(default_factory=list)  # (Start in s innerhalb der Sitzung, Text, Antwort-Id)
    enqueued: float = 0.0  # so viele Sekunden Ton sind eingereiht

    def spoken_text(self, played: float, rid: str | None = None) -> str:
        return " ".join(t for start, t, r in self.sentences if start < played - 0.05 and (rid is None or r == rid))


CLIP_KINDS = ("ack", "notice", "say")  # kurze Einwürfe der Engine: darüber hinwegzureden unterbricht Claude nicht

# Zeitprotokoll je Satz (nur für Messläufe): ARGUS_VOICE_TIMING_LOG=<Datei>
_TIMING_LOG = os.environ.get("ARGUS_VOICE_TIMING_LOG")


def _timing(**row) -> None:
    if not _TIMING_LOG:
        return
    try:
        with open(_TIMING_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


@dataclass
class Reply:
    rid: str
    kind: str  # "turn" | "say" | "ack" | "narration" | "notice"
    lang: str = "de"
    held: bool = False
    t_ref: float | None = None  # Sprechende der Äußerung, auf die geantwortet wird (für die Latenz)
    session: Session | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    released: threading.Event = field(default_factory=threading.Event)
    t_created: float = field(default_factory=time.monotonic)
    t_first_text: float | None = None
    t_first_sentence: float | None = None
    t_first_enqueue: float | None = None
    t_audible: float | None = None  # wann der erste Ton hörbar wird (Einreihen + Puffer davor + Ausgabelatenz)
    # Claudes eigene Worte getrennt von Werkzeug-Ansagen der Engine (für ehrliche Latenzmessung)
    t_first_own_text: float | None = None
    t_first_own_sentence: float | None = None
    t_own_audible: float | None = None
    t_narr_audible: float | None = None
    narrating: bool = False
    first_start: float | None = None
    text_done: bool = False
    full_text: str = ""
    spoken_sentences: list = field(default_factory=list)
    pending: int = 0
    seconds: float = 0.0

    def __post_init__(self) -> None:
        self.fence = CodeFenceFilter()
        # Bei Claudes Antworten zählt der erste Ton: den ersten Halbsatz schon am ersten Komma sprechen, wenn er
        # mindestens vier Wörter hat („Die Hauptstadt von Australien ist Canberra,“), wie beim Vorgänger.
        self.chunker = SentenceChunker(first_clause_words=4 if self.kind == "turn" else 0, max_chars=220, min_words=1)
        if not self.held:
            self.released.set()


class Speaker:
    """Nimmt Text entgegen, spricht ihn mit ``voice`` und spielt ihn über ``audio`` ab."""

    def __init__(self, audio, voice, on_event=None, sentence_gap: float = 0.22, clause_gap: float = 0.08,
                 max_seconds: float = 150.0, lang: str = "de", phrases=None):
        self.audio = audio
        self.voice = voice
        self.rate = voice.sample_rate
        self.on_event = on_event or (lambda *_a, **_k: None)
        self.sentence_gap = sentence_gap
        self.clause_gap = clause_gap
        self.max_seconds = max_seconds
        self.lang = lang  # Sprache des Gesprächs (letzte Äußerung des Nutzers)
        self.phrases = phrases  # vorberechnete Kurzsätze (Acknowledger), oder None
        self.marker_below = 0.7  # Startmarke, wenn weniger Ton im Puffer steht (s); ohne Marke ~0,3–0,6 s bis zum Ton
        self.lock = threading.RLock()
        self.session: Session | None = None
        self.replies: dict[str, Reply] = {}
        self.current: Reply | None = None
        self._q: "queue.Queue[tuple[Reply, object] | None]" = queue.Queue()
        self._ids = itertools.count(1)
        self._worker = threading.Thread(target=self._run, name="tts", daemon=True)
        self._worker.start()

    # ------------------------------------------------------------------------------------------ Zustand
    @property
    def speaking(self) -> bool:
        """True, solange Ton zu hören ist oder freigegebene Sätze auf ihre Stimme warten."""
        with self.lock:
            busy = any(r.pending > 0 and r.released.is_set() for r in self.replies.values() if not r.cancel.is_set())
        return busy or self.audio.audible

    def spoken_text(self, rid: str | None = None) -> str:
        with self.lock:
            s = self.session
            return s.spoken_text(self.audio.response_played_seconds, rid) if s else ""

    def audible_kind(self) -> str | None:
        """Art der Antwort, die gerade zu hören ist oder als Nächstes kommt ("turn", "ack", "notice" …), oder None.

        Abgebrochene Antworten zählen nicht: Läuft noch der Rest einer verworfenen Quittung, zählt, was danach kommt.
        """
        with self.lock:
            s = self.session
            if s is not None and s.sentences:
                played = self.audio.response_played_seconds
                started = [i for i, (start, _, _) in enumerate(s.sentences) if start <= played + 0.05]
                for _, _, rid in s.sentences[started[-1] if started else 0:]:
                    r = self.replies.get(rid)
                    if r is not None and not r.cancel.is_set():
                        return r.kind
            pending = [r for r in self.replies.values() if r.pending > 0 and r.released.is_set() and not r.cancel.is_set()]
            return pending[0].kind if pending else None

    def drop_clips(self) -> None:
        """Laufende Quittungen, Hinweise und die Begrüßung abbrechen; Claudes Antworten bleiben unberührt.

        Steht im Puffer kein Ton einer anderen Antwort mehr an, verstummt die Stimme sofort; sonst läuft der kurze Rest
        der Quittung aus und Claudes Ton folgt.
        """
        with self.lock:
            clips = [r for r in self.replies.values() if r.kind in CLIP_KINDS and not r.cancel.is_set()]
            for r in clips:
                r.cancel.set()
                r.released.set()
            s = self.session
            if s is not None:
                played = self.audio.response_played_seconds
                sent = s.sentences
                for i, (start, _, rid) in enumerate(sent):
                    end = sent[i + 1][0] if i + 1 < len(sent) else s.enqueued
                    r = self.replies.get(rid)
                    if end > played + 0.02 and r is not None and r.kind not in CLIP_KINDS and not r.cancel.is_set():
                        return
            self.audio.flush()
            self.session = None

    def recent_sentences(self, ahead: float = 0.5, n: int = 2) -> list[str]:
        """Der gerade gesprochene und der vorige Satz (für die Echo-Erkennung)."""
        with self.lock:
            s = self.session
            if s is None:
                return []
            played = self.audio.response_played_seconds
            return [t for start, t, _ in s.sentences if start < played + ahead][-n:]

    # ------------------------------------------------------------------------------------------ Antworten
    def _current_session(self) -> Session:
        with self.lock:
            if self.session is None:
                self.session = Session(self.audio.begin_response())
            return self.session

    def begin(self, rid: str | None = None, kind: str = "turn", t_ref: float | None = None, lang: str | None = None,
              held: bool = False) -> Reply:
        with self.lock:
            rid = rid or f"{kind}-{next(self._ids)}"
            old = self.replies.get(rid)
            if old is not None and not old.cancel.is_set():
                return old
            reply = Reply(rid, kind, lang=lang or self.lang, held=held, t_ref=t_ref)
            self.replies[rid] = reply
            self.current = reply
            done = [k for k, r in self.replies.items() if r.text_done and r.pending == 0 and k != rid]
            for k in done[:-8]:
                self.replies.pop(k, None)
            return reply

    def release(self, rid: str) -> None:
        """Eine gehaltene Antwort darf jetzt hörbar werden."""
        reply = self.replies.get(rid)
        if reply is not None:
            reply.released.set()

    def feed(self, rid: str, text: str) -> None:
        reply = self.replies.get(rid)
        if reply is None or reply.cancel.is_set() or reply.text_done:
            return
        if reply.t_first_text is None:
            reply.t_first_text = time.monotonic()
        if not reply.narrating and reply.t_first_own_text is None and text.strip():
            reply.t_first_own_text = time.monotonic()
        if _TIMING_LOG:
            _timing(ev="text", rid=rid, n=len(text), text=text[:30], t=round(time.monotonic(), 3))
        reply.full_text += text
        for sentence in reply.chunker.feed(reply.fence.feed(text)):
            self._emit(reply, sentence)

    def flush(self, rid: str) -> None:
        """Ein Textblock ist zu Ende (Claude ruft gleich ein Werkzeug auf): Angefangenes jetzt sprechen."""
        reply = self.replies.get(rid)
        if reply is None or reply.cancel.is_set():
            return
        rest = reply.fence.flush()
        reply.fence = CodeFenceFilter()
        for sentence in reply.chunker.feed(rest) + reply.chunker.flush():
            self._emit(reply, sentence)

    def end(self, rid: str) -> None:
        reply = self.replies.get(rid)
        if reply is None:
            return
        if _TIMING_LOG:
            _timing(ev="ende", rid=rid, t=round(time.monotonic(), 3))
        self.flush(rid)
        reply.text_done = True
        self._q.put((reply, None))  # Endmarke

    def narrate(self, rid: str, phrase: str) -> None:
        """Werkzeug-Ansage der Engine in Claudes Antwort einfügen (zählt nicht als Claudes eigene Worte)."""
        reply = self.replies.get(rid)
        if reply is None or reply.cancel.is_set():
            return
        reply.narrating = True
        try:
            self.feed(rid, " " + phrase + " ")
            self.flush(rid)
        finally:
            reply.narrating = False

    def say(self, text: str, kind: str = "say", t_ref: float | None = None, lang: str | None = None) -> Reply:
        reply = self.begin(kind=kind, t_ref=t_ref, lang=lang)
        self.feed(reply.rid, text)
        self.end(reply.rid)
        return reply

    def play_clip(self, clip: Clip, kind: str = "ack", t_ref: float | None = None) -> Reply:
        reply = self.begin(kind=kind, t_ref=t_ref)
        reply.full_text = clip.text
        reply.pending += 1
        reply.t_first_sentence = time.monotonic()
        self._q.put((reply, clip))
        reply.text_done = True
        self._q.put((reply, None))
        return reply

    def _emit(self, reply: Reply, sentence: str) -> None:
        lang = detect(sentence, reply.lang)
        text = speakable(sentence, lang)
        if not _WORD.search(text):
            return
        if reply.t_first_sentence is None:
            reply.t_first_sentence = time.monotonic()
        if _TIMING_LOG:
            _timing(ev="satz", rid=reply.rid, text=sentence[:40], t=round(time.monotonic(), 3))
        own = not reply.narrating
        if own and reply.t_first_own_sentence is None:
            reply.t_first_own_sentence = time.monotonic()
        # vorgezogener erster Halbsatz („…ist Canberra,“): danach nur eine kurze Atempause, kein Satzende
        clause = sentence.rstrip().endswith((",", ";", ":", "–", "—"))
        reply.pending += 1
        self._q.put((reply, (text, lang, own, clause, time.monotonic())))

    def cancel(self, rid: str) -> None:
        """Eine Antwort abbrechen; hat sie schon Ton im Puffer, verstummt die Stimme sofort (Esc, Rückzug)."""
        with self.lock:
            reply = self.replies.get(rid)
            if reply is None:
                return
            reply.cancel.set()
            reply.released.set()
            if reply.session is not None and reply.session is self.session and reply.first_start is not None:
                self.audio.flush()
                self.session = None

    def stop(self) -> str:
        """Sofort verstummen, alle Antworten verwerfen; liefert, was von der letzten Antwort zu hören war."""
        with self.lock:
            spoken = self.spoken_text()
            for r in self.replies.values():
                r.cancel.set()
                r.released.set()
            self.audio.flush()
            self.session = None
            return spoken

    # ------------------------------------------------------------------------------------------ Arbeits-Thread
    def _run(self) -> None:
        while True:
            item = self._q.get()
            if item is None:
                return
            reply, payload = item
            if payload is None:
                if not reply.cancel.is_set():
                    self.on_event("reply_text_done", reply=reply)
                continue
            try:
                if reply.cancel.is_set() or reply.seconds > self.max_seconds:
                    continue
                self._speak(reply, payload)
            except Exception as exc:  # die Stimme darf nie sterben
                self.on_event("error", text=f"Sprachausgabe: {type(exc).__name__}: {exc}")
            finally:
                reply.pending -= 1  # erst nach dem Sprechen: „speaking“ gilt auch, solange der Satz noch entsteht

    def _speak(self, reply: Reply, payload) -> None:
        own, clause, t_emit = True, False, time.monotonic()
        t_call = time.monotonic()
        marker = False
        if isinstance(payload, Clip):
            sentence, chunks, rate = payload.text, [payload.audio[i:i + 2400] for i in range(0, len(payload.audio), 2400)], payload.rate
        else:
            sentence, lang = payload[0], payload[1]
            own = payload[2] if len(payload) > 2 else True
            clause = payload[3] if len(payload) > 3 else False
            t_emit = payload[4] if len(payload) > 4 else t_emit
            rate = self.voice.rate_for(lang) if hasattr(self.voice, "rate_for") else self.rate
            cached = self.phrases.short_clip(sentence, lang) if self.phrases is not None else None
            if cached is not None:  # geprüfter Kurzsatz: sofort und ohne Risiko
                chunks = [cached[i:i + 2400] for i in range(0, len(cached), 2400)]
            else:
                # Startmarke (Ton ab dem ersten Rahmen), wenn man die Startzeit hört: beim ersten Satz einer Antwort und
                # immer, wenn kaum noch Ton im Puffer ist (nach einer Werkzeugpause). Sonst entsteht der Satz, während
                # der vorige noch läuft, und klingt ohne Marke etwas natürlicher.
                marker = not reply.spoken_sentences or self.audio.buffered_seconds < self.marker_below
                chunks = self.voice.stream(normalize(sentence, lang), lang, reply.cancel, first=marker)
        held: list[np.ndarray] = []
        started = False
        session = None

        def emit(parts: list[np.ndarray]) -> None:
            nonlocal started, session
            if session is None:
                session = self._current_session()
                if reply.session is not session:
                    reply.session = session
                    reply.first_start = None
            for c in parts:
                if not started:
                    started = True
                    with self.lock:
                        session.sentences.append((session.enqueued, sentence, reply.rid))
                        del session.sentences[:-40]
                    ahead = self.audio.buffered_seconds
                    t_hear = time.monotonic() + ahead + self.audio.out_latency
                    if own and reply.t_own_audible is None:
                        reply.t_own_audible = t_hear
                    elif not own and reply.t_narr_audible is None:
                        reply.t_narr_audible = t_hear
                    _timing(rid=reply.rid, kind=reply.kind, own=own, marker=marker, text=sentence[:60],
                            queue_ms=round((t_call - t_emit) * 1000), first_chunk_ms=round((time.monotonic() - t_call) * 1000),
                            ahead_ms=round(ahead * 1000), t=round(time.monotonic(), 3))
                    if reply.first_start is None:
                        reply.first_start = session.enqueued
                        reply.t_first_enqueue = time.monotonic()
                        # hörbar wird es, wenn alles davor Eingereihte gespielt ist (Quittung, voriger Satz)
                        reply.t_audible = reply.t_first_enqueue + self.audio.buffered_seconds + self.audio.out_latency
                        self.on_event("reply_audio_start", reply=reply)
                self.audio.play(c, rate, session.token)
                session.enqueued += len(c) / rate
                reply.seconds += len(c) / rate

        def out(chunk: np.ndarray) -> None:
            if not len(chunk) or reply.cancel.is_set():
                return
            if not reply.released.is_set():
                held.append(chunk)  # vorrechnen, aber noch nicht hörbar
                return
            if held:
                emit(held)
                held.clear()
            emit([chunk])

        for chunk in chunks:
            if reply.cancel.is_set():
                return
            out(chunk)
            while self.audio.buffered_seconds > 8.0 and not reply.cancel.is_set():
                time.sleep(0.03)  # nicht beliebig weit vorausrechnen
        if held:
            while not reply.released.wait(0.05):  # gehaltene Antwort: auf Freigabe oder Abbruch warten
                if reply.cancel.is_set():
                    return
            if reply.cancel.is_set():
                return
            emit(held)
            held.clear()
        if reply.cancel.is_set() or not started:
            return
        reply.spoken_sentences.append(sentence)
        gap = 0.08 if isinstance(payload, Clip) else (
            self.clause_gap if clause or sentence.rstrip().endswith((",", ";", ":")) else self.sentence_gap)
        silence = np.zeros(int(gap * rate), dtype=np.float32)
        self.audio.play(silence, rate, session.token)
        session.enqueued += len(silence) / rate

    def first_audio_time(self, reply: Reply) -> float | None:
        """Wann der erste Ton dieser Antwort aus dem Lautsprecher kam (monotone Uhr), sofern bekannt."""
        if reply.first_start is None:
            return None
        if reply.t_audible is not None:
            return reply.t_audible
        first_out = self.audio.first_out_time
        if first_out is None:
            return None
        t = first_out + reply.first_start
        if reply.t_first_enqueue is not None:
            t = max(t, reply.t_first_enqueue)
        return t + self.audio.out_latency

    def close(self) -> None:
        self._q.put(None)
