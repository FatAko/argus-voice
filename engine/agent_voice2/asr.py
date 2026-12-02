"""Spracherkennung: NVIDIA Parakeet TDT 0.6B v3 (CC-BY-4.0) über MLX auf der Apple-GPU.

Parakeet v3 erkennt 25 europäische Sprachen ohne Vorgabe, darunter Deutsch und Englisch: Der Sprachmodus ist
dadurch zweisprachig, ohne Einstellung. Die Sprache einer Äußerung bestimmt ``langid`` aus dem erkannten Text.

Gemessen auf dem M1 Pro (bf16, unter Speicherdruck): 79 ms für 1 s Sprache, 132 ms für 4 s, 157 ms für 6 s,
216 ms für 10 s. Das eingebaute Streaming von parakeet-mlx ist langsamer (100–300 ms je halbe Sekunde Audio),
darum erkennt die Engine immer die ganze Äußerung neu, und zwar spekulativ schon beim ersten stillen Rahmen.

MLX bindet Rechenströme an Threads: Alles läuft in genau einem eigenen Arbeitsthread, Aufrufe kommen als Future
zurück. Überholte Aufträge entfallen, bevor sie rechnen: Teil-Erkennungen, sobald etwas Neueres eingereiht ist, und
Erkennungen am Satzende, sobald weitergesprochen wurde (``stale``).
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
    lang: str  # 'de' oder 'en' (aus dem Text bestimmt)
    ms: float  # Rechenzeit
    audio_s: float
    words: list = field(default_factory=list)  # (Wort, Beginn s, Ende s), sofern verfügbar


class ParakeetASR:
    def __init__(self, model_id: str = MODEL_ID, lang_fallback: str = "de", wired_gb: float = 1.6, beam: int = 0,
                 boost_weight: float = 0.0):
        self.lang_fallback = lang_fallback
        # Beam-Suche mit Wortverstärkung (Fachwörter, Dateinamen des Projekts) für die Erkennung am Satzende;
        # Teil-Erkennungen für die Anzeige bleiben gierig. 0 = aus.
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

    # ------------------------------------------------------------------------------------------ Laden
    def _load(self, model_id: str, wired_gb: float) -> None:
        import mlx.core as mx
        from parakeet_mlx import from_pretrained
        from parakeet_mlx.audio import get_logmel

        self._mx = mx
        self._logmel = get_logmel
        self._model = from_pretrained(model_id, dtype=mx.bfloat16)
        try:
            # Gewichte fest im RAM halten: Sonst lagert macOS sie unter Speicherdruck aus, und die nächste Erkennung
            # dauert über eine Sekunde statt 0,1 s. Der Puffer-Cache von MLX gilt für den ganzen Prozess, also auch
            # für ZONOS3: Mit 256 MB rechnet die Stimme mit Echtzeitfaktor 0,87 statt 0,61 (gemessen), ab 512 MB nicht.
            mx.set_wired_limit(int(wired_gb * 1024**3))
            mx.set_cache_limit(512 * 1024**2)
        except Exception:
            pass
        for n in (1, 4):  # Aufwärmen für kurze und mittlere Längen
            self._run(np.zeros(n * RATE, dtype=np.float32))

    # ------------------------------------------------------------------------------------------ Erkennen
    def set_terms(self, files: list[str]) -> None:
        """Dateinamen des Projekts (plus allgemeine Fachwörter) bevorzugt erkennen; nur mit ``beam`` > 0 wirksam."""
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
            self._run(np.zeros(RATE, dtype=np.float32))  # Automat und Tabellen einmal durchlaufen

        self._pool.submit(build)

    def _run(self, audio: np.ndarray, final: bool = True) -> Transcript:
        t0 = time.perf_counter()
        self.last_t = time.monotonic()
        # kurze Stücke mit Stille auffüllen; 0,25 s Stille am Ende verhindert, dass das letzte Wort verschluckt wird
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
        """Erkennt ``audio`` (16 kHz, mono, float32) im Arbeitsthread; liefert ein Future mit ``Transcript``.

        ``purpose="partial"``: nur für die Anzeige. Wurde inzwischen schon etwas Neueres eingereiht, entfällt der Lauf
        (Ergebnis ``None``), damit die Erkennung am Satzende nicht hinter veralteten Teil-Erkennungen wartet.
        """
        with self._lock:
            self._gen += 1
            gen = self._gen

        def job() -> Transcript | None:
            if purpose == "partial" and gen != self._gen:
                return None
            if stale is not None and stale():  # überholt, bevor er an der Reihe war: niemand wartet darauf
                return None
            return self._run(audio, final=purpose != "partial")

        fut = self._pool.submit(job)
        fut.gen = gen  # type: ignore[attr-defined]
        return fut

    def transcribe(self, audio: np.ndarray) -> Transcript:
        return self.submit(audio).result()

    def touch(self) -> Future:
        """Ein winziger Durchlauf, der die Gewichte auf der GPU warm hält."""
        return self._pool.submit(self._run, np.zeros(RATE // 2, dtype=np.float32))

    def memory_gb(self) -> float:
        return self._pool.submit(lambda: self._mx.get_active_memory() / 1e9).result()

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
