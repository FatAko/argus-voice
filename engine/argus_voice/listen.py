"""Listening: detect speech, detect the end of turn, detect barge-in, submit provisionally and confirm.

Course of an utterance
  1. Silero VAD reports speech: 4 frames (128 ms) in a row open an utterance; while the voice is speaking, 2 of the
     last 4 are enough (fast barge-in). What came before is included as pre-roll (384 ms).
  2. At the first silent frame Parakeet already starts recognition (speculatively; usually done before the end of
     turn is decided).
  3. After 128 ms of silence Smart Turn judges by the sound, ``turn.decide`` by the wording:
       done   -> utterance final (``on_utterance(final)``)
       likely -> utterance *provisional* (``on_utterance(provisional)``): Claude already starts. After ``confirm_pause``
                 of silence: ``on_confirm``; if the user keeps talking before that: ``on_retract``, keep listening.
       wait   -> keep listening; once the wait time has passed without speech, the utterance is submitted as final.
  4. If the person speaks while the voice is speaking, the voice goes silent at once (``pause``). Only once words are
     recognized that are not its own echo does it count as interrupted; otherwise it keeps speaking (``resume``).
"""
from __future__ import annotations

import collections
import difflib
import itertools
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np

from .speech import CLIP_KINDS
from .turn import TurnRules, decide, is_stop_command, sounds_like_stop

FRAME_S = 0.032
_WORD = re.compile(r"[A-Za-zÄÖÜäöüß]{2,}|\d+")  # numbers count as words (Parakeet transcribes "Fünf." as "5.")


@dataclass
class ListenConfig:
    vad_on: float = 0.5
    vad_barge: float = 0.4  # while the voice is speaking: in double-talk, AEC also attenuates the person's voice
    vad_off: float = 0.35
    start_frames: int = 4  # 128 ms of speech in a row open an utterance
    barge_frames: int = 2  # while the voice is speaking: 2 of the last 4 frames
    endpoint_frames: int = 4  # 128 ms of silence: check for the end of turn
    max_utterance_s: float = 25.0
    partial_every: int = 19  # a partial recognition for the display every ~0.6 s of speech
    echo_check: bool = True  # tell the voice's own echo from an interjection (off with headphones)
    rules: TurnRules = field(default_factory=TurnRules)


@dataclass
class Utterance:
    id: int
    text: str
    lang: str
    t_start: float
    t_end: float  # last speech frame
    t_commit: float
    p_complete: float
    status: str  # 'final' | 'provisional'
    why: str
    replaces: int | None = None  # id of a retracted provisional utterance that this one completes
    interrupted: dict | None = None  # {"spoken": ...} if the voice was interrupted by it
    stt_ms: float = 0.0
    turn_ms: float = 0.0


class Listener:
    def __init__(self, cfg: ListenConfig, vad, turn_model, asr, speaker, on_utterance, on_confirm=None,
                 on_retract=None, on_event=None, lang_hint: str = "de"):
        self.cfg = cfg
        self.vad, self.turn_model, self.asr, self.speaker = vad, turn_model, asr, speaker
        self.on_utterance = on_utterance
        self.on_confirm = on_confirm or (lambda *_: None)
        self.on_retract = on_retract or (lambda *_: None)
        self.on_event = on_event or (lambda *_a, **_k: None)
        self.lang_hint = lang_hint
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="turn")
        self._ids = itertools.count(1)
        self.muted = False
        self.in_speech = False
        self.epoch = 0
        self.speech_run = 0
        self.silence = 0
        self.utt: list[np.ndarray] = []
        self.turn_frames: list[np.ndarray] = []
        self.preroll: collections.deque = collections.deque(maxlen=12)
        self.recent: collections.deque = collections.deque(maxlen=4)
        self.t_speech_start = 0.0
        self.t_last_speech = 0.0
        self.stt_future = None
        self.partial_future = None
        self.frames_since_partial = 0
        self.heard = ""
        # started text that waits for its continuation
        self.pending_text = ""
        self.pending_lang = lang_hint
        self.pending_t_start = 0.0
        self.pending_t_end = 0.0
        self.pending_deadline: float | None = None
        # submitted provisionally, waits for confirmation
        self.provisional: Utterance | None = None
        self.confirm_deadline: float | None = None
        self.retracted_id: int | None = None
        # barge-in
        self.barge = False
        self.barge_words = False  # this barge-in already brought real words: a noise no longer lets the voice resume
        self.barge_spoken = ""
        self.forced = False  # very long utterance: end already forced
        self.false_starts = 0

    # ------------------------------------------------------------------------------------------ Control
    def set_muted(self, muted: bool) -> None:
        with self.lock:
            self.muted = muted
            if muted:
                self.epoch += 1  # discard running checks
                self._reset_segment()
                self.pending_text, self.pending_deadline, self.retracted_id = "", None, None
                if self.barge:  # barge-in without a result: the voice keeps speaking
                    self.barge = self.barge_words = False
                    self.speaker.audio.resume()
                if self.provisional is not None:  # the person has stopped talking: confirmed
                    utt, self.provisional, self.confirm_deadline = self.provisional, None, None
                    self.turn_frames = []
                    self._confirm(utt)

    def _reset_segment(self) -> None:
        self.in_speech = False
        self.forced = False
        self.utt, self.silence, self.speech_run = [], 0, 0

    def _confirm(self, utt: Utterance) -> None:
        try:
            self.on_confirm(utt)
        except Exception as exc:
            self.on_event("error", text=f"Confirming: {type(exc).__name__}: {exc}")

    def _barge_now(self) -> None:
        """Stop the voice at once because the person is speaking. A mere acknowledgement or notice is simply
        dropped: talking over it does not mean interrupting Claude."""
        kind = self.speaker.audible_kind()
        if kind is None or kind in CLIP_KINDS:  # only an acknowledgement, a greeting or the rest of a discarded reply
            self.speaker.drop_clips()
            return
        self.barge = True
        self.barge_words = False
        self.barge_spoken = self.speaker.spoken_text()
        self.speaker.audio.pause()  # go silent at once
        stop_ms = (self.speaker.audio.pause_time - self.t_speech_start + self.speaker.audio.out_latency) * 1000
        self.on_event("barge_pause", stop_ms=round(stop_ms))

    @property
    def busy(self) -> bool:
        """Someone is speaking or an utterance is still open (display: "listening")."""
        return self.in_speech or bool(self.pending_text) or self.provisional is not None

    # ------------------------------------------------------------------------------------------ Frames
    def on_frame(self, frame: np.ndarray, t: float) -> None:
        cfg = self.cfg
        if self.muted:
            return
        with self.lock:
            p = self.vad.prob(frame)
            if not self.in_speech:
                self.preroll.append(frame)
                if self.pending_text or self.provisional is not None:
                    self.turn_frames.append(frame)
                audible = self.speaker is not None and self.speaker.audio.audible
                hit = p >= (cfg.vad_barge if audible else cfg.vad_on)
                self.recent.append(hit)
                self.speech_run = self.speech_run + 1 if hit else 0
                if audible:
                    started, need = hit and sum(self.recent) >= cfg.barge_frames, len(self.recent)
                else:
                    started, need = self.speech_run >= cfg.start_frames, cfg.start_frames
                if started:
                    self.recent.clear()
                    self._speech_started(t, need)
                elif self.speech_run == 0:
                    self._check_deadlines(t)
                return
            self.utt.append(frame)
            self.turn_frames.append(frame)
            if not self.barge and self.speaker is not None and self.speaker.speaking:
                kind = self.speaker.audible_kind()
                if kind is not None and kind not in CLIP_KINDS:
                    self._barge_now()  # Claude starts while the person is still speaking: do not talk over them
            if p >= cfg.vad_off:
                if self.silence:
                    self.epoch += 1  # speech goes on: discard the running check
                self.silence = 0
                self.t_last_speech = t
                self.frames_since_partial += 1
                if len(self.utt) * FRAME_S > cfg.max_utterance_s and not self.forced:
                    self._force_endpoint()
                elif (self.frames_since_partial >= cfg.partial_every
                      and (self.partial_future is None or self.partial_future.done())):
                    self.frames_since_partial = 0
                    self.partial_future = self.asr.submit(np.concatenate(self.utt), purpose="partial")
                    self.partial_future.add_done_callback(self._partial_done)
            else:
                self.silence += 1
                if self.silence == 1:
                    self.stt_future = (self.epoch, self.asr.submit(np.concatenate(self.utt), stale=self._stale(self.epoch)))
                if self.silence == cfg.endpoint_frames:
                    epoch = self.epoch
                    fut = self.stt_future[1] if self.stt_future and self.stt_future[0] == epoch else \
                        self.asr.submit(np.concatenate(self.utt), stale=self._stale(epoch))
                    turn_audio = np.concatenate(self.turn_frames[-250:])
                    # Made of several parts (thinking pause, retracted): recognize all of it again in one pass.
                    # With more context Parakeet gets words and the language right more often than in short pieces.
                    multi = bool(self.pending_text) or self.provisional is not None
                    full_fut = (self.asr.submit(np.concatenate(self.turn_frames), stale=self._stale(epoch))
                                if multi and len(self.turn_frames) <= 940 else None)
                    self.pool.submit(self._evaluate, epoch, turn_audio, fut, self.t_speech_start, self.t_last_speech,
                                     False, full_fut)

    def _stale(self, epoch: int):
        """For recognition: is this job outdated (speech has gone on since)? Then nobody is waiting for it."""
        return lambda: epoch != self.epoch

    def _check_deadlines(self, t: float) -> None:
        now = time.monotonic()
        if self.provisional is not None and self.confirm_deadline is not None and now >= self.confirm_deadline:
            utt = self.provisional
            self.provisional, self.confirm_deadline = None, None
            self.turn_frames = []
            self._confirm(utt)
        elif self.pending_text and self.pending_deadline is not None and now >= self.pending_deadline:
            self._commit(self.pending_text, self.pending_lang, self.pending_t_start, self.pending_t_end, 0.0,
                         "final", "wait time expired")

    def _partial_done(self, fut) -> None:
        try:
            tr = fut.result()
        except Exception:
            return
        if tr and tr.text and self.in_speech:
            self.heard = (self.pending_text + " " + tr.text).strip()
            self.on_event("hearing", text=self.heard)

    def _force_endpoint(self) -> None:
        """Very long utterance without a pause: close it now (once, not on every further frame)."""
        self.forced = True
        self.epoch += 1
        fut = self.asr.submit(np.concatenate(self.utt))
        self.pool.submit(self._evaluate, self.epoch, None, fut, self.t_speech_start, self.t_last_speech, True)

    def _speech_started(self, t: float, need: int) -> None:
        self.in_speech = True
        self.silence = 0
        self.speech_run = 0
        self.utt = list(self.preroll)
        if not self.pending_text and self.provisional is None:
            self.turn_frames = list(self.preroll)
        self.preroll.clear()
        self.epoch += 1
        self.frames_since_partial = 0
        self.stt_future = None
        self.t_speech_start = t - need * FRAME_S
        self.t_last_speech = t
        self.pending_deadline = None
        # A provisional utterance is only put on hold here (no confirmation while someone speaks). It is retracted
        # only once real words come (_apply); a cough or the voice's own echo thus costs nothing.
        self.confirm_deadline = None
        if not self.pending_text and self.provisional is None:
            self.pending_t_start = self.t_speech_start
        if self.speaker is not None and self.speaker.speaking and not self.barge:
            self._barge_now()
        self.on_event("speech_start")

    def _retract_provisional(self) -> None:
        """Speech went on before the provisional utterance was confirmed: retract it, its text becomes the start."""
        utt = self.provisional
        if utt is None:
            return
        self.provisional, self.confirm_deadline = None, None
        self.pending_text, self.pending_lang = utt.text, utt.lang
        self.pending_t_start, self.pending_t_end = utt.t_start, utt.t_end
        self.retracted_id = utt.id
        try:
            self.on_retract(utt)
        except Exception as exc:
            self.on_event("error", text=f"Retracting: {type(exc).__name__}: {exc}")

    # ------------------------------------------------------------------------------------------ Evaluation
    def _evaluate(self, epoch: int, turn_audio, fut, t_start: float, t_end: float, forced: bool = False,
                  full_fut=None) -> None:
        try:
            t0 = time.monotonic()
            p = 1.0 if forced else self.turn_model.prob_complete(turn_audio)
            turn_ms = (time.monotonic() - t0) * 1000
            tr = fut.result()
            tr_full = full_fut.result() if full_fut is not None else None
            with self.lock:
                if epoch != self.epoch or not self.in_speech:
                    return
                self._apply(tr, p, t_start, t_end, turn_ms, forced, tr_full)
        except Exception as exc:
            self.on_event("error", text=f"End-of-turn check: {type(exc).__name__}: {exc}")
            with self.lock:
                if epoch != self.epoch:
                    return
                self._reset_segment()
                if self.barge and not self.barge_words:
                    self.barge = False
                    self.speaker.audio.resume()
                if self.provisional is not None:
                    self.confirm_deadline = time.monotonic() + 0.3
                elif self.pending_text:
                    self.pending_deadline = time.monotonic() + self.cfg.rules.wait_unsure

    def _looks_like_echo(self, text: str) -> bool:
        """True if what was heard is almost word for word what the voice itself said last (loudspeaker echo)."""
        if not self.cfg.echo_check or self.speaker is None:
            return False
        heard = [w.lower() for w in _WORD.findall(text)]
        if len(heard) < 3:
            return False
        own = [w.lower() for w in _WORD.findall(" ".join(self.speaker.recent_sentences()))]
        if not own:
            return False
        m = difflib.SequenceMatcher(None, heard, own, autojunk=False).find_longest_match(0, len(heard), 0, len(own))
        # Echo only if almost everything heard comes word for word from the voice's own text: "Nein, nicht die Datei
        # löschen" in reply to "Soll ich die Datei löschen?" is an answer, not an echo.
        return m.size >= max(3, len(heard) - 1)

    def _apply(self, tr, p: float, t_start: float, t_end: float, turn_ms: float, forced: bool, tr_full=None) -> None:
        self._reset_segment()
        text = tr.text if tr else ""
        has_words = bool(_WORD.search(text))
        echo = has_words and self._looks_like_echo(text)
        if self.barge and not self.barge_words and (not has_words or echo):
            self.barge = False
            self.false_starts += 1
            self.speaker.audio.resume()  # noise or the voice's own echo: keep speaking
            self.on_event("barge_resume", text=text, echo=has_words)
            if self.provisional is not None:
                self.confirm_deadline = time.monotonic() + 0.3
            elif self.pending_text:
                self.pending_deadline = time.monotonic() + self.cfg.rules.wait_unsure
            return
        if not has_words or echo:
            self.false_starts += 1
            self.on_event("noise", text=text)
            if self.provisional is not None:  # only a sound in the confirmation pause: confirm right away
                self.confirm_deadline = time.monotonic() + 0.3
            elif self.pending_text:
                # A wordless sound in the middle of an open utterance is almost always a filler word ("ähm", "hm")
                # that Parakeet does not transcribe: the person is still thinking, so wait longer, not shorter.
                self.pending_deadline = max(self.pending_deadline or 0.0,
                                            time.monotonic() + self.cfg.rules.wait_dangling)
            return
        if self.barge:
            self.barge_words = True
            if not is_stop_command(text) and sounds_like_stop(text):
                text = "Stopp."  # misheard under echo during barge-in ("čtof"): a stop was meant
        if is_stop_command(text) and (self.pending_text or self.provisional is not None):
            # "Nein, stopp." after an open or provisional utterance: what came before is void, only the stop counts
            if self.provisional is not None:
                self._retract_provisional()
            self.pending_text = ""
            self.turn_frames = []
            self._commit(text, tr.lang if tr else self.lang_hint, t_start, t_end, p, "final", "stop command", turn_ms)
            return
        if self.provisional is not None:
            self._retract_provisional()
        full = (self.pending_text + " " + text).strip()
        lang = tr.lang if tr else self.lang_hint
        if tr_full is not None and _WORD.search(tr_full.text):
            full, lang = tr_full.text.strip(), tr_full.lang
        if forced:
            verdict, wait = "done", 0.0
        else:
            verdict, wait = decide(p, full, self.cfg.rules, self.lang_hint)
        start = self.pending_t_start if self.pending_text else t_start
        # On barge-in and for stop commands it is final at once: the voice is already stopped or is meant to be
        if verdict == "done" or (verdict == "likely" and (self.barge or is_stop_command(full))):
            self._commit(full, lang, start, t_end, p, "final", "too long" if forced else f"done (p={p:.2f})", turn_ms)
        elif verdict == "likely":
            self._commit(full, lang, start, t_end, p, "provisional", f"sounds done (p={p:.2f})", turn_ms)
            self.confirm_deadline = t_end + wait
        else:
            self.pending_text, self.pending_lang = full, lang
            self.pending_t_start, self.pending_t_end = start, t_end
            self.pending_deadline = t_end + self.cfg.endpoint_frames * FRAME_S + wait
            self.on_event("partial", text=full, p=round(p, 2), wait_s=wait)

    def _commit(self, text: str, lang: str, t_start: float, t_end: float, p: float, status: str, why: str,
                turn_ms: float = 0.0) -> None:
        interrupted = None
        if self.barge:
            self.barge = self.barge_words = False
            spoken = self.barge_spoken or self.speaker.spoken_text()
            self.speaker.stop()
            interrupted = {"spoken": spoken}
        replaces, self.retracted_id = self.retracted_id, None
        self.pending_text, self.pending_deadline, self.pending_t_start = "", None, 0.0
        if status == "final":
            self.turn_frames = []
        utt = Utterance(next(self._ids), text, lang, t_start, t_end, time.monotonic(), p, status, why, replaces,
                        interrupted, stt_ms=getattr(self.asr, "last_ms", 0.0), turn_ms=turn_ms)
        if status == "provisional":
            self.provisional = utt
        self.lang_hint = lang
        try:
            self.on_utterance(utt)
        except Exception as exc:
            self.on_event("error", text=f"Passing on utterance: {type(exc).__name__}: {exc}")
