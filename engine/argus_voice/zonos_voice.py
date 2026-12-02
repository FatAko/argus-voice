"""Zweites Stimm-Backend: Zyphra ZONOS3-Mini (Apache-2.0, 44,1 kHz, 43 Sprachen) über mlx-audio, mit drei
Nachbesserungen aus Zyphras eigener Laufzeit, die der mlx-community-Fassung fehlen:

1. **Startmarke (U+E002):** Zyphra hat nachträglich 143 Text-Zeilen trainiert (Startmarke, Pausenmarken,
   Lautschrift-Gruppen; ``pause_tokens_s5000.pt``, 590 KB). Ein Text, der mit der Startmarke beginnt, spricht ab dem
   ersten erzeugten Rahmen, ohne die 0,3 bis 0,8 s Stille, die das Modell sonst vor jeden Satz setzt. Die Zeilen
   werden beim Laden an die Text-Tabelle gehängt; ohne Marke rechnet das Modell exakt wie vorher.
2. **Stopp-Verstärkung:** Mit Sprecher-Einbettung (alle mitgelieferten Stimmen) bleibt die Stopp-Wahrscheinlichkeit
   niedrig, und kurze Texte laufen in erfundene Wörter weiter. Ab der erwarteten Länge (UTF-8-Bytes ≈ Rahmen bei
   15 Bytes/s) wird der Stopp-Logit angehoben, wie Zyphras LACI es tut, nur ohne Ausrichtungsköpfe.
3. **Pausenmarken:** U+E003..U+E006 (0,25/0,5/1/2 s) für gezielte Pausen.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Iterator

import numpy as np

from .voice import TARGET_DB, _CAL_TEXT, gate_leading_silence, speech_level_db, trim_trailing_silence

START = ""
# Zyphras nachtrainierte Text-Zeilen (Zyphra/ZONOS3-Mini, lm/zonos3_mini/text_rows/pause_tokens_s5000.pt, Apache-2.0),
# einmalig ohne PyTorch-Abhängigkeit als .npz abgelegt
ROWS = Path(__file__).resolve().parent.parent / "models" / "zonos3_text_rows.npz"
_CTX = threading.local()
_END_FLOOR = 0.004  # darunter gilt ein Abtastwert als Stille (rund −48 dBFS, vor der Pegelanpassung)


def _install_patches() -> None:
    """Hängt die Stopp-Verstärkung in den Sampler von mlx-audio (einmalig)."""
    import mlx.core as mx

    from mlx_audio.tts.models.zonos3 import model as zmodel

    if getattr(zmodel, "_av2_patched", False):
        return
    original = zmodel.sample_row

    def sample_row(logits, config, *, step, **kw):
        expect = getattr(_CTX, "expect_frames", None)
        if expect is not None:
            # Rahmen, die über die erwartete Länge hinausgehen (zählt ab dem Rahmen, dessen letztes Codebuch fertig ist)
            over = step - (expect + config.n_codebooks - 1)
            if over > 0:
                bias = getattr(_CTX, "stop_bias", 4.0) + 0.6 * over
                ids = mx.arange(logits.shape[-1])[None]
                logits = mx.where(ids == config.eoa_id, logits.astype(mx.float32) + bias, logits.astype(mx.float32))
        return original(logits, config, step=step, **kw)

    zmodel.sample_row = sample_row
    zmodel._av2_patched = True


class ZonosVoice:
    sample_rate = 44100

    def __init__(self, voices: dict[str, str], repo: str = "mlx-community/ZONOS3-Mini", stop_bias: float = 4.0,
                 temperature: float = 0.75, interval_s: float = 0.0667, start_marker: str = "first",
                 early_stop: bool = True, end_quiet_s: float = 0.45, state_dir: Path | None = None):
        import mlx.core as mx

        self.repo = repo
        self.state_dir = state_dir  # für den gemerkten Pegel (pegel.json)

        self.early_stop = early_stop  # nach dem Satz und klarer Stille nicht weiterrechnen
        self.end_quiet_s = end_quiet_s

        from mlx_audio.tts.utils import load_model

        _install_patches()
        self.model = load_model(repo)
        self.voices = voices  # Sprache -> Stimme (Name, Referenzaufnahme .wav/.flac oder Einbettung .npy)
        self.start_marker = start_marker  # "first": nur der erste Satz einer Antwort, "always", "never"
        self.embeddings: dict[str, np.ndarray] = {}
        for lang, v in voices.items():
            if v.lower().endswith((".wav", ".flac", ".mp3")):  # eigene Stimme: Einbettung einmal berechnen
                path = str(Path(v).expanduser())
                self.embeddings[lang] = np.asarray(self.model.extract_speaker_embedding(path), dtype=np.float32)
            elif v.lower().endswith(".npy"):
                self.embeddings[lang] = np.load(Path(v).expanduser()).astype(np.float32)
        self.stop_bias = stop_bias
        self.temperature = temperature
        self.interval_s = interval_s
        self._lock = threading.Lock()
        extra = np.load(ROWS)
        bb = self.model.backbone
        table = bb.t["text_embd.weight"]
        base = int(extra["text_vocab"]) + 1  # Text-Tabelle samt Füllzeile
        if table.shape[0] == base:
            rows = mx.array(extra["rows"]).astype(table.dtype)
            bb.params.tables["text_embd__weight"] = mx.concatenate([table, rows], axis=0)
        self.start_id = int(extra["start_id"])
        self.pause_ids = {chr(0xE003 + j): int(i) for j, i in enumerate(extra["pause_ids"])}
        tok = self.model._tokenizer
        original_encode = tok.encode

        def encode(text: str):
            if text.startswith(START):
                ids = original_encode(text[1:])
                return [ids[0], self.start_id, *ids[1:]]
            return original_encode(text)

        tok.encode = encode
        self.gains: dict[str, float] = {}
        for lang in voices:  # Aufwärmen und Pegel einmessen (gleich laut wie die englische Stimme)
            for _ in self.stream("Hallo." if lang == "de" else "Hello.", lang):
                pass
            level = self._level(lang)
            self.gains[lang] = 1.0 if level is None else float(np.clip(10 ** ((TARGET_DB - level) / 20), 0.25, 4.0))

    def _level(self, lang: str) -> float | None:
        """Sprachpegel der Stimme (dBFS), einmal gemessen und in ``pegel.json`` gemerkt."""
        key = f"zonos/{self.repo}/{self.voices[lang]}/t{self.temperature}"
        cache_file = (self.state_dir / "pegel.json") if self.state_dir else None
        cache: dict = {}
        if cache_file and cache_file.exists():
            try:
                cache = json.loads(cache_file.read_text(encoding="utf-8"))
            except Exception:
                cache = {}
        if key in cache:
            return cache[key]
        level = speech_level_db(self.synthesize(_CAL_TEXT.get(lang, _CAL_TEXT["en"]), lang))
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
        return "ZONOS3-Mini (" + ", ".join(f"{k}: {Path(v).stem}" for k, v in self.voices.items()) + ")"

    def languages(self) -> list[str]:
        return list(self.voices)

    def stream(self, text: str, lang: str, stop: threading.Event | None = None, first: bool = True) -> Iterator[np.ndarray]:
        text = text.strip()
        if not text:
            return
        if lang not in self.voices:
            lang = next(iter(self.voices))
        voice = self.voices[lang]
        kw = dict(lang_code=lang, stream=True, streaming_interval=self.interval_s, silence_prefill_frames=0,
                  temperature=self.temperature, text_normalization=False,
                  max_tokens=int(1.8 * len(text.encode()) + 40))
        if lang in self.embeddings:
            kw["speaker_embedding"] = self.embeddings[lang]
        else:
            kw["voice"] = voice
        marker = self.start_marker == "always" or (self.start_marker == "first" and first)
        if not marker:
            kw["silence_prefill_frames"] = 3  # wie trainiert: mit Vorlauf (Stille fällt beim Abspielen weg)
        with self._lock:
            # erwartete Länge in Rahmen: rund 14 UTF-8-Bytes je Sekunde, 15 Rahmen je Sekunde, dazu Atem am Ende
            _CTX.expect_frames = int(1.1 * len(text.encode()) + 4)
            _CTX.stop_bias = self.stop_bias
            try:
                rate = self.sample_rate
                expect_s = len(text.encode()) / 14.0  # rund 14 UTF-8-Bytes je Sekunde Sprache

                def raw():
                    # ZONOS3 hört nach dem letzten Wort oft erst nach ein bis zwei Sekunden Stille von selbst auf. Die
                    # Stille fällt beim Abspielen ohnehin weg, kostet aber Rechenzeit, und der nächste Satz wartet so
                    # lange. Darum: Ist der Satz im Wesentlichen gesprochen und folgt klare Stille, Schluss.
                    started, heard, quiet = False, 0.0, 0.0
                    for res in self.model.generate(text=(START + text) if marker else text, **kw):
                        if stop is not None and stop.is_set():
                            return
                        a = np.array(res.audio, dtype=np.float32).reshape(-1)
                        yield a
                        if not self.early_stop or not len(a):
                            continue
                        loud = np.flatnonzero(np.abs(a) >= _END_FLOOR)
                        if len(loud):
                            started, quiet = True, (len(a) - 1 - loud[-1]) / rate
                        elif started:
                            quiet += len(a) / rate
                        if started:
                            heard += len(a) / rate
                            # bei kurzen Sätzen kommt das Angehängte schon nach 0,25–0,4 s Pause („Ich höre. … alle“)
                            end_quiet = min(self.end_quiet_s, 0.22) if expect_s < 1.5 else self.end_quiet_s
                            if quiet >= 1.0 or (quiet >= end_quiet and heard - quiet >= 0.6 * expect_s):
                                return

                gain = getattr(self, "gains", {}).get(lang, 1.0)
                for chunk in trim_trailing_silence(gate_leading_silence(raw(), self.sample_rate), self.sample_rate):
                    yield np.clip(chunk * gain, -1.0, 1.0)
            finally:
                _CTX.expect_frames = None

    def synthesize(self, text: str, lang: str) -> np.ndarray:
        parts = list(self.stream(text, lang, first=False))
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
