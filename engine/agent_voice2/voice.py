"""Die Stimme: Text in Ton, Satz für Satz im Strom, je Satz in seiner Sprache (Deutsch oder Englisch).

Schnittstelle für die Sprachausgabe (``speech.Speaker``):

    voice.sample_rate                 Abtastrate des gelieferten Tons
    voice.stream(text, lang, stop)    liefert float32-Stücke, ohne Stille am Anfang, auf festen Sprachpegel gebracht
    voice.name                        für Anzeige und Messprotokoll

Backend ist Phonon (Gradium, Nachfolger von Kyutai Pocket TTS) über Gradiums Rust-Laufzeit ``ptts``: ein
40-Millionen-Parameter-Modell je Sprache, gemessen auf dem M1 Pro über Metal erstes Audiostück nach 7 ms, 20-fache
Echtzeit, 0,3 GB. Je Sprache läuft ein eigenes Modell mit einer muttersprachlichen Stimme.
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import numpy as np

TARGET_DB = -21.0  # Sprachpegel (dBFS über die gesprochenen Abschnitte)
_CAL_TEXT = {
    "de": "Guten Morgen. Ich prüfe kurz die Lautstärke meiner Stimme, damit alles gleich laut klingt.",
    "en": "Good morning. I am quickly checking the volume of my voice, so that everything sounds equally loud.",
}


def speech_level_db(audio: np.ndarray, frame: int = 480) -> float | None:
    """Pegel der gesprochenen Abschnitte in dBFS (Pausen zählen nicht mit)."""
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
    """Gibt Ton laufend weiter, lässt aber die Stille vor dem ersten Laut weg (bis auf ``keep_ms`` Vorlauf).

    Pausen innerhalb des Satzes bleiben unangetastet: Sie gehören zur Satzmelodie.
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
    """Gibt Ton laufend weiter, hält aber leise Abschnitte zurück, bis klar ist, ob danach noch etwas kommt.

    Folgt wieder Lautes, kommt die Pause unverändert (bis ``max_inner_ms``, längere werden gekürzt): Pausen im Satz
    gehören zur Satzmelodie. Endet der Ton, fällt die Stille am Ende weg (bis auf ``keep_ms``, ausgeblendet). Die
    Pausen zwischen Sätzen setzt die Sprachausgabe selbst.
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


@dataclass
class VoiceSpec:
    lang: str  # 'de' oder 'en'
    model: str  # z. B. hf://gradium/phonon-40m-de
    voice: str  # Katalogname (Annika) oder Pfad zu einer .safetensors-Stimme
    temperature: float = 0.3
    conditions: dict | None = None  # z. B. {"duration_delta": -0.1} für etwas schneller


class PhononVoice:
    """Phonon über ``ptts``: je Sprache ein Modell und eine Stimme."""

    sample_rate = 24000

    def __init__(self, specs: list[VoiceSpec], device: str = "metal", state_dir: Path | None = None,
                 gain_db: float = 0.0):
        import ptts

        self._ptts = ptts
        self.specs = {s.lang: s for s in specs}
        self.models: dict[str, object] = {}
        self.voice_names: dict[str, str] = {}
        self._locks: dict[str, threading.Lock] = {}
        for s in specs:
            tts = ptts.TTS(s.model, device=device, lang=s.lang, temperature=s.temperature,
                           conditions=s.conditions or None)
            name = s.voice
            if s.voice.endswith(".safetensors"):
                tts.add_voice("stimme", s.voice)
                name = "stimme"
            self.models[s.lang] = tts
            self.voice_names[s.lang] = name
            self._locks[s.lang] = threading.Lock()
        self.device = device
        self.state_dir = state_dir
        self.gain_db = gain_db
        self.gains: dict[str, float] = {lang: 1.0 for lang in self.models}
        for lang in self.models:  # Aufwärmen und Pegel einmessen
            for _ in self._raw("Hallo." if lang == "de" else "Hello.", lang, None):
                pass
            self.gains[lang] = self._calibrate(lang)

    @property
    def name(self) -> str:
        parts = [f"{lang}: {Path(s.model).name} / {Path(s.voice).stem}" for lang, s in self.specs.items()]
        return "Phonon (" + ", ".join(parts) + ")"

    def languages(self) -> list[str]:
        return list(self.models)

    def _calibrate(self, lang: str) -> float:
        key = f"phonon/{self.specs[lang].model}/{self.specs[lang].voice}"
        cache_file = (self.state_dir / "pegel.json") if self.state_dir else None
        cache = {}
        if cache_file and cache_file.exists():
            try:
                cache = json.loads(cache_file.read_text(encoding="utf-8"))
            except Exception:
                cache = {}
        level = cache.get(key)
        if level is None:
            audio = np.concatenate(list(self._raw(_CAL_TEXT[lang], lang, None)) or [np.zeros(1, np.float32)])
            level = speech_level_db(audio)
            if level is not None and cache_file:
                cache[key] = round(level, 2)
                try:
                    cache_file.parent.mkdir(parents=True, exist_ok=True)
                    cache_file.write_text(json.dumps(cache, indent=1), encoding="utf-8")
                except OSError:
                    pass
        if level is None:
            return 1.0
        return float(np.clip(10 ** ((TARGET_DB + self.gain_db - level) / 20), 0.25, 4.0))

    def _raw(self, text: str, lang: str, stop: threading.Event | None) -> Iterator[np.ndarray]:
        tts = self.models[lang]
        with self._locks[lang]:
            with tts.stream(text, voice=self.voice_names[lang]) as audio:
                for chunk in audio:
                    if stop is not None and stop.is_set():
                        return
                    yield np.asarray(chunk, dtype=np.float32).reshape(-1)

    def stream(self, text: str, lang: str, stop: threading.Event | None = None, first: bool = True) -> Iterator[np.ndarray]:
        """24-kHz-Ton für ``text`` in Sprache ``lang`` (fällt auf die erste geladene Sprache zurück)."""
        text = text.strip()
        if not re.search(r"\w", text):
            return
        if lang not in self.models:
            lang = next(iter(self.models))
        gain = self.gains.get(lang, 1.0)
        audio = trim_trailing_silence(gate_leading_silence(self._raw(text, lang, stop), self.sample_rate), self.sample_rate)
        for chunk in audio:
            yield np.clip(chunk * gain, -1.0, 1.0)

    def synthesize(self, text: str, lang: str) -> np.ndarray:
        parts = list(self.stream(text, lang))
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)


class VoiceRouter:
    """Je Sprache ein eigenes Backend (z. B. Deutsch: ZONOS3, Englisch: Phonon), nach außen eine Stimme.

    Jedes Backend liefert Ton in seiner Abtastrate; ``rate_for(lang)`` sagt der Sprachausgabe, welche das ist.
    """

    def __init__(self, voices: dict[str, object]):
        self.voices = voices

    @property
    def sample_rate(self) -> int:  # Standard (für Quittungen, die ihre Rate selbst mitbringen, unerheblich)
        return next(iter(self.voices.values())).sample_rate

    def rate_for(self, lang: str) -> int:
        return self._pick(lang).sample_rate

    def _pick(self, lang: str):
        return self.voices.get(lang) or next(iter(self.voices.values()))

    @property
    def name(self) -> str:
        return " + ".join(f"{lang}: {v.name}" for lang, v in self.voices.items())

    def languages(self) -> list[str]:
        return list(self.voices)

    def stream(self, text: str, lang: str, stop: threading.Event | None = None, first: bool = True) -> Iterator[np.ndarray]:
        return self._pick(lang).stream(text, lang, stop, first)

    def synthesize(self, text: str, lang: str) -> np.ndarray:
        return self._pick(lang).synthesize(text, lang)
