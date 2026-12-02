"""The voice: text in, sound out, sentence by sentence, in German or English.

One model speaks both languages: Qwen3-TTS 0.6B (Apache-2.0, Qwen team, Alibaba), as the 4-bit MLX conversion
``mlx-community/Qwen3-TTS-12Hz-0.6B-Base-4bit``, on the Apple GPU. Its timbre is the butler: a 7-second synthetic voice
prompt (``models/butler.wav``, designed with Qwen3-TTS VoiceDesign from a description, not a recording of a person).
Only the prompt's speaker embedding is used, computed once at start; that is why the first sound comes early
(measured on an M1 Pro: 0.13-0.14 s, 2.3-2.4 times real time).

Interface for the speech output (``speech.Speaker``):

    voice.sample_rate                 sample rate of the audio it yields
    voice.stream(text, lang, stop)    float32 chunks, without leading silence, brought to a fixed speech level
    voice.name                        for display and the measurement log
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Iterator

import numpy as np

MODEL_ID = "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-4bit"
BUTLER = Path(__file__).resolve().parent.parent / "models" / "butler.wav"
TARGET_DB = -21.0  # speech level (dBFS over the spoken parts)
CALIBRATION_TEXT = {
    "de": "Guten Morgen. Ich prüfe kurz die Lautstärke meiner Stimme, damit alles gleich laut klingt.",
    "en": "Good morning. I am quickly checking the volume of my voice, so that everything sounds equally loud.",
}
_LANG_NAMES = {"de": "german", "en": "english"}


def speech_level_db(audio: np.ndarray, frame: int = 480) -> float | None:
    """Level of the spoken parts in dBFS (pauses do not count)."""
    n = len(audio) // frame * frame
    if n == 0:
        return None
    e = np.sqrt((audio[:n].reshape(-1, frame) ** 2).mean(axis=1))
    active = e[e > 0.1 * e.max()] if e.max() > 0 else e
    if len(active) == 0:
        return None
    return 20 * np.log10(max(1e-6, float(np.sqrt((active ** 2).mean()))))


def gate_leading_silence(chunks: Iterator[np.ndarray], rate: int, keep_ms: float = 15.0,
                         floor: float = 0.004) -> Iterator[np.ndarray]:
    """Passes audio on as it comes, but drops the silence before the first sound (except ``keep_ms`` of lead-in).

    Pauses inside the sentence are left alone: they belong to its melody.
    """
    started = False
    keep = int(rate * keep_ms / 1000)
    held = np.zeros(0, dtype=np.float32)
    for chunk in chunks:
        if started:
            yield chunk
            continue
        held = np.concatenate([held, chunk])
        idx = np.flatnonzero(np.abs(held) >= floor)
        if len(idx):
            started = True
            yield held[max(0, idx[0] - keep):]
        else:
            held = held[-keep:] if keep else np.zeros(0, dtype=np.float32)


def trim_trailing_silence(chunks: Iterator[np.ndarray], rate: int, floor: float = 0.004, keep_ms: float = 40.0,
                          max_inner_ms: float = 700.0) -> Iterator[np.ndarray]:
    """Passes audio on as it comes, but holds quiet stretches back until it is clear whether more sound follows.

    If something loud follows, the pause comes out unchanged (up to ``max_inner_ms``; longer ones are shortened):
    pauses inside a sentence belong to its melody. When the audio ends, the trailing silence is dropped (except
    ``keep_ms``, faded out). The pauses between sentences are set by the speech output itself.
    """
    held = np.zeros(0, dtype=np.float32)
    keep = int(rate * keep_ms / 1000)
    max_inner = int(rate * max_inner_ms / 1000)
    for chunk in chunks:
        if not len(chunk):
            continue
        loud = np.flatnonzero(np.abs(chunk) >= floor)
        if len(loud) == 0:
            held = np.concatenate([held, chunk])
            continue
        last = loud[-1] + 1
        if len(held):
            yield held if len(held) <= max_inner else np.concatenate([held[: max_inner // 2], held[-max_inner // 2:]])
            held = np.zeros(0, dtype=np.float32)
        yield chunk[:last]
        held = chunk[last:].astype(np.float32)
    if len(held):
        tail = held[:keep].copy()
        if len(tail):
            tail *= np.linspace(1.0, 0.0, len(tail), dtype=np.float32)
            yield tail


def max_tokens(text: str) -> int:
    """Upper bound for the speech tokens of one sentence (12.5 per second of audio).

    Spoken text takes about one token per character; the bound allows more than twice that plus about 2.5 s. Without
    it, a sentence the model fails to end runs on to the model's default limit of 2048 tokens: almost three minutes of
    babble that would block the voice.
    """
    return 32 + 2 * len(text)


class Voice:
    """Qwen3-TTS with the butler's timbre, for German and English."""

    sample_rate = 24000

    def __init__(self, prompt: Path = BUTLER, repo: str = MODEL_ID, temperature: float = 0.6,
                 interval_s: float = 0.3, state_dir: Path | None = None):
        import mlx.core as mx
        import soundfile as sf
        import soxr
        from mlx_audio.tts.utils import load

        if not prompt.exists():
            raise FileNotFoundError(f"voice prompt missing: {prompt}")
        self.prompt = prompt
        self.repo = repo
        self.temperature = temperature
        self.interval_s = interval_s
        self.state_dir = state_dir
        self._lock = threading.Lock()
        self.model = load(repo)
        audio, sr = sf.read(str(prompt), dtype="float32")
        if audio.ndim > 1:
            audio = audio[:, 0]
        if sr != self.sample_rate:
            audio = soxr.resample(audio, sr, self.sample_rate)
        self._ref_audio = mx.array(audio)
        self._embedding = self.model.extract_speaker_embedding(self._ref_audio)
        mx.eval(self._embedding)
        self._extract = self.model.extract_speaker_embedding
        self.gains: dict[str, float] = {}
        for lang in self.languages():  # warm up, and match the level of every language to the target
            for _ in self._raw("Hallo." if lang == "de" else "Hello.", lang, None):
                pass
            level = self._level(lang)
            self.gains[lang] = 1.0 if level is None else float(np.clip(10 ** ((TARGET_DB - level) / 20), 0.25, 4.0))

    @property
    def name(self) -> str:
        return f"Qwen3-TTS 0.6B ({self.prompt.stem})"

    def languages(self) -> list[str]:
        return ["de", "en"]

    def _level(self, lang: str) -> float | None:
        """Speech level of a calibration sentence, measured once and kept in the state folder."""
        key = f"qwen/{self.repo}/{self.prompt.name}/{int(self.prompt.stat().st_mtime)}/t{self.temperature}/{lang}"
        cache_file = (self.state_dir / "levels.json") if self.state_dir else None
        cache: dict = {}
        if cache_file and cache_file.exists():
            try:
                cache = json.loads(cache_file.read_text(encoding="utf-8"))
            except Exception:
                cache = {}
        if key in cache:
            return cache[key]
        parts = list(self._raw(CALIBRATION_TEXT.get(lang, CALIBRATION_TEXT["en"]), lang, None))
        level = speech_level_db(np.concatenate(parts)) if parts else None
        if level is not None and cache_file:
            cache[key] = round(level, 2)
            try:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(cache, indent=1), encoding="utf-8")
            except OSError:
                pass
        return level

    def _raw(self, text: str, lang: str, stop: threading.Event | None) -> Iterator[np.ndarray]:
        with self._lock:
            # the embedding computed once at start instead of extracting it from the prompt again for every sentence
            self.model.extract_speaker_embedding = lambda *a, **k: self._embedding
            try:
                for res in self.model.generate(text=text, ref_audio=self._ref_audio,
                                               lang_code=_LANG_NAMES.get(lang, lang), temperature=self.temperature,
                                               max_tokens=max_tokens(text), stream=True,
                                               streaming_interval=self.interval_s):
                    if stop is not None and stop.is_set():
                        return
                    yield np.asarray(res.audio, dtype=np.float32).reshape(-1)
            finally:
                self.model.extract_speaker_embedding = self._extract

    def stream(self, text: str, lang: str, stop: threading.Event | None = None) -> Iterator[np.ndarray]:
        """Audio for ``text`` in language ``lang`` (``de`` or ``en``), chunk by chunk as it is generated."""
        text = text.strip()
        if not re.search(r"\w", text):
            return
        if lang not in self.gains:
            lang = "de"
        gain = self.gains.get(lang, 1.0)
        audio = gate_leading_silence(self._raw(text, lang, stop), self.sample_rate)
        audio = trim_trailing_silence(audio, self.sample_rate)
        for chunk in audio:
            yield np.clip(chunk * gain, -1.0, 1.0)

    def synthesize(self, text: str, lang: str) -> np.ndarray:
        parts = list(self.stream(text, lang))
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
