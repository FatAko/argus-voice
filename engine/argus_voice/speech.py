"""Speech output: the model's text stream becomes sound, sentence by sentence, while the text is still coming in.

    text deltas ─► drop code blocks ─► sentence splitter ─► speakable ─► language per sentence ─► normalize ─► voice
                                                                                                                 │
                                                                               loudspeaker ◄─ audio session ◄────┘

A *reply* (``Reply``) is everything that belongs to one turn of Claude (across all steps and tools), or a fixed text
(greeting, acknowledgement, tool announcement, notice). All replies run one after another in one *audio session*:
acknowledgement, announcement and Claude's reply follow each other seamlessly. ``stop`` ends the session.

New compared with the predecessor:
- **Bilingual:** every sentence is spoken in its own language (``langid``, fallback: the language of the reply).
- **Holding:** a reply to a *provisional* utterance is already computed, but becomes audible only after ``release``.
  If the utterance is retracted, the reply disappears without a trace (``cancel``).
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
    """Writes out numbers, dates, units and abbreviations, in the language of the sentence."""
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
    """Precomputed sound (acknowledgement) that is played at once, without the voice."""

    text: str
    audio: np.ndarray
    rate: int


@dataclass
class Session:
    """One continuous audio output (one token in the playback buffer)."""

    token: int
    sentences: list = field(default_factory=list)  # (start in s within the session, text, reply id)
    enqueued: float = 0.0  # this many seconds of sound are queued

    def spoken_text(self, played: float, rid: str | None = None) -> str:
        return " ".join(t for start, t, r in self.sentences if start < played - 0.05 and (rid is None or r == rid))


CLIP_KINDS = ("ack", "notice", "say")  # the engine's short interjections: talking over them does not interrupt Claude

# timing log per sentence (only for measurement runs): ARGUS_VOICE_TIMING_LOG=<file>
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
    kind: str  # "turn" | "say" | "ack" | "notice"
    lang: str = "de"
    held: bool = False
    t_ref: float | None = None  # end of speech of the utterance being replied to (for the latency)
    session: Session | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    released: threading.Event = field(default_factory=threading.Event)
    t_created: float = field(default_factory=time.monotonic)
    t_first_text: float | None = None
    t_first_sentence: float | None = None
    t_first_enqueue: float | None = None
    t_audible: float | None = None  # when the first sound becomes audible (enqueue + buffer before it + output latency)
    t_first_audible: float | None = None  # when the first sentence becomes audible (set once, for the latency)
    first_start: float | None = None
    text_done: bool = False
    full_text: str = ""
    spoken_sentences: list = field(default_factory=list)
    pending: int = 0
    seconds: float = 0.0

    def __post_init__(self) -> None:
        self.fence = CodeFenceFilter()
        # In Claude's replies the first sound counts: speak the first clause already at the first comma if it has
        # at least four words ("Die Hauptstadt von Australien ist Canberra,"), as the predecessor did.
        self.chunker = SentenceChunker(first_clause_words=4 if self.kind == "turn" else 0, max_chars=220, min_words=1)
        if not self.held:
            self.released.set()


class Speaker:
    """Takes text, speaks it with ``voice`` and plays it through ``audio``."""

    def __init__(self, audio, voice, on_event=None, sentence_gap: float = 0.22, clause_gap: float = 0.08,
                 max_seconds: float = 150.0, lang: str = "de", phrases=None):
        self.audio = audio
        self.voice = voice
        self.rate = voice.sample_rate
        self.on_event = on_event or (lambda *_a, **_k: None)
        self.sentence_gap = sentence_gap
        self.clause_gap = clause_gap
        self.max_seconds = max_seconds
        self.lang = lang  # language of the conversation (the user's last utterance)
        self.phrases = phrases  # precomputed short phrases (Acknowledger), or None
        self.lock = threading.RLock()
        self.session: Session | None = None
        self.replies: dict[str, Reply] = {}
        self.current: Reply | None = None
        self._q: "queue.Queue[tuple[Reply, object] | None]" = queue.Queue()
        self._ids = itertools.count(1)
        self._worker = threading.Thread(target=self._run, name="tts", daemon=True)
        self._worker.start()

    # ------------------------------------------------------------------------------------------ State
    @property
    def speaking(self) -> bool:
        """True while sound is audible or released sentences are still waiting for the voice."""
        with self.lock:
            busy = any(r.pending > 0 and r.released.is_set() for r in self.replies.values() if not r.cancel.is_set())
        return busy or self.audio.audible

    def spoken_text(self, rid: str | None = None) -> str:
        with self.lock:
            s = self.session
            return s.spoken_text(self.audio.response_played_seconds, rid) if s else ""

    def audible_kind(self) -> str | None:
        """Kind of the reply that is audible now or comes next ("turn", "ack", "notice" ...), or None.

        Cancelled replies do not count: if the rest of a dropped acknowledgement is still playing, what follows counts.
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
        """Cancels running acknowledgements, notices and the greeting; Claude's replies stay untouched.

        If no sound of another reply is left in the buffer, the voice goes silent at once; otherwise the short rest of
        the acknowledgement plays out and Claude's sound follows.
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
        """The sentence being spoken now and the one before it (for echo detection)."""
        with self.lock:
            s = self.session
            if s is None:
                return []
            played = self.audio.response_played_seconds
            return [t for start, t, _ in s.sentences if start < played + ahead][-n:]

    # ------------------------------------------------------------------------------------------ Replies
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
        """A held reply may now become audible."""
        reply = self.replies.get(rid)
        if reply is not None:
            reply.released.set()

    def feed(self, rid: str, text: str) -> None:
        reply = self.replies.get(rid)
        if reply is None or reply.cancel.is_set() or reply.text_done:
            return
        if reply.t_first_text is None and text.strip():
            reply.t_first_text = time.monotonic()
        if _TIMING_LOG:
            _timing(ev="text", rid=rid, n=len(text), text=text[:30], t=round(time.monotonic(), 3))
        reply.full_text += text
        for sentence in reply.chunker.feed(reply.fence.feed(text)):
            self._emit(reply, sentence)

    def flush(self, rid: str) -> None:
        """A text block has ended (Claude is about to call a tool): speak the unfinished rest now."""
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
        self._q.put((reply, None))  # end marker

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
        # first clause spoken early ("...ist Canberra,"): only a short breath pause after it, not a sentence end
        clause = sentence.rstrip().endswith((",", ";", ":", "–", "—"))
        reply.pending += 1
        self._q.put((reply, (text, lang, clause, time.monotonic())))

    def cancel(self, rid: str) -> None:
        """Cancels a reply; if it already has sound in the buffer, the voice goes silent at once (Esc, retraction)."""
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
        """Goes silent at once and drops all replies; returns what could be heard of the last reply."""
        with self.lock:
            spoken = self.spoken_text()
            for r in self.replies.values():
                r.cancel.set()
                r.released.set()
            self.audio.flush()
            self.session = None
            return spoken

    # ------------------------------------------------------------------------------------------ Worker thread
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
            except Exception as exc:  # the voice must never die
                self.on_event("error", text=f"Speech output: {type(exc).__name__}: {exc}")
            finally:
                reply.pending -= 1  # only after speaking: "speaking" also holds while the sentence is being generated

    def _speak(self, reply: Reply, payload) -> None:
        clause, t_emit = False, time.monotonic()
        t_call = time.monotonic()
        if isinstance(payload, Clip):
            sentence, chunks, rate = payload.text, [payload.audio[i:i + 2400] for i in range(0, len(payload.audio), 2400)], payload.rate
        else:
            sentence, lang, clause, t_emit = payload
            rate = self.rate
            cached = self.phrases.short_clip(sentence, lang) if self.phrases is not None else None
            if cached is not None:  # checked short phrase: at once and without risk
                chunks = [cached[i:i + 2400] for i in range(0, len(cached), 2400)]
            else:
                chunks = self.voice.stream(normalize(sentence, lang), lang, reply.cancel)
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
                    if reply.t_first_audible is None:
                        reply.t_first_audible = t_hear
                    _timing(rid=reply.rid, kind=reply.kind, text=sentence[:60],
                            queue_ms=round((t_call - t_emit) * 1000), first_chunk_ms=round((time.monotonic() - t_call) * 1000),
                            ahead_ms=round(ahead * 1000), t=round(time.monotonic(), 3))
                    if reply.first_start is None:
                        reply.first_start = session.enqueued
                        reply.t_first_enqueue = time.monotonic()
                        # audible once everything queued before it has played (acknowledgement, previous sentence)
                        reply.t_audible = reply.t_first_enqueue + self.audio.buffered_seconds + self.audio.out_latency
                        self.on_event("reply_audio_start", reply=reply)
                self.audio.play(c, rate, session.token)
                session.enqueued += len(c) / rate
                reply.seconds += len(c) / rate

        def out(chunk: np.ndarray) -> None:
            if not len(chunk) or reply.cancel.is_set():
                return
            if not reply.released.is_set():
                held.append(chunk)  # compute ahead, but not audible yet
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
                time.sleep(0.03)  # do not compute arbitrarily far ahead
        if held:
            while not reply.released.wait(0.05):  # held reply: wait for release or cancellation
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
        """When the first sound of this reply came out of the loudspeaker (monotonic clock), if known."""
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
