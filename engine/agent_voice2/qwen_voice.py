"""Drittes Stimm-Backend: Qwen3-TTS 0.6B (Apache-2.0, 24 kHz) über mlx-audio, mit der Butler-Stimme aus Argus.

Die Stimmfarbe kommt aus einer Referenzaufnahme (Standard: ``stimmen/butler.wav`` im Datenordner). Verwendet wird
nur ihre Sprecher-Einbettung, einmal beim Laden berechnet; so kommt der erste Ton früh (gemessen auf einem M1 Pro:
0,13–0,14 s, 2,3–2,4× Echtzeit). Einstellung: ``voice_de: butler`` (oder ``qwen:<pfad.wav>`` für eine andere Aufnahme).
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Iterator

import numpy as np

from .voice import TARGET_DB, _CAL_TEXT, gate_leading_silence, speech_level_db, trim_trailing_silence

QWEN_ID = "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-4bit"
_LANG = {"de": "german", "en": "english"}
BUNDLED_BUTLER = Path(__file__).resolve().parent.parent / "models" / "butler.wav"


def qwen_ref(spec: str | None, state_dir: Path | None) -> Path | None:
    """Referenzaufnahme für ``voice_de``/``voice_en``, wenn diese Qwen3-TTS meint (``butler`` oder ``qwen:<pfad>``)."""
    if not spec:
        return None
    s = spec.strip()
    if s.lower().startswith("qwen:"):
        return Path(s[5:]).expanduser()
    if s.lower() == "butler":  # eigene Fassung im Datenordner, sonst die mitgelieferte
        base = state_dir.parent if state_dir else Path.home() / ".claude" / "agent-voice-v2"
        own = base / "stimmen" / "butler.wav"
        return own if own.exists() else BUNDLED_BUTLER
    return None


class QwenVoice:
    sample_rate = 24000

    def __init__(self, refs: dict[str, Path], repo: str = QWEN_ID, temperature: float = 0.6, interval_s: float = 0.3,
                 state_dir: Path | None = None):
        import mlx.core as mx
        import soundfile as sf
        import soxr
        from mlx_audio.tts.utils import load

        self.repo = repo
        self.refs = {k: Path(v) for k, v in refs.items()}
        self.temperature = temperature
        self.interval_s = interval_s
        self.state_dir = state_dir
        self._lock = threading.Lock()
        self.model = load(repo)
        self._ref_audio: dict[str, object] = {}
        self._emb: dict[str, object] = {}
        for lang, path in self.refs.items():
            if not path.exists():
                raise FileNotFoundError(f"Referenzaufnahme fehlt: {path}")
            audio, sr = sf.read(str(path), dtype="float32")
            if audio.ndim > 1:
                audio = audio[:, 0]
            if sr != self.sample_rate:
                audio = soxr.resample(audio, sr, self.sample_rate)
            ref = mx.array(audio)
            emb = self.model.extract_speaker_embedding(ref)
            mx.eval(emb)
            self._ref_audio[lang], self._emb[lang] = ref, emb
        self._extract = self.model.extract_speaker_embedding
        self.gains: dict[str, float] = {}
        for lang in self.refs:  # Aufwärmen und Pegel einmessen (gleich laut wie die anderen Stimmen)
            for _ in self._raw("Hallo." if lang == "de" else "Hello.", lang, None):
                pass
            level = self._level(lang)
            self.gains[lang] = 1.0 if level is None else float(np.clip(10 ** ((TARGET_DB - level) / 20), 0.25, 4.0))

    def _level(self, lang: str) -> float | None:
        ref = self.refs[lang]
        key = f"qwen/{self.repo}/{ref.name}/{int(ref.stat().st_mtime)}/t{self.temperature}"
        cache_file = (self.state_dir / "pegel.json") if self.state_dir else None
        cache: dict = {}
        if cache_file and cache_file.exists():
            try:
                cache = json.loads(cache_file.read_text(encoding="utf-8"))
            except Exception:
                cache = {}
        if key in cache:
            return cache[key]
        parts = list(self._raw(_CAL_TEXT.get(lang, _CAL_TEXT["en"]), lang, None))
        level = speech_level_db(np.concatenate(parts)) if parts else None
        if level is not None and cache_file:
            cache[key] = round(level, 2)
            try:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(cache, indent=1), encoding="utf-8")
            except OSError:
                pass
        return level

    @property
    def name(self) -> str:
        return "Qwen3-TTS (" + ", ".join(f"{k}: {v.stem}" for k, v in self.refs.items()) + ")"

    def languages(self) -> list[str]:
        return list(self.refs)

    def _raw(self, text: str, lang: str, stop: threading.Event | None) -> Iterator[np.ndarray]:
        emb = self._emb[lang]
        with self._lock:
            # die vorberechnete Einbettung statt jedes Mal neu aus der Aufnahme
            self.model.extract_speaker_embedding = lambda *a, **k: emb
            try:
                for res in self.model.generate(text=text, ref_audio=self._ref_audio[lang], lang_code=_LANG.get(lang, lang),
                                               temperature=self.temperature, stream=True,
                                               streaming_interval=self.interval_s):
                    if stop is not None and stop.is_set():
                        return
                    yield np.asarray(res.audio, dtype=np.float32).reshape(-1)
            finally:
                self.model.extract_speaker_embedding = self._extract

    def stream(self, text: str, lang: str, stop: threading.Event | None = None, first: bool = True) -> Iterator[np.ndarray]:
        text = text.strip()
        if not re.search(r"\w", text):
            return
        if lang not in self.refs:
            lang = next(iter(self.refs))
        gain = self.gains.get(lang, 1.0)
        audio = trim_trailing_silence(gate_leading_silence(self._raw(text, lang, stop), self.sample_rate), self.sample_rate)
        for chunk in audio:
            yield np.clip(chunk * gain, -1.0, 1.0)

    def synthesize(self, text: str, lang: str) -> np.ndarray:
        parts = list(self.stream(text, lang, first=False))
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
