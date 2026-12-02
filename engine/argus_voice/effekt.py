"""Klangeffekt "Computerstimme": gedoppelte Stimme, breites Stereobild, mehr Präsenz.

Gemessen an einer Vorlage (Soundeffekt "AI Voice", 15.11.2026) unterscheidet sich so eine Stimme von der
unbearbeiteten vor allem in drei Dingen:

- eine zweite, um 20 ms versetzte Kopie der Stimme (Kammfilter bei 20 ms)
- linker und rechter Kanal sind fast unabhängig voneinander (Korrelation um 0)
- rund 3 dB mehr Pegel zwischen 1 und 4 kHz

Der Effekt bildet genau das nach. Er verzögert nichts: Die unbearbeitete Stimme läuft sofort durch,
die Kopien kommen dazu. ``strength`` 0 schaltet ab, 1 entspricht etwa der Vorlage.
"""
from __future__ import annotations

import numpy as np
from scipy.signal import lfilter


class KiEffekt:
    # An der Vorlage abgestimmt (Kammfilter-Stärke 47, Korrelation links/rechts -0,02, 1 bis 4 kHz bei -8,3 dB):
    PRESENCE_DB = 6.0   # Anhebung oberhalb von 1,2 kHz bei Stärke 1
    CENTRE = 0.38       # Pegel der 20-ms-Kopie in der Mitte bei Stärke 1
    SIDE = 1.15         # Pegel der Kopie im Stereo-Unterschied bei Stärke 1

    def __init__(self, sr: int = 48000, strength: float = 1.0):
        self.sr = sr
        self.strength = float(max(0.0, min(4.0, strength)))
        self.size = 1 << 13                      # Verzögerungsspeicher, 170 ms bei 48 kHz
        self.buf = np.zeros(self.size, dtype=np.float32)
        self.pos = 0                             # Schreibposition (läuft fortlaufend)
        self.lp = 0.0                            # Zustand des Tiefpasses für die Präsenzanhebung (für lfilter)
        self.alpha = float(np.exp(-2 * np.pi * 1200 / sr))
        s = self.strength
        self.presence = 10 ** (self.PRESENCE_DB * min(s, 2.0) / 20) - 1   # Anteil der Höhen, der dazukommt
        self.centre = self.CENTRE * min(s, 2.5)   # Kopie in der Mitte: hörbare Dopplung, auch in Mono
        self.side = self.SIDE * min(s, 2.5)       # Kopie nur im Stereo-Unterschied: Breite
        # Über 1,5 hinaus: kurze metallische Kopien (5 und 9 ms), die nach Lautsprecher/Maschine klingen
        self.metal = 0.45 * max(0.0, s - 1.5)
        self.gain = (1.0 / np.sqrt(1.0 + self.centre ** 2 + self.side ** 2 + 2 * self.metal ** 2)
                     / (1.0 + 0.35 * self.presence))

    def _tap(self, idx: np.ndarray, delay: np.ndarray) -> np.ndarray:
        """Liest den Speicher ``delay`` Abtastwerte in der Vergangenheit, zwischen zwei Werten gemittelt."""
        at = idx - delay
        i0 = np.floor(at).astype(np.int64)
        frac = (at - i0).astype(np.float32)
        return self.buf[i0 % self.size] * (1 - frac) + self.buf[(i0 + 1) % self.size] * frac

    def process(self, x: np.ndarray) -> np.ndarray:
        """Mono (float32, -1 bis 1) hinein, Stereo ``[n, 2]`` heraus."""
        n = len(x)
        if self.strength <= 0 or n == 0:
            return np.stack([x, x], axis=1)
        if n > 2048:  # lange Stücke blockweise, sonst überschreibt sich der Verzögerungsspeicher selbst
            return np.concatenate([self.process(x[i:i + 2048]) for i in range(0, n, 2048)])
        # Präsenz: Anteil oberhalb von etwa 1,2 kHz anheben (einpoliger Tiefpass, Rest sind die Höhen)
        a = self.alpha
        low, zi = lfilter([1 - a], [1.0, -a], x, zi=[self.lp])
        self.lp = float(zi[0])
        dry = (x + self.presence * (x - low)).astype(np.float32)
        idx = self.pos + np.arange(n, dtype=np.float64)
        self.buf[(self.pos + np.arange(n)) % self.size] = dry
        t = idx / self.sr
        ms = self.sr / 1000.0
        centre = self._tap(idx, np.full(n, 20.0 * ms))  # feste 20 ms wie in der Vorlage
        side = self._tap(idx, (13.0 + 1.4 * np.sin(2 * np.pi * 0.23 * t + 1.7)) * ms)
        self.pos += n
        mid = dry + self.centre * centre
        if self.metal > 0:
            mid = mid + self.metal * (self._tap(idx, np.full(n, 5.0 * ms)) - self._tap(idx, np.full(n, 9.0 * ms)))
        left = (mid + self.side * side) * self.gain
        right = (mid - self.side * side) * self.gain
        return np.stack([left, right], axis=1).astype(np.float32)
