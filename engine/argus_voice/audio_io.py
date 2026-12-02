"""Audio-Ein- und -Ausgabe: Mikrofon, Lautsprecher, Echounterdrückung, Einspeisen für Messläufe.

Zwei getrennte Streams (48 kHz, 10-ms-Blöcke): Ein gemeinsamer Duplex-Stream über verschiedene Geräte (etwa
Webcam-Mikrofon und Kopfhörer) puffert auf macOS rund 700 ms. Jeder Mikrofonblock läuft zusammen mit dem gerade
abgespielten Signal durch die WebRTC-Echounterdrückung (AEC3 über livekit), damit die eigene Stimme aus dem
Lautsprecher nicht als Nutzersprache gilt. Danach wird auf 16 kHz heruntergerechnet und in 32-ms-Rahmen an das
Zuhören gegeben.

Wiedergabe: Jede Tonsitzung hat eine Marke (``begin_response``). Ton mit veralteter Marke wird verworfen, so dass
nach einem Abbruch nichts Altes mehr herauskommt. ``pause`` verstummt sofort (10 ms Ausblenden, kein Knacken),
``resume`` blendet wieder ein, ``flush`` verwirft alles.

Messläufe (``inject=True``): Statt des Mikrofons wird Audio eingespeist, im Takt des echten Lautsprecher-Streams,
damit Zeitmessungen stimmen. ``echo_sim`` simuliert dabei den Weg Lautsprecher → Mikrofon (Verstärkung, Verzögerung).
"""
from __future__ import annotations

import collections
import queue
import re
import threading
import time
from typing import Callable

import numpy as np
import sounddevice as sd
import soxr

RATE = 48000
BLOCK = 480  # 10 ms
FRAME16 = 512  # 32 ms bei 16 kHz


def list_devices() -> str:
    lines = []
    default_in, default_out = sd.default.device
    for i, d in enumerate(sd.query_devices()):
        kinds = []
        if d["max_input_channels"] > 0:
            kinds.append("Eingang" + (" (Standard)" if i == default_in else ""))
        if d["max_output_channels"] > 0:
            kinds.append("Ausgang" + (" (Standard)" if i == default_out else ""))
        lines.append(f"{i:3d}  {d['name']:<48s} {', '.join(kinds)}")
    return "\n".join(lines)


def find_device(name: str | int | None, kind: str) -> int | None:
    """Gerät nach Nummer oder Namensteil; ``None`` = Systemstandard."""
    if name is None or name == "":
        return None
    key = "max_input_channels" if kind == "input" else "max_output_channels"
    if isinstance(name, int) or str(name).isdigit():
        return int(name)
    for i, d in enumerate(sd.query_devices()):
        if str(name).lower() in d["name"].lower() and d[key] > 0:
            return i
    raise ValueError(f"Kein {'Eingabe' if kind == 'input' else 'Ausgabe'}gerät mit „{name}“ gefunden.")


def looks_like_headphones(name: str) -> bool:
    """Kopfhörer brauchen keine Echounterdrückung (sie würde dort nur die eigene Stimme dämpfen)."""
    return bool(re.search(r"headphone|headset|kopfh|airpods|earbud|ohrh|buds|earphone|beats|bose|sony wh|wf-",
                          name, re.I))


def _default_output_id() -> int | None:
    """Kennung des aktuellen macOS-Standardausgangs (CoreAudio, ohne PortAudio: dessen Geräteliste veraltet)."""
    try:
        import ctypes
        import ctypes.util

        ca = _default_output_id.__dict__.get("ca")
        if ca is None:
            ca = _default_output_id.ca = ctypes.CDLL(ctypes.util.find_library("CoreAudio"))

        class Addr(ctypes.Structure):
            _fields_ = [("sel", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("elem", ctypes.c_uint32)]

        def fourcc(s: str) -> int:
            return int.from_bytes(s.encode(), "big")

        addr = Addr(fourcc("dOut"), fourcc("glob"), 0)
        dev = ctypes.c_uint32(0)
        size = ctypes.c_uint32(4)
        err = ca.AudioObjectGetPropertyData(ctypes.c_uint32(1), ctypes.byref(addr), 0, None, ctypes.byref(size),
                                            ctypes.byref(dev))
        return int(dev.value) if err == 0 else None
    except Exception:
        return None


def _has_signal(index: int) -> bool:
    try:
        x = sd.rec(int(0.25 * RATE), samplerate=RATE, channels=1, dtype="int16", device=index)
        sd.wait()
        return bool(np.any(x != 0))
    except Exception:
        return False


def pick_devices(input_name=None, output_name=None) -> tuple[int | None, int | None, list[str]]:
    """Ein- und Ausgabegerät. Ohne Angabe gelten die Systemstandards.

    Sonderfall Bluetooth-Headset als Mikrofon: macOS schaltet die Kopfhörer dann in den Telefonmodus (dumpf,
    verzögert). Liefert ein anderes Mikrofon (eingebaut, Webcam) Signal, wird deshalb dieses genommen.
    """
    notes: list[str] = []
    devices = sd.query_devices()
    in_idx = find_device(input_name, "input")
    out_idx = find_device(output_name, "output")
    if in_idx is None:
        in_idx = sd.default.device[0]
        if in_idx is not None and in_idx >= 0 and devices[in_idx]["default_samplerate"] <= 24000:
            cands = [i for i, d in enumerate(devices)
                     if d["max_input_channels"] > 0 and i != in_idx and d["default_samplerate"] >= 44100]
            cands.sort(key=lambda i: 0 if "MacBook" in devices[i]["name"] else 1)
            for cand in cands:
                if _has_signal(cand):
                    notes.append(f"Mikrofon „{devices[cand]['name']}“ statt „{devices[in_idx]['name']}“, damit die "
                                 "Bluetooth-Kopfhörer nicht in den dumpfen Telefonmodus schalten (ändern: Einstellung input).")
                    in_idx = cand
                    break
    if out_idx is None:
        out_idx = sd.default.device[1]
    return in_idx, out_idx, notes


class AudioIO:
    def __init__(self, on_frame: Callable[[np.ndarray, float], None], input_device: int | None = None,
                 output_device: int | None = None, aec: bool = True, inject: bool = False,
                 echo_sim: tuple[float, float] | None = None, mute_output: bool = False, effect: float = 0.0):
        self.on_frame = on_frame
        self.fx = None
        if effect and effect > 0:
            from .effekt import KiEffekt

            self.fx = KiEffekt(RATE, effect)  # Klangeffekt "Computerstimme" (Stereo), Stärke 0 bis 2
        self.input_device = input_device
        self.output_device = output_device
        # Kein Ausgang gewählt: dem macOS-Standard folgen, auch wenn er während des Laufs wechselt
        self.follow_default_output = output_device is None or output_device == sd.default.device[1]
        self.on_device_change: Callable[[str, bool], None] | None = None  # (Gerätename, Kopfhörer?)
        self.aec_auto = True  # Echounterdrückung je nach Gerät (aus bei Kopfhörern); False: fest wie beim Start
        self._dev_lock = threading.Lock()
        self.inject_mode = inject
        self.echo_sim = echo_sim
        self.mute_output = mute_output
        self.in_latency = 0.0
        self.out_latency = 0.0
        self.underflows = 0
        self.out_level = 0.0
        self.mic_level = 0.0
        self.mic_dead = False
        self.pause_time = 0.0

        self._pb: collections.deque = collections.deque()  # [pcm int16, Position]
        self._pb_lock = threading.Lock()
        self._buffered = 0
        self._paused = False
        self._fade_out = False
        self._fade_in = False
        self._ramp_down = np.linspace(1.0, 0.0, BLOCK, dtype=np.float32)
        self._ramp_up = np.linspace(0.0, 1.0, BLOCK, dtype=np.float32)
        self._resp_played = 0
        self._first_out_t: float | None = None
        self._last_out_t = 0.0
        self._token = 0
        self._resamplers: dict[int, soxr.ResampleStream] = {}

        self._q: queue.SimpleQueue = queue.SimpleQueue()
        self._inj: collections.deque = collections.deque()
        self._inj_lock = threading.Lock()
        self.inject_start_t: float | None = None
        self.inject_end_t: float | None = None
        self._echo_hist = np.zeros(RATE // 2, dtype=np.float32)
        self._last_ref = np.zeros(BLOCK, dtype=np.int16)

        self.apm = None
        if aec:
            from livekit import rtc

            self._rtc = rtc
            self.apm = rtc.AudioProcessingModule(echo_cancellation=True, noise_suppression=True,
                                                 high_pass_filter=True, auto_gain_control=False)
        self._running = False
        self.stream = None
        self.in_stream = None
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------------------------------ Start/Stopp
    def start(self) -> None:
        self._running = True
        self._open_streams()
        self._thread = threading.Thread(target=self._proc, name="audio", daemon=True)
        self._thread.start()
        self._start_streams()
        if self.follow_default_output and not self.inject_mode:
            threading.Thread(target=self._watch_output, name="audio-device", daemon=True).start()

    def _open_streams(self) -> None:
        if self.inject_mode:
            self.stream = sd.OutputStream(samplerate=RATE, blocksize=BLOCK, dtype="int16", channels=1,
                                          device=self.output_device, callback=self._cb_out_inject, latency="low")
        else:
            self.in_stream = sd.InputStream(samplerate=RATE, blocksize=BLOCK, dtype="int16", channels=1,
                                            device=self.input_device, callback=self._cb_in, latency="low")
            self.stream = sd.OutputStream(samplerate=RATE, blocksize=BLOCK, dtype="int16",
                                          channels=2 if self.fx is not None else 1,
                                          device=self.output_device, callback=self._cb_out, latency="low")
            self.in_latency = float(self.in_stream.latency)
        self.out_latency = float(self.stream.latency)
        if self.apm is not None:
            try:
                self.apm.set_stream_delay_ms(int((self.in_latency + self.out_latency) * 1000))
            except Exception:
                pass

    def _start_streams(self) -> None:
        self.stream.start()
        if self.in_stream is not None:
            self.in_stream.start()

    def _close_streams(self) -> None:
        for s in (self.in_stream, self.stream):
            if s is not None:
                try:
                    s.abort()
                    s.close()
                except Exception:
                    pass
        self.in_stream = self.stream = None

    def _watch_output(self) -> None:
        """Wechselt der macOS-Standardausgang (Kopfhörer an/aus), zieht die Wiedergabe mit um."""
        current = _default_output_id()
        while self._running:
            time.sleep(1.0)
            now = _default_output_id()
            if now is None or now == current:
                continue
            current = now
            time.sleep(0.5)  # macOS braucht einen Moment, bis das neue Gerät bereit ist
            try:
                self._switch_output()
            except Exception as exc:
                import sys

                print(f"[audio] Gerätewechsel fehlgeschlagen: {exc}", file=sys.stderr)

    def _switch_output(self) -> None:
        with self._dev_lock:
            if not self._running:
                return
            in_name = sd.query_devices(self.input_device)["name"] if self.input_device is not None else None
            self._close_streams()
            # PortAudio kennt neue Geräte und den neuen Standard erst nach einem Neustart
            sd._terminate()
            sd._initialize()
            self.output_device = sd.default.device[1]
            name = sd.query_devices(self.output_device)["name"]
            headphones = looks_like_headphones(name)
            if self.aec_auto:  # Lautsprecher brauchen die Echounterdrückung, Kopfhörer nicht
                if headphones:
                    self.apm = None
                elif self.apm is None:
                    from livekit import rtc

                    self._rtc = rtc
                    self.apm = rtc.AudioProcessingModule(echo_cancellation=True, noise_suppression=True,
                                                         high_pass_filter=True, auto_gain_control=False)
            self.input_device = None
            if in_name:
                try:
                    self.input_device = find_device(in_name, "input")
                except ValueError:
                    self.input_device = sd.default.device[0]  # altes Mikrofon ist weg: Systemstandard
            self._open_streams()
            self._start_streams()
        if self.on_device_change is not None:
            self.on_device_change(name, headphones)

    def stop(self) -> None:
        self._running = False
        with self._dev_lock:
            self._close_streams()

    # ------------------------------------------------------------------------------------------ Wiedergabe
    def begin_response(self) -> int:
        """Neue Tonsitzung; liefert ihre Marke. Ton mit älterer Marke wird verworfen."""
        with self._pb_lock:
            self._pb.clear()
            self._buffered = 0
            # _paused bleibt: hat der Mensch gerade dazwischengeredet, darf eine neue Sitzung nicht einfach loslegen
            self._fade_out = False
            self._fade_in = False
            self._resp_played = 0
            self._first_out_t = None
            self._token += 1
            self._resamplers = {}
            return self._token

    @property
    def token(self) -> int:
        return self._token

    def play(self, chunk: np.ndarray, rate: int, token: int | None = None) -> None:
        """Hängt Ton (float32, mono, Abtastrate ``rate``) an die Wiedergabe der Sitzung ``token`` an."""
        if token is not None and token != self._token:
            return
        if rate != RATE:
            rs = self._resamplers.get(rate)
            if rs is None:
                rs = self._resamplers[rate] = soxr.ResampleStream(rate, RATE, 1, dtype="float32", quality="HQ")
            x = rs.resample_chunk(np.asarray(chunk, dtype=np.float32))
        else:
            x = np.asarray(chunk, dtype=np.float32)
        if len(x) == 0:
            return
        pcm = (np.clip(x, -1.0, 1.0) * 32767.0).astype(np.int16)
        with self._pb_lock:
            if token is not None and token != self._token:
                return
            self._pb.append([pcm, 0])
            self._buffered += len(pcm)

    def pause(self) -> None:
        """Sofort verstummen (10 ms Ausblenden); der Rest bleibt für ``resume`` erhalten."""
        with self._pb_lock:
            if not self._paused:
                self._paused = True
                self._fade_out = self._buffered > 0
                self.pause_time = time.monotonic()

    def resume(self) -> None:
        with self._pb_lock:
            if self._paused:
                self._paused = False
                self._fade_in = True

    def flush(self) -> None:
        """Alles Abzuspielende verwerfen; danach beginnt eine neue Sitzung."""
        with self._pb_lock:
            self._pb.clear()
            self._buffered = 0
            self._paused = False
            self._fade_out = False
            self._token += 1
            self._resamplers = {}

    @property
    def buffered_seconds(self) -> float:
        return self._buffered / RATE

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def audible(self) -> bool:
        """True, solange Ton aus dem Lautsprecher kommt (mit 150 ms Nachlauf für den Raumhall)."""
        return (self._buffered > 0 and not self._paused) or (time.monotonic() - self._last_out_t) < 0.15

    @property
    def first_out_time(self) -> float | None:
        return self._first_out_t

    @property
    def response_played_seconds(self) -> float:
        return self._resp_played / RATE

    def _pull(self, frames: int) -> np.ndarray:
        out = np.zeros(frames, dtype=np.int16)
        with self._pb_lock:
            if self._paused and not self._fade_out:
                return out
            n = 0
            while n < frames and self._pb:
                item = self._pb[0]
                arr, pos = item
                take = min(frames - n, len(arr) - pos)
                out[n:n + take] = arr[pos:pos + take]
                n += take
                if pos + take >= len(arr):
                    self._pb.popleft()
                else:
                    item[1] = pos + take
            if n:
                if self._fade_out:
                    out = (out.astype(np.float32) * self._ramp_down[:frames]).astype(np.int16)
                    self._fade_out = False
                elif self._fade_in:
                    out = (out.astype(np.float32) * self._ramp_up[:frames]).astype(np.int16)
                    self._fade_in = False
                self._buffered -= n
                self._resp_played += n
                now = time.monotonic()
                if self._first_out_t is None:
                    self._first_out_t = now
                self._last_out_t = now
        return out

    # ------------------------------------------------------------------------------------------ Einspeisen
    def inject(self, audio16k: np.ndarray) -> None:
        """Spielt eine Äußerung so ein, als käme sie in Echtzeit vom Mikrofon."""
        pcm = (np.clip(soxr.resample(audio16k.astype(np.float32), 16000, RATE), -1, 1) * 32767).astype(np.int16)
        with self._inj_lock:
            self.inject_start_t = None
            self.inject_end_t = None
            self._inj.append([pcm, 0])

    @property
    def injecting(self) -> bool:
        return bool(self._inj)

    def _pull_inject(self, frames: int, now: float) -> np.ndarray:
        mic = np.zeros(frames, dtype=np.int16)
        with self._inj_lock:
            n = 0
            while n < frames and self._inj:
                item = self._inj[0]
                arr, pos = item
                if pos == 0 and self.inject_start_t is None:
                    self.inject_start_t = now
                take = min(frames - n, len(arr) - pos)
                mic[n:n + take] = arr[pos:pos + take]
                n += take
                if pos + take >= len(arr):
                    self._inj.popleft()
                    if not self._inj:
                        self.inject_end_t = now + n / RATE
                else:
                    item[1] = pos + take
        return mic

    # ------------------------------------------------------------------------------------------ Callbacks
    def _write_out(self, outdata, out: np.ndarray) -> np.ndarray:
        """Schreibt den Block auf die Lautsprecher und gibt zurück, was (als Mono) zu hören ist."""
        if len(out):
            self.out_level = min(1.0, float(np.sqrt(np.mean(np.square(out.astype(np.float32) / 32768.0)))) * 6.0)
        heard = out
        if self.fx is not None and outdata.shape[1] > 1:
            stereo = np.clip(self.fx.process(out.astype(np.float32) / 32768.0), -1.0, 1.0)
            pcm = (stereo * 32767.0).astype(np.int16)
            heard = ((pcm[:, 0].astype(np.int32) + pcm[:, 1]) // 2).astype(np.int16)  # Referenz für die Echounterdrückung
            if not self.mute_output:
                outdata[:, :2] = pcm
                return heard
        if self.mute_output:
            outdata.fill(0)
        else:
            outdata[:, 0] = out
            if outdata.shape[1] > 1:
                outdata[:, 1] = out
        return heard

    def _cb_in(self, indata, frames, time_info, status) -> None:
        self._q.put(("in", time.monotonic(), indata[:, 0].copy()))

    def _cb_out(self, outdata, frames, time_info, status) -> None:
        if status and status.output_underflow:
            self.underflows += 1
        out = self._pull(frames)
        heard = self._write_out(outdata, out)
        self._q.put(("out", time.monotonic(), heard))

    def _cb_out_inject(self, outdata, frames, time_info, status) -> None:
        now = time.monotonic()
        if status and status.output_underflow:
            self.underflows += 1
        out = self._pull(frames)
        self._write_out(outdata, out)
        self._q.put(("out", now, out))
        self._q.put(("in", now, self._pull_inject(frames, now)))

    # ------------------------------------------------------------------------------------------ Verarbeitung
    def _simulate_echo(self, mic: np.ndarray, ref: np.ndarray) -> np.ndarray:
        gain, delay = self.echo_sim
        d1 = int(delay * RATE)
        d2 = d1 + int(0.023 * RATE)  # eine Raumreflexion
        self._echo_hist = np.concatenate([self._echo_hist[len(ref):], ref.astype(np.float32)])
        n, h = len(ref), self._echo_hist
        echo = gain * h[len(h) - n - d1: len(h) - d1] + 0.35 * gain * h[len(h) - n - d2: len(h) - d2]
        return np.clip(mic.astype(np.float32) + echo, -32768, 32767).astype(np.int16)

    def _proc(self) -> None:
        down = soxr.ResampleStream(RATE, 16000, 1, dtype="float32", quality="HQ")
        fifo = np.zeros(0, dtype=np.float32)
        nonzero_t = time.monotonic()
        while self._running:
            try:
                kind, t, block = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            if kind == "out":  # gerade abgespielt: Referenz für die Echounterdrückung
                self._last_ref = block
                if self.apm is not None and len(block) == BLOCK:
                    try:
                        self.apm.process_reverse_stream(self._rtc.AudioFrame(block.tobytes(), RATE, 1, BLOCK))
                    except Exception:
                        pass
                continue
            mic = block
            if not self.inject_mode:
                if np.any(mic):
                    nonzero_t = t
                    self.mic_dead = False
                elif t - nonzero_t > 3.0:
                    self.mic_dead = True
            if self.echo_sim is not None and len(self._last_ref) == len(mic):
                mic = self._simulate_echo(mic, self._last_ref)
            if self.apm is not None and len(mic) == BLOCK:
                try:
                    frame = self._rtc.AudioFrame(mic.tobytes(), RATE, 1, BLOCK)
                    self.apm.process_stream(frame)
                    mic = np.frombuffer(frame.data, dtype=np.int16).copy()
                except Exception:
                    pass
            x = mic.astype(np.float32) / 32768.0
            self.mic_level = 0.8 * self.mic_level + 0.2 * min(1.0, float(np.sqrt(np.mean(x * x))) * 10.0)
            fifo = np.concatenate([fifo, down.resample_chunk(x)])
            while len(fifo) >= FRAME16:
                frame16, fifo = fifo[:FRAME16], fifo[FRAME16:]
                try:
                    self.on_frame(frame16, t - self.in_latency - len(fifo) / 16000.0)
                except Exception as exc:  # die Audio-Verarbeitung darf nie sterben
                    import sys
                    import traceback

                    print(f"[audio] Fehler in der Rahmenverarbeitung: {exc}", file=sys.stderr)
                    traceback.print_exc()
