"""Treiber für Messläufe: startet die Engine im Einspeise-Modus und spricht über ihren Socket mit ihr.

Gemeinsame Grundlage für ``selbsttest.py`` (lokale Kette ohne Claude) und ``bench_claude.py`` (mit Claude Code).
"""
from __future__ import annotations

import http.client
import json
import os
import queue
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / "engine"
PY = Path.home() / ".claude" / "argus-voice" / "venv" / "bin" / "python"


class UnixHTTP(http.client.HTTPConnection):
    def __init__(self, path: str):
        super().__init__("engine", timeout=15)
        self.path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect(self.path)


def call(sock: str, path: str, body: dict | None = None) -> dict:
    c = UnixHTTP(sock)
    raw = json.dumps(body or {}).encode()
    c.request("POST", path, body=raw, headers={"content-type": "application/json", "content-length": str(len(raw))})
    data = json.loads(c.getresponse().read() or b"{}")
    c.close()
    return data


class Engine:
    def __init__(self, *flags: str, log_path: Path | None = None):
        self.sock = os.path.join(tempfile.mkdtemp(prefix="argus-voice-"), "engine.sock")
        cmd = [str(PY), "-m", "argus_voice", "serve", "--socket", self.sock, "--inject", *flags]
        log_path = log_path or (Path(os.environ["ARGUS_VOICE_ENGINE_LOG"]) if os.environ.get("ARGUS_VOICE_ENGINE_LOG") else None)
        err = open(log_path, "a") if log_path else subprocess.DEVNULL
        self.proc = subprocess.Popen(cmd, cwd=ENGINE, stdout=subprocess.PIPE, stderr=err, text=True, bufsize=1,
                                     env={**os.environ, "PYTHONPATH": str(ENGINE)})
        self.q: "queue.Queue[dict]" = queue.Queue()
        self.events: list[dict] = []
        threading.Thread(target=self._read, daemon=True).start()
        ready = self.wait("ready", 240)
        if ready is None:
            raise RuntimeError("Engine nicht bereit")
        self.ready = ready
        self.turn = 0

    def _read(self) -> None:
        for line in self.proc.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            ev["_t"] = time.monotonic()
            if ev["type"] != "level":
                self.q.put(ev)
                self.events.append(ev)

    def wait(self, event_type: str, timeout: float = 30.0, **match) -> dict | None:
        end = time.time() + timeout
        while time.time() < end:
            try:
                ev = self.q.get(timeout=0.05)
            except queue.Empty:
                continue
            if ev["type"] == event_type and all(ev.get(k) == v for k, v in match.items()):
                return ev
        return None

    def drain(self) -> list[dict]:
        out = []
        while True:
            try:
                out.append(self.q.get_nowait())
            except queue.Empty:
                return out

    def idle(self, timeout: float = 30.0) -> None:
        end = time.time() + timeout
        while time.time() < end and not call(self.sock, "/idle").get("idle"):
            time.sleep(0.05)

    def inject(self, path: Path) -> None:
        call(self.sock, "/inject", {"path": str(path)})

    def reply(self, text: str, utterance: int | None = None, chunk_words: int = 3, delay: float = 0.0) -> str:
        """Simuliert eine Antwort von Claude: Textstücke wie aus turn.step."""
        self.turn += 1
        turn = f"sim{self.turn}"
        call(self.sock, "/turn/start", {"turn": turn, "utterance": utterance})
        if delay:
            time.sleep(delay)
        words = text.split(" ")
        for k in range(0, len(words), chunk_words):
            call(self.sock, "/text", {"turn": turn, "text": " ".join(words[k:k + chunk_words]) + " "})
            time.sleep(0.02)
        call(self.sock, "/turn/end", {"turn": turn, "reason": "answer"})
        return turn

    def close(self) -> None:
        try:
            call(self.sock, "/shutdown")
        except OSError:
            pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()


if __name__ == "__main__":  # Rauchtest
    clips = Path.home() / ".claude" / "argus-voice" / "testsaetze"
    eng = Engine(*sys.argv[1:], "--mute-output", "--no-greeting", log_path=Path("/tmp/argus-voice-engine.log"))
    print("ready:", {k: v for k, v in eng.ready.items() if k != "_t"})
    for lang, name, answer in (("de", "real", "In Tokio ist es gerade kurz nach drei Uhr morgens. Brauchst du sonst noch etwas?"),
                               ("en", "real", "In Tokyo it is just after three in the morning. Anything else you need?")):
        eng.idle(20)
        eng.drain()
        t_inj = time.monotonic()
        eng.inject(clips / f"{lang}_{name}.wav")
        u = eng.wait("utterance", 20)
        print(lang, "utterance:", {k: u.get(k) for k in ("text", "lang", "status", "decision_ms", "stt_ms", "p", "why", "ack")} if u else None)
        if not u:
            continue
        if u.get("status") == "provisional":
            c = eng.wait("utterance_confirmed", 5, id=u["id"])
            print("   confirmed after", c and c.get("confirm_ms"), "ms")
        turn = eng.reply(answer, utterance=u["id"], delay=0.8)
        a = eng.wait("reply_audio_start", 20, reply=turn)
        print("   reply_audio_start:", a and a.get("latency_ms"), "ms after speech end")
        m = eng.wait("metrics", 30)
        if m:
            print("   metrics:", {k: v for k, v in m.items() if k.endswith("_ms")})
    eng.close()
