"""Zuhören: Sprache erkennen, Satzende erkennen, Reinreden erkennen, vorläufig einreichen und bestätigen.

Ablauf einer Äußerung
  1. Silero VAD meldet Sprache: 4 Rahmen (128 ms) am Stück eröffnen eine Äußerung, solange die Stimme spricht
     genügen 2 der letzten 4 (schnelles Reinreden). Was davor lag, kommt als Vorlauf (384 ms) mit.
  2. Beim ersten stillen Rahmen startet Parakeet schon die Erkennung (spekulativ, meist fertig, bevor das Satzende
     entschieden ist).
  3. Nach 128 ms Stille urteilt Smart Turn am Klang, ``turn.decide`` mit dem Wortlaut:
       done   -> Äußerung endgültig (``on_utterance(final)``)
       likely -> Äußerung *vorläufig* (``on_utterance(provisional)``): Claude fängt schon an. Nach ``confirm_pause``
                 Stille kommt ``on_confirm``; spricht der Nutzer vorher weiter, ``on_retract`` und weiter zuhören.
       wait   -> weiter zuhören, nach Ablauf der Wartezeit ohne Sprache wird endgültig eingereicht.
  4. Spricht der Mensch, während die Stimme spricht, verstummt sie sofort (``pause``). Erst wenn Wörter erkannt
     sind, die nicht das eigene Echo sind, gilt sie als unterbrochen; sonst spricht sie weiter (``resume``).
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
_WORD = re.compile(r"[A-Za-zÄÖÜäöüß]{2,}|\d+")  # Zahlen zählen als Wörter („Fünf.“ erkennt Parakeet als „5.“)


@dataclass
class ListenConfig:
    vad_on: float = 0.5
    vad_barge: float = 0.4  # solange die Stimme spricht: AEC dämpft im Gegensprechen auch die Stimme des Menschen
    vad_off: float = 0.35
    start_frames: int = 4  # 128 ms Sprache am Stück eröffnen eine Äußerung
    barge_frames: int = 2  # während die Stimme spricht: 2 der letzten 4 Rahmen
    endpoint_frames: int = 4  # 128 ms Stille: Satzende prüfen
    max_utterance_s: float = 25.0
    partial_every: int = 19  # alle ~0,6 s Sprache eine Teil-Erkennung für die Anzeige
    echo_check: bool = True  # eigenes Echo von einem Einwurf unterscheiden (über Kopfhörer aus)
    rules: TurnRules = field(default_factory=TurnRules)


@dataclass
class Utterance:
    id: int
    text: str
    lang: str
    t_start: float
    t_end: float  # letzter Sprach-Rahmen
    t_commit: float
    p_complete: float
    status: str  # 'final' | 'provisional'
    why: str
    replaces: int | None = None  # Id einer zurückgezogenen vorläufigen Äußerung, die diese vervollständigt
    interrupted: dict | None = None  # {"spoken": …}, wenn die Stimme dabei unterbrochen wurde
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
        # Angefangenes, das auf Fortsetzung wartet
        self.pending_text = ""
        self.pending_lang = lang_hint
        self.pending_t_start = 0.0
        self.pending_t_end = 0.0
        self.pending_deadline: float | None = None
        # vorläufig eingereicht, wartet auf Bestätigung
        self.provisional: Utterance | None = None
        self.confirm_deadline: float | None = None
        self.retracted_id: int | None = None
        # Reinreden
        self.barge = False
        self.barge_words = False  # dieses Reinreden hat schon echte Wörter gebracht: Geräusche lassen nicht weitersprechen
        self.barge_spoken = ""
        self.forced = False  # sehr lange Äußerung: Ende schon erzwungen
        self.false_starts = 0

    # ------------------------------------------------------------------------------------------ Steuerung
    def set_muted(self, muted: bool) -> None:
        with self.lock:
            self.muted = muted
            if muted:
                self.epoch += 1  # laufende Prüfungen verwerfen
                self._reset_segment()
                self.pending_text, self.pending_deadline, self.retracted_id = "", None, None
                if self.barge:  # Reinreden ohne Ergebnis: die Stimme spricht weiter
                    self.barge = self.barge_words = False
                    self.speaker.audio.resume()
                if self.provisional is not None:  # der Mensch hat aufgehört zu reden: bestätigt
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
            self.on_event("error", text=f"Bestätigen: {type(exc).__name__}: {exc}")

    def _barge_now(self) -> None:
        """Die Stimme sofort anhalten, weil der Mensch spricht. Eine bloße Quittung oder ein Hinweis wird einfach
        verworfen: Darüber hinwegzureden heißt nicht, Claude zu unterbrechen."""
        kind = self.speaker.audible_kind()
        if kind is None or kind in CLIP_KINDS:  # nur Quittung, Begrüßung oder der Rest einer verworfenen Antwort
            self.speaker.drop_clips()
            return
        self.barge = True
        self.barge_words = False
        self.barge_spoken = self.speaker.spoken_text()
        self.speaker.audio.pause()  # sofort verstummen
        stop_ms = (self.speaker.audio.pause_time - self.t_speech_start + self.speaker.audio.out_latency) * 1000
        self.on_event("barge_pause", stop_ms=round(stop_ms))

    @property
    def busy(self) -> bool:
        """Jemand spricht oder eine Äußerung ist noch offen (Anzeige „hört zu“)."""
        return self.in_speech or bool(self.pending_text) or self.provisional is not None

    # ------------------------------------------------------------------------------------------ Rahmen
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
                    self._barge_now()  # Claude setzt ein, während der Mensch noch spricht: nicht darüber reden
            if p >= cfg.vad_off:
                if self.silence:
                    self.epoch += 1  # es wird weitergesprochen: laufende Prüfung verwerfen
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
                    # Aus mehreren Teilen zusammengesetzt (Denkpause, zurückgezogen): das Ganze in einem Durchgang
                    # neu erkennen. Mit mehr Kontext trifft Parakeet Wörter und Sprache besser als in kurzen Stücken.
                    multi = bool(self.pending_text) or self.provisional is not None
                    full_fut = (self.asr.submit(np.concatenate(self.turn_frames), stale=self._stale(epoch))
                                if multi and len(self.turn_frames) <= 940 else None)
                    self.pool.submit(self._evaluate, epoch, turn_audio, fut, self.t_speech_start, self.t_last_speech,
                                     False, full_fut)

    def _stale(self, epoch: int):
        """Für die Erkennung: Ist dieser Auftrag überholt (inzwischen weitergesprochen)? Dann wartet niemand darauf."""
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
                         "final", "Wartezeit abgelaufen")

    def _partial_done(self, fut) -> None:
        try:
            tr = fut.result()
        except Exception:
            return
        if tr and tr.text and self.in_speech:
            self.heard = (self.pending_text + " " + tr.text).strip()
            self.on_event("hearing", text=self.heard)

    def _force_endpoint(self) -> None:
        """Sehr lange Äußerung ohne Pause: jetzt abschließen (einmal, nicht bei jedem weiteren Rahmen)."""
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
        # Eine vorläufige Äußerung wird hier nur angehalten (keine Bestätigung, solange gesprochen wird). Zurückgezogen
        # wird sie erst, wenn wirklich Wörter kommen (_apply); ein Husten oder das eigene Echo kostet so nichts.
        self.confirm_deadline = None
        if not self.pending_text and self.provisional is None:
            self.pending_t_start = self.t_speech_start
        if self.speaker is not None and self.speaker.speaking and not self.barge:
            self._barge_now()
        self.on_event("speech_start")

    def _retract_provisional(self) -> None:
        """Weitergesprochen, bevor die vorläufige Äußerung bestätigt war: zurückziehen, ihr Text wird der Anfang."""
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
            self.on_event("error", text=f"Zurückziehen: {type(exc).__name__}: {exc}")

    # ------------------------------------------------------------------------------------------ Auswerten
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
            self.on_event("error", text=f"Satzende-Prüfung: {type(exc).__name__}: {exc}")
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
        """True, wenn das Gehörte fast wörtlich das zuletzt Gesagte der eigenen Stimme ist (Lautsprecher-Echo)."""
        if not self.cfg.echo_check or self.speaker is None:
            return False
        heard = [w.lower() for w in _WORD.findall(text)]
        if len(heard) < 3:
            return False
        own = [w.lower() for w in _WORD.findall(" ".join(self.speaker.recent_sentences()))]
        if not own:
            return False
        m = difflib.SequenceMatcher(None, heard, own, autojunk=False).find_longest_match(0, len(heard), 0, len(own))
        # Echo nur, wenn fast alles Gehörte wörtlich aus dem eigenen Text stammt: „Nein, nicht die Datei löschen“
        # auf „Soll ich die Datei löschen?“ ist eine Antwort, kein Echo.
        return m.size >= max(3, len(heard) - 1)

    def _apply(self, tr, p: float, t_start: float, t_end: float, turn_ms: float, forced: bool, tr_full=None) -> None:
        self._reset_segment()
        text = tr.text if tr else ""
        has_words = bool(_WORD.search(text))
        echo = has_words and self._looks_like_echo(text)
        if self.barge and not self.barge_words and (not has_words or echo):
            self.barge = False
            self.false_starts += 1
            self.speaker.audio.resume()  # Geräusch oder eigenes Echo: weitersprechen
            self.on_event("barge_resume", text=text, echo=has_words)
            if self.provisional is not None:
                self.confirm_deadline = time.monotonic() + 0.3
            elif self.pending_text:
                self.pending_deadline = time.monotonic() + self.cfg.rules.wait_unsure
            return
        if not has_words or echo:
            self.false_starts += 1
            self.on_event("noise", text=text)
            if self.provisional is not None:  # nur ein Laut in der Bestätigungspause: gleich bestätigen
                self.confirm_deadline = time.monotonic() + 0.3
            elif self.pending_text:
                # Ein wortloser Laut mitten in einer offenen Äußerung ist fast immer ein Füllwort („ähm“, „hm“), das
                # Parakeet nicht mitschreibt: Der Mensch denkt noch nach, also länger warten, nicht kürzer.
                self.pending_deadline = max(self.pending_deadline or 0.0,
                                            time.monotonic() + self.cfg.rules.wait_dangling)
            return
        if self.barge:
            self.barge_words = True
            if not is_stop_command(text) and sounds_like_stop(text):
                text = "Stopp."  # beim Reinreden unter Echo verhört („čtof“): gemeint war der Stopp
        if is_stop_command(text) and (self.pending_text or self.provisional is not None):
            # „Nein, stopp.“ nach einer offenen oder vorläufigen Äußerung: das Vorige gilt nicht, der Stopp allein zählt
            if self.provisional is not None:
                self._retract_provisional()
            self.pending_text = ""
            self.turn_frames = []
            self._commit(text, tr.lang if tr else self.lang_hint, t_start, t_end, p, "final", "Stopp", turn_ms)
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
        # Beim Reinreden und bei Stopp-Befehlen gilt sofort: die Stimme ist schon angehalten bzw. soll es sein
        if verdict == "done" or (verdict == "likely" and (self.barge or is_stop_command(full))):
            self._commit(full, lang, start, t_end, p, "final", "lang" if forced else f"fertig (p={p:.2f})", turn_ms)
        elif verdict == "likely":
            self._commit(full, lang, start, t_end, p, "provisional", f"klingt fertig (p={p:.2f})", turn_ms)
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
            self.on_event("error", text=f"Äußerung weitergeben: {type(exc).__name__}: {exc}")
