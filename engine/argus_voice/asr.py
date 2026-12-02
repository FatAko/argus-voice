"""Speech recognition: NVIDIA Parakeet TDT 0.6B v3 (CC-BY-4.0) via MLX on the Apple GPU.

Parakeet v3 recognizes 25 European languages without being told which, German and English among them: that makes
voice mode bilingual without a setting. ``langid`` determines the language of an utterance from the recognized text.

Measured on the M1 Pro (bf16, under memory pressure): 79 ms for 1 s of speech, 132 ms for 4 s, 157 ms for 6 s,
216 ms for 10 s. The built-in streaming of parakeet-mlx is slower (100-300 ms per half second of audio), so the
engine always recognizes the whole utterance again, speculatively, as early as the first silent frame.

MLX binds compute streams to threads: everything runs in exactly one dedicated worker thread, calls return as a
Future. Outdated jobs are dropped before they compute: partial recognitions as soon as something newer is queued,
and end-of-turn recognitions as soon as the user has kept talking (``stale``).
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np

from .langid import detect

MODEL_ID = "mlx-community/parakeet-tdt-0.6b-v3"
RATE = 16000


@dataclass
class Transcript:
    text: str
    lang: str  # 'de' or 'en' (determined from the text)
    ms: float  # compute time
    audio_s: float
    words: list = field(default_factory=list)  # (word, start s, end s), if available


class ParakeetASR:
    def __init__(self, model_id: str = MODEL_ID, lang_fallback: str = "de", wired_gb: float = 1.6, beam: int = 0,
                 boost_weight: float = 0.0):
        self.lang_fallback = lang_fallback
        # Beam search with word boosting (technical terms, the project's file names) for end-of-turn recognition;
        # partial recognitions for the display stay greedy. 0 = off.
        self.beam = beam
        self.boost_weight = boost_weight
        self._final_cfg = None
        self._terms: tuple = ()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="asr")
        self._gen = 0
        self._lock = threading.Lock()
        self.last_t = 0.0
        self.last_ms = 0.0
        self._pool.submit(self._load, model_id, wired_gb).result()

    # ------------------------------------------------------------------------------------------ Loading
    def _load(self, model_id: str, wired_gb: float) -> None:
        import mlx.core as mx
        from parakeet_mlx import from_pretrained
        from parakeet_mlx.audio import get_logmel

        self._mx = mx
        self._logmel = get_logmel
        self._model = from_pretrained(model_id, dtype=mx.bfloat16)
        try:
            # Keep the weights wired in RAM: otherwise macOS pages them out under memory pressure and the next
            # recognition takes over a second instead of 0.1 s. MLX's buffer cache is process-wide, so it also holds
            # the voice: with 256 MB an earlier voice model ran at real-time factor 0.87 instead of 0.61 (measured), not
            # with 512 MB or more.
            mx.set_wired_limit(int(wired_gb * 1024**3))
            mx.set_cache_limit(512 * 1024**2)
        except Exception:
            pass
        for n in (1, 4):  # warm-up for short and medium lengths
            self._run(np.zeros(n * RATE, dtype=np.float32))

    # ------------------------------------------------------------------------------------------ Recognition
    def set_terms(self, files: list[str]) -> None:
        """Favor the project's file names (plus general technical terms); only effective with ``beam`` > 0."""
        if not self.beam:
            return
        key = tuple(sorted(set(files)))
        if key == self._terms and self._final_cfg is not None:
            return
        self._terms = key

        def build() -> None:
            from parakeet_mlx.parakeet import Beam, DecodingConfig

            from .vocab import booster_for

            booster = booster_for(self._model.vocabulary, list(key), weight=self.boost_weight)
            self._final_cfg = DecodingConfig(decoding=Beam(beam_size=self.beam, booster=booster) if booster is not None
                                             else Beam(beam_size=self.beam))
            self._run(np.zeros(RATE, dtype=np.float32))  # run through the automaton and tables once

        self._pool.submit(build)

    def _run(self, audio: np.ndarray, final: bool = True) -> Transcript:
        t0 = time.perf_counter()
        self.last_t = time.monotonic()
        # pad short pieces with silence; 0.25 s of silence at the end keeps the last word from being swallowed
        pad_end = np.zeros(int(0.25 * RATE), dtype=np.float32)
        x = np.concatenate([audio.astype(np.float32), pad_end])
        if len(x) < RATE:
            x = np.pad(x, (0, RATE - len(x)))
        mel = self._logmel(self._mx.array(x), self._model.preprocessor_config)
        cfg = self._final_cfg if final else None
        result = (self._model.generate(mel, decoding_config=cfg) if cfg is not None else self._model.generate(mel))[0]
        text = result.text.strip()
        words = []
        try:
            for s in result.sentences:
                for tok in s.tokens:
                    words.append((tok.text, round(tok.start, 3), round(tok.end, 3)))
        except Exception:
            words = []
        ms = (time.perf_counter() - t0) * 1000
        self.last_ms = ms
        return Transcript(text, detect(text, self.lang_fallback), ms, len(audio) / RATE, words)

    def submit(self, audio: np.ndarray, purpose: str = "final", stale=None) -> Future:
        """Recognizes ``audio`` (16 kHz, mono, float32) in the worker thread; returns a Future with a ``Transcript``.

        ``purpose="partial"``: for the display only. If something newer has been queued in the meantime, the run is
        skipped (result ``None``) so that end-of-turn recognition does not wait behind outdated partial recognitions.
        """
        with self._lock:
            self._gen += 1
            gen = self._gen

        def job() -> Transcript | None:
            if purpose == "partial" and gen != self._gen:
                return None
            if stale is not None and stale():  # outdated before its turn came: nobody is waiting for it
                return None
            return self._run(audio, final=purpose != "partial")

        fut = self._pool.submit(job)
        fut.gen = gen  # type: ignore[attr-defined]
        return fut

    def transcribe(self, audio: np.ndarray) -> Transcript:
        return self.submit(audio).result()

    def touch(self) -> Future:
        """A tiny run that keeps the weights warm on the GPU."""
        return self._pool.submit(self._run, np.zeros(RATE // 2, dtype=np.float32))

    def memory_gb(self) -> float:
        return self._pool.submit(lambda: self._mx.get_active_memory() / 1e9).result()

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
