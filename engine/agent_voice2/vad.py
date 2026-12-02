"""Sprache oder Geräusch, Satz fertig oder nicht: Silero VAD v5 und Smart Turn v3.2 (beide ONNX, CPU).

- Silero VAD v5 (MIT) bewertet 32-ms-Rahmen (512 Abtastwerte bei 16 kHz): Wahrscheinlichkeit für Sprache.
- Smart Turn v3.2 (BSD-2, pipecat-ai) hört am Klang der letzten 8 s (Satzmelodie, Auslaut, Atem), ob eine
  Äußerung zu Ende ist. Es ist mehrsprachig trainiert, auch auf Deutsch und Englisch.

Die Merkmale für Smart Turn (Whisper-Log-Mel, 80 Bänder, 100 Rahmen je Sekunde) rechnet ``whisper_logmel`` mit
numpy nach, ohne ``transformers`` zu laden (spart rund 1,5 s Startzeit und 100 MB Speicher); das Ergebnis stimmt
mit ``WhisperFeatureExtractor`` überein (siehe Test).
"""
from __future__ import annotations

import threading
from functools import lru_cache
from pathlib import Path

import numpy as np
import onnxruntime as ort

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
SILERO_PATH = MODELS_DIR / "silero_vad.onnx"
SMART_TURN_PATH = MODELS_DIR / "smart-turn-v3.2-cpu.onnx"
RATE = 16000


def _session(path: Path, threads: int = 1) -> ort.InferenceSession:
    so = ort.SessionOptions()
    so.intra_op_num_threads = threads
    so.inter_op_num_threads = 1
    so.log_severity_level = 3
    return ort.InferenceSession(str(path), sess_options=so, providers=["CPUExecutionProvider"])


class SileroVAD:
    """Wahrscheinlichkeit für Sprache je 32-ms-Rahmen. Zustandsbehaftet: ein Objekt je Audiostrom."""

    FRAME = 512

    def __init__(self, path: Path = SILERO_PATH):
        self.sess = _session(path)
        self._sr = np.array(RATE, dtype=np.int64)
        self.reset()

    def reset(self) -> None:
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._ctx = np.zeros((1, 64), dtype=np.float32)

    def prob(self, frame: np.ndarray) -> float:
        x = np.concatenate([self._ctx, frame.reshape(1, -1).astype(np.float32)], axis=1)
        out, self._state = self.sess.run(None, {"input": x, "state": self._state, "sr": self._sr})
        self._ctx = x[:, -64:]
        return float(out[0][0])


# ------------------------------------------------------------------------------------------ Whisper-Merkmale
N_FFT, HOP, N_MELS = 400, 160, 80


@lru_cache(maxsize=1)
def _mel_filters() -> np.ndarray:
    """Mel-Filterbank wie in Whisper (librosa-kompatibel, Slaney-Skala, Slaney-Normierung): [80, 201]."""
    def hz_to_mel(f):
        f = np.asarray(f, dtype=np.float64)
        min_log_hz, min_log_mel, logstep = 1000.0, 15.0, np.log(6.4) / 27.0
        mel = 3.0 * f / 200.0
        return np.where(f >= min_log_hz, min_log_mel + np.log(np.maximum(f, 1e-10) / min_log_hz) / logstep, mel)

    def mel_to_hz(m):
        m = np.asarray(m, dtype=np.float64)
        min_log_hz, min_log_mel, logstep = 1000.0, 15.0, np.log(6.4) / 27.0
        f = 200.0 * m / 3.0
        return np.where(m >= min_log_mel, min_log_hz * np.exp(logstep * (m - min_log_mel)), f)

    fft_freqs = np.linspace(0, RATE / 2, N_FFT // 2 + 1)
    mel_pts = mel_to_hz(np.linspace(hz_to_mel(0.0), hz_to_mel(RATE / 2), N_MELS + 2))
    fdiff = np.diff(mel_pts)
    ramps = mel_pts[:, None] - fft_freqs[None, :]
    lower = -ramps[:-2] / fdiff[:-1, None]
    upper = ramps[2:] / fdiff[1:, None]
    weights = np.maximum(0, np.minimum(lower, upper))
    weights *= (2.0 / (mel_pts[2: N_MELS + 2] - mel_pts[:N_MELS]))[:, None]
    return weights.astype(np.float32)


def whisper_logmel(audio: np.ndarray, n_frames: int) -> np.ndarray:
    """Log-Mel-Merkmale wie ``WhisperFeatureExtractor`` (Hann-Fenster, zentriert, reflect): [80, n_frames]."""
    x = np.asarray(audio, dtype=np.float32)
    x = np.pad(x, (N_FFT // 2, N_FFT // 2), mode="reflect")
    window = np.hanning(N_FFT + 1)[:-1].astype(np.float32)  # periodisches Hann-Fenster
    n = 1 + (len(x) - N_FFT) // HOP
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(n)[:, None]
    frames = x[idx] * window
    spec = np.abs(np.fft.rfft(frames, n=N_FFT, axis=1)) ** 2  # [n, 201]
    mel = _mel_filters() @ spec[:-1].T  # Whisper verwirft den letzten Rahmen
    log = np.log10(np.maximum(mel, 1e-10))
    log = np.maximum(log, log.max() - 8.0)
    log = (log + 4.0) / 4.0
    out = np.zeros((N_MELS, n_frames), dtype=np.float32)
    k = min(n_frames, log.shape[1])
    out[:, :k] = log[:, :k]
    if k < n_frames:  # wie das Original: aufgefüllt wird mit dem Wert für Stille
        out[:, k:] = log.min() if log.size else -1.5
    return out


class SmartTurn:
    """Wahrscheinlichkeit, dass die Äußerung abgeschlossen ist (aus den letzten 8 s Audio)."""

    WINDOW = 8 * RATE

    def __init__(self, path: Path = SMART_TURN_PATH, threads: int = 2):
        self.sess = _session(path, threads=threads)
        self._lock = threading.Lock()
        self.prob_complete(np.zeros(RATE, dtype=np.float32))  # Aufwärmen

    @staticmethod
    def features(audio: np.ndarray) -> np.ndarray:
        audio = np.asarray(audio, dtype=np.float32)[-SmartTurn.WINDOW:]
        if len(audio) < SmartTurn.WINDOW:  # vorne mit Stille auffüllen: die Sprache steht am Ende des Fensters
            audio = np.pad(audio, (SmartTurn.WINDOW - len(audio), 0))
        # wie do_normalize=True im Original: Mittelwert 0, Varianz 1
        audio = (audio - audio.mean()) / np.sqrt(audio.var() + 1e-7)
        return whisper_logmel(audio, 800)[None]

    def prob_complete(self, audio: np.ndarray) -> float:
        feats = self.features(audio)
        with self._lock:
            out = self.sess.run(None, {"input_features": feats})[0]
        value = float(np.asarray(out).reshape(-1)[0])
        if not 0.0 <= value <= 1.0:  # das Modell liefert je nach Export Logit oder Wahrscheinlichkeit
            value = 1.0 / (1.0 + np.exp(-value))
        return value
