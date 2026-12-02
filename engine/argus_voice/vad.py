"""Speech or noise, sentence finished or not: Silero VAD v5 and Smart Turn v3.2 (both ONNX, CPU).

- Silero VAD v5 (MIT) rates 32 ms frames (512 samples at 16 kHz): probability of speech.
- Smart Turn v3.2 (BSD-2, pipecat-ai) hears from the sound of the last 8 s (intonation, word endings, breath) whether
  an utterance has ended. It is trained on many languages, German and English among them.

The features for Smart Turn (Whisper log-mel, 80 bands, 100 frames per second) are recomputed by ``whisper_logmel``
in numpy, without loading ``transformers`` (saves about 1.5 s of start time and 100 MB of memory); the result matches
``WhisperFeatureExtractor`` (compared during development).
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
    """Probability of speech per 32 ms frame. Stateful: one object per audio stream."""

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


# ------------------------------------------------------------------------------------------ Whisper features
N_FFT, HOP, N_MELS = 400, 160, 80


@lru_cache(maxsize=1)
def _mel_filters() -> np.ndarray:
    """Mel filter bank as in Whisper (librosa-compatible, Slaney scale, Slaney normalization): [80, 201]."""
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
    """Log-mel features like ``WhisperFeatureExtractor`` (Hann window, centered, reflect padding): [80, n_frames]."""
    x = np.asarray(audio, dtype=np.float32)
    x = np.pad(x, (N_FFT // 2, N_FFT // 2), mode="reflect")
    window = np.hanning(N_FFT + 1)[:-1].astype(np.float32)  # periodic Hann window
    n = 1 + (len(x) - N_FFT) // HOP
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(n)[:, None]
    frames = x[idx] * window
    spec = np.abs(np.fft.rfft(frames, n=N_FFT, axis=1)) ** 2  # [n, 201]
    mel = _mel_filters() @ spec[:-1].T  # Whisper drops the last frame
    log = np.log10(np.maximum(mel, 1e-10))
    log = np.maximum(log, log.max() - 8.0)
    log = (log + 4.0) / 4.0
    out = np.zeros((N_MELS, n_frames), dtype=np.float32)
    k = min(n_frames, log.shape[1])
    out[:, :k] = log[:, :k]
    if k < n_frames:  # like the original: padded with the value for silence
        out[:, k:] = log.min() if log.size else -1.5
    return out


class SmartTurn:
    """Probability that the utterance is complete (from the last 8 s of audio)."""

    WINDOW = 8 * RATE

    def __init__(self, path: Path = SMART_TURN_PATH, threads: int = 2):
        self.sess = _session(path, threads=threads)
        self._lock = threading.Lock()
        self.prob_complete(np.zeros(RATE, dtype=np.float32))  # warm-up

    @staticmethod
    def features(audio: np.ndarray) -> np.ndarray:
        audio = np.asarray(audio, dtype=np.float32)[-SmartTurn.WINDOW:]
        if len(audio) < SmartTurn.WINDOW:  # pad with silence at the front: the speech sits at the end of the window
            audio = np.pad(audio, (SmartTurn.WINDOW - len(audio), 0))
        # like do_normalize=True in the original: mean 0, variance 1
        audio = (audio - audio.mean()) / np.sqrt(audio.var() + 1e-7)
        return whisper_logmel(audio, 800)[None]

    def prob_complete(self, audio: np.ndarray) -> float:
        feats = self.features(audio)
        with self._lock:
            out = self.sess.run(None, {"input_features": feats})[0]
        value = float(np.asarray(out).reshape(-1)[0])
        if not 0.0 <= value <= 1.0:  # depending on the export, the model returns a logit or a probability
            value = 1.0 / (1.0 + np.exp(-value))
        return value
