"""Wo die Messdaten liegen: außerhalb des Plugin-Ordners.

Claude Code kopiert ein lokal installiertes Plugin vollständig in seinen Cache, auch Dateien, die Git ignoriert. Die
Kandidaten-Aufnahmen des Prüfstands (einige Hundert MB) liegen deshalb unter ``~/.claude/argus-voice`` (mit
``ARGUS_VOICE_HOME`` verlegbar), im Repository nur die ausgewählten Hörproben (``samples/``).
"""
from __future__ import annotations

import os
from pathlib import Path

MESSDATEN = Path(os.environ.get("ARGUS_VOICE_HOME") or Path.home() / ".claude" / "argus-voice").expanduser()


def kandidaten(corpus: str = "saetze") -> Path:
    """Ordner der Kandidaten-Aufnahmen eines Korpus (``saetze``: Prüfstand, ``thorsten``: Akzentmessung)."""
    return MESSDATEN / ("kandidaten" if corpus == "saetze" else f"kandidaten-{corpus}")
