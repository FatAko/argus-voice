"""The engine: connects microphone, listening, recognition, voice and the connection to Claude Code.

Connection to the mod (TypeScript in Claude Code), protocol in ``docs/PROTOKOLL.md``:
- stdout: events as JSON lines, nothing else.
- Unix socket (HTTP POST, JSON): commands from the mod, strictly one after another.
- stderr: human-readable output for debugging.
The clock is ``time.monotonic()``; what leaves the engine is epoch milliseconds (``t_*``) or durations (``*_ms``).
"""
from __future__ import annotations

import json
import os
import signal
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import numpy as np

from .listen import ListenConfig, Listener, Utterance
from .speech import Clip, Speaker
from .turn import is_stop_command

PROTOCOL = 2
_MONO0, _WALL0 = time.monotonic(), time.time()


def wall_ms(mono: float | None) -> int | None:
    return None if mono is None else int((_WALL0 + (mono - _MONO0)) * 1000)


def log(msg: str) -> None:
    print(f"[argus-voice] {msg}", file=sys.stderr, flush=True)


class Events:
    """JSON lines on stdout (thread-safe)."""

    def __init__(self, stream=None, on_broken=None):
        self.stream = stream or sys.stdout
        self.lock = threading.Lock()
        self.on_broken = on_broken

    def emit(self, type_: str, **data) -> None:
        line = json.dumps({"type": type_, **data}, ensure_ascii=False, separators=(",", ":"), default=str)
        with self.lock:
            try:
                self.stream.write(line + "\n")
                self.stream.flush()
            except (BrokenPipeError, ValueError, OSError):
                if self.on_broken:
                    self.on_broken()


class Engine:
    def __init__(self, vad, turn_model, asr, voice, audio, events: Events, ack=None, listen_cfg: ListenConfig | None = None,
                 state_dir: Path | None = None, lang: str = "de", greeting: bool = True, ack_on_provisional_p: float = 0.3,
                 project: str | None = None):
        self.events = events
        self.project = project  # Claude Code's project folder: Parakeet recognizes its file names preferentially
        self._terms_t = 0.0
        self.audio = audio
        self.asr = asr
        self.voice = voice
        self.ack = ack
        self.state_dir = state_dir
        self.greeting = greeting
        self.ack_on_provisional_p = ack_on_provisional_p
        self.lock = threading.RLock()
        self.speaker = Speaker(audio, voice, on_event=self._on_speech_event, lang=lang, phrases=ack)
        self.listener = Listener(listen_cfg or ListenConfig(), vad, turn_model, asr, self.speaker,
                                 self._on_utterance, self._on_confirm, self._on_retract, self._on_listen_event,
                                 lang_hint=lang)
        audio.on_frame = self.listener.on_frame
        self.lang = lang
        self.busy_turn: str | None = None
        self.utterances: dict[int, Utterance] = {}
        self.confirmed: set[int] = set()
        self.retracted: set[int] = set()
        self.turn_utt: dict[str, int] = {}
        self.metrics: dict[str, dict] = {}
        self.first_sound: dict[int, float] = {}  # utterance -> first sound (acknowledgement, announcement or reply)
        self.ack_sound: dict[int, float] = {}  # utterance -> start of the acknowledgement
        self.ack_utt: dict[str, int] = {}  # reply id of the acknowledgement -> utterance
        self._state = ""
        self._stopped = threading.Event()
        self._warned_mic = False

    # ------------------------------------------------------------------------------------------ Start/stop
    def start(self) -> None:
        self.audio.start()
        threading.Thread(target=self._tick, name="state", daemon=True).start()
        threading.Thread(target=self._keep_warm, name="warm", daemon=True).start()

    def stop(self) -> None:
        self._stopped.set()
        try:
            self.speaker.stop()
        except Exception:
            pass
        self.audio.stop()

    # ------------------------------------------------------------------------------------------ State
    def _compute_state(self) -> str:
        if self.listener.muted and not self.speaker.speaking:
            return "muted"
        if self.listener.in_speech or self.listener.pending_text:
            return "listening"
        if self.speaker.speaking:
            return "speaking"
        if self.busy_turn or self.listener.provisional is not None:
            return "thinking"
        return "idle"

    def _tick(self) -> None:
        n = 0
        while not self._stopped.wait(0.05):
            st = self._compute_state()
            if st != self._state:
                self._state = st
                self.events.emit("state", state=st)
            n += 1
            if n % 4 == 0:
                mic = 0.0 if self.listener.muted else round(self.audio.mic_level, 2)
                out = round(self.audio.out_level if self.audio.audible else 0.0, 2)
                self.events.emit("level", **{"in": mic, "out": out})
            if self.audio.mic_dead and not self._warned_mic:
                self._warned_mic = True
                self.events.emit("notice", text="No signal from the microphone. Does the terminal have the microphone "
                                 "permission (System Settings › Privacy & Security › Microphone)?")
            if os.getppid() == 1:  # Claude Code is gone
                log("Parent process ended, stopping the engine.")
                os.kill(os.getpid(), signal.SIGTERM)
                return

    def _keep_warm(self) -> None:
        """Keeps the recognition warm on the GPU while nobody is speaking (otherwise macOS swaps it out)."""
        while not self._stopped.wait(8.0):
            if self.listener.in_speech or self.speaker.speaking:
                continue
            if time.monotonic() - getattr(self.asr, "last_t", 0.0) > 15.0:
                try:
                    self.asr.touch()
                except Exception:
                    return

    # ------------------------------------------------------------------------------------------ Listening
    def _on_listen_event(self, kind: str, **data) -> None:
        if kind == "speech_start":
            if time.monotonic() - getattr(self.asr, "last_t", 0.0) > 4.0:
                self.asr.touch()
            return
        if kind == "barge_pause" and self.audio.inject_mode and self.audio.inject_start_t is not None:
            data["since_inject_ms"] = round((self.audio.pause_time - self.audio.inject_start_t
                                             + self.audio.out_latency) * 1000)
        if kind in ("partial", "hearing", "barge_pause", "barge_resume", "noise", "error"):
            self.events.emit(kind, **data)

    def _on_utterance(self, utt: Utterance) -> None:
        with self.lock:
            self.utterances[utt.id] = utt
            for k in [k for k in self.utterances if k < utt.id - 50]:
                self.utterances.pop(k, None)
            self.lang = utt.lang
            self.speaker.lang = utt.lang
        stop = is_stop_command(utt.text)
        ack = None
        if not stop and self.ack is not None and (utt.status == "final" or utt.p_complete >= self.ack_on_provisional_p):
            ack = self.ack.choose(utt.text, utt.lang, busy=self.busy_turn is not None, interrupted=bool(utt.interrupted))
            if ack:
                self._play_ack(utt, ack)
        if stop:
            self.speaker.stop()
        self.events.emit(
            "utterance", id=utt.id, text=utt.text, lang=utt.lang, status=utt.status, replaces=utt.replaces, stop=stop,
            interrupted=utt.interrupted, ack=ack, busy_turn=self.busy_turn, t_start=wall_ms(utt.t_start),
            t_end=wall_ms(utt.t_end), t_commit=wall_ms(utt.t_commit), decision_ms=round((utt.t_commit - utt.t_end) * 1000),
            stt_ms=round(utt.stt_ms), turn_ms=round(utt.turn_ms), p=round(utt.p_complete, 2), why=utt.why)
        log(f"You ({utt.lang}, {utt.status}): {utt.text}   [{(utt.t_commit - utt.t_end) * 1000:.0f} ms, {utt.why}]")

    def _on_confirm(self, utt: Utterance) -> None:
        with self.lock:
            self.confirmed.add(utt.id)
            turns = [t for t, u in self.turn_utt.items() if u == utt.id]
            for turn in turns:
                self.speaker.release(turn)
        replies = [self.speaker.replies.get(t) for t in turns]  # one lookup each: another thread may prune replies
        turn_cancelled = any(r is not None and r.cancel.is_set() for r in replies)
        if (self.ack is not None and utt.p_complete < self.ack_on_provisional_p and utt.id not in self.first_sound
                and not is_stop_command(utt.text) and not turn_cancelled):
            ack = self.ack.choose(utt.text, utt.lang, busy=self.busy_turn is not None, interrupted=False)
            if ack:
                self._play_ack(utt, ack)
        self.events.emit("utterance_confirmed", id=utt.id, confirm_ms=round((time.monotonic() - utt.t_end) * 1000))

    def _on_retract(self, utt: Utterance) -> None:
        with self.lock:
            self.retracted.add(utt.id)
            turns = [t for t, u in self.turn_utt.items() if u == utt.id]
            for turn in turns:
                self.speaker.cancel(turn)
        for rid, uid in list(self.ack_utt.items()):  # an acknowledgement for the retracted utterance goes silent
            if uid == utt.id:
                self.speaker.cancel(rid)
        self.events.emit("utterance_retracted", id=utt.id)
        log(f"retracted: {utt.text}")

    def _play_ack(self, utt: Utterance, phrase: str) -> None:
        clip = self.ack.clip(phrase, utt.lang)
        if clip is None or not len(clip):
            return
        # Claude was faster (the text for the reply is already there): no acknowledgement any more
        for turn, u in list(self.turn_utt.items()):
            r = self.speaker.replies.get(turn)
            if u == utt.id and r is not None and r.t_first_sentence is not None:
                return
        reply = self.speaker.play_clip(Clip(phrase, clip, self.ack.rate(utt.lang)), kind="ack", t_ref=utt.t_end)
        self.ack_utt[reply.rid] = utt.id

    # ------------------------------------------------------------------------------------------ Speaking
    def _on_speech_event(self, kind: str, reply=None, **data) -> None:
        if kind == "reply_audio_start" and reply is not None:
            t_audio = self.speaker.first_audio_time(reply) or time.monotonic()
            latency = None
            if reply.t_ref is not None:
                latency = round((t_audio - reply.t_ref) * 1000)
            uid = self.ack_utt.get(reply.rid) if reply.kind == "ack" else self.turn_utt.get(reply.rid)
            if uid is not None:
                self.first_sound[uid] = min(self.first_sound.get(uid, t_audio), t_audio)
                if reply.kind == "ack":
                    self.ack_sound[uid] = t_audio
            self.events.emit("reply_audio_start", reply=reply.rid, kind=reply.kind, t_audio=wall_ms(t_audio),
                             latency_ms=latency)
        elif kind == "reply_text_done" and reply is not None:
            threading.Thread(target=self._reply_done, args=(reply,), daemon=True).start()
        elif kind == "error":
            self.events.emit("error", **data)

    def _reply_done(self, reply) -> None:
        while self.audio.audible and not reply.cancel.is_set():
            time.sleep(0.05)
        self.events.emit("reply_done", reply=reply.rid, kind=reply.kind, interrupted=reply.cancel.is_set(),
                         spoken=" ".join(reply.spoken_sentences)[:2000])
        m = self.metrics.pop(reply.rid, None)
        if m is not None:
            self._write_metrics(reply, m)

    def _write_metrics(self, reply, m: dict) -> None:
        utt = self.utterances.get(m.get("utterance") or -1)
        if utt is None:
            return
        def ms(a, b):
            return None if a is None or b is None else round((b - a) * 1000)
        row = {
            "time": time.strftime("%Y-%m-%d %H:%M:%S"), "turn": reply.rid, "user": utt.text, "lang": utt.lang,
            "status": utt.status, "reply": " ".join(reply.spoken_sentences)[:500],
            "end_to_decision_ms": ms(utt.t_end, utt.t_commit), "decision_to_turn_ms": ms(utt.t_commit, m.get("t_turn")),
            "turn_to_first_text_ms": ms(m.get("t_turn"), reply.t_first_text),
            "first_text_to_sentence_ms": ms(reply.t_first_text, reply.t_first_sentence),
            "sentence_to_sound_ms": ms(reply.t_first_sentence, reply.t_first_audible),
            "latency_ms": ms(utt.t_end, reply.t_first_audible),
            "first_sound_ms": ms(utt.t_end, self.first_sound.get(utt.id)),
            "ack_ms": ms(utt.t_end, self.ack_sound.get(utt.id)),
            "stt_ms": round(utt.stt_ms),
            "tools": m.get("tools", 0),
        }
        self.events.emit("metrics", **row)
        if self.state_dir:
            try:
                with open(self.state_dir / "rounds.jsonl", "a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            except OSError:
                pass
        if self.ack is not None and row["latency_ms"] is not None:
            self.ack.recent_latency = (self.ack.recent_latency + [row["latency_ms"] / 1000])[-5:]

    # ------------------------------------------------------------------------------------------ Commands
    def command(self, path: str, body: dict) -> dict:
        if path == "/turn/start":
            turn, uid = str(body["turn"]), body.get("utterance")
            with self.lock:
                self.busy_turn = turn
                held = False
                utt = self.utterances.get(uid) if uid is not None else None
                if uid is not None:
                    self.turn_utt[turn] = uid
                    held = utt is not None and utt.status == "provisional" and uid not in self.confirmed
                    if uid in self.retracted:
                        return {"ok": False, "retracted": True}
                reply = self.speaker.begin(turn, kind="turn", t_ref=utt.t_end if utt else None,
                                           lang=utt.lang if utt else self.lang, held=held)
                # a confirmation or retraction may have arrived between the check and creating the reply
                if held and uid in self.confirmed:
                    self.speaker.release(turn)
                if uid is not None and uid in self.retracted:
                    self.speaker.cancel(turn)
            self.metrics[turn] = {"utterance": uid, "t_turn": time.monotonic()}
            return {"ok": True, "held": held, "reply": reply.rid}
        if path == "/text":
            turn = str(body["turn"])
            self.speaker.feed(turn, str(body.get("text", "")))
            return {"ok": True}
        if path == "/flush":
            turn = str(body["turn"])
            self.speaker.flush(turn)
            if body.get("tool") and turn in self.metrics:  # the mod flushes before every tool call: count it
                self.metrics[turn]["tools"] = self.metrics[turn].get("tools", 0) + 1
            return {"ok": True}
        if path == "/turn/end":
            turn = str(body["turn"])
            self._refresh_terms()
            if body.get("reason") == "aborted":
                self.speaker.cancel(turn)
            self.speaker.end(turn)
            with self.lock:
                if self.busy_turn == turn:
                    self.busy_turn = None
            return {"ok": True}
        if path == "/say":
            self.speaker.say(str(body.get("text", "")), kind=str(body.get("kind", "say")), lang=body.get("lang"))
            return {"ok": True}
        if path == "/stop":
            spoken = self.speaker.stop()
            return {"ok": True, "spoken": spoken}
        if path == "/mute":
            self.listener.set_muted(bool(body.get("muted", True)))
            return {"ok": True}
        if path == "/status":
            return self.status()
        if path == "/inject" and self.audio.inject_mode:
            import soundfile as sf
            import soxr

            audio, sr = sf.read(str(body["path"]), dtype="float32", always_2d=True)
            audio = audio.mean(axis=1)
            self.audio.inject(soxr.resample(audio, sr, 16000) if sr != 16000 else audio)
            return {"ok": True}
        if path == "/idle":
            return {"idle": not (self.listener.busy or self.speaker.speaking or self.busy_turn or self.audio.injecting)}
        if path == "/shutdown":
            threading.Thread(target=lambda: (time.sleep(0.05), os.kill(os.getpid(), signal.SIGTERM)), daemon=True).start()
            return {"ok": True}
        return {"ok": False, "error": f"unknown: {path}"}

    def _refresh_terms(self) -> None:
        """After a turn there may be new files: read the names again (at most every 10 s)."""
        if not self.project or not getattr(self.asr, "beam", 0) or time.monotonic() - self._terms_t < 10.0:
            return
        self._terms_t = time.monotonic()
        try:
            from .vocab import project_terms

            self.asr.set_terms(project_terms(self.project))
        except Exception as exc:
            self.events.emit("log", text=f"Project terms: {type(exc).__name__}: {exc}")

    def status(self) -> dict:
        return {"state": self._state or self._compute_state(), "lang": self.lang, "voice": self.voice.name,
                "busy_turn": self.busy_turn, "false_starts": self.listener.false_starts,
                "underflows": self.audio.underflows, "out_latency_ms": round(self.audio.out_latency * 1000),
                "in_latency_ms": round(self.audio.in_latency * 1000)}


# ---------------------------------------------------------------------------------------------- Control socket
class _Handler(BaseHTTPRequestHandler):
    engine: Engine = None  # type: ignore[assignment]

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("content-length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            body = {}
        try:
            res = self.engine.command(self.path, body)
        except Exception as exc:
            res = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        data = json.dumps(res, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):  # quiet
        pass


class _UnixHTTPServer(socketserver.UnixStreamServer):
    def get_request(self):
        req, _ = super().get_request()
        return req, ("engine", 0)


def serve_socket(engine: Engine, path: str) -> _UnixHTTPServer:
    sock = Path(path)
    sock.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        sock.unlink()
    except FileNotFoundError:
        pass
    _Handler.engine = engine
    server = _UnixHTTPServer(str(sock), _Handler)
    os.chmod(sock, 0o600)
    threading.Thread(target=server.serve_forever, name="socket", daemon=True).start()
    return server


def as_float(x) -> np.ndarray:
    return np.asarray(x, dtype=np.float32)
