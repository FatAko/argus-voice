"""Where the measurement data lives: outside the repository.

Claude Code copies a locally installed plugin completely into its cache, including files git ignores. Recordings,
quality models and run logs (several hundred MB) therefore live under ``~/.claude/argus-voice`` (movable with
``ARGUS_VOICE_HOME``). The repository keeps the inputs (``bench/corpus``) and the results the report is built from
(``bench/results``).
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "bench" / "corpus"
RESULTS = ROOT / "bench" / "results"

DATA = Path(os.environ.get("ARGUS_VOICE_HOME") or Path.home() / ".claude" / "argus-voice").expanduser()
TEST_CLIPS = DATA / "test-clips"  # spoken test utterances (self test, end-to-end run)
MODELS = DATA / "bench-models"  # quality models (UTMOS, DNSMOS, SpeechBrain)
RUNS = DATA / "runs"  # end-to-end runs with Claude Code


def candidates(corpus: str = "sentences") -> Path:
    """Folder of the recordings per voice for a corpus (``sentences``: voice bench, ``thorsten``: accent measure)."""
    return DATA / ("candidates" if corpus == "sentences" else f"candidates-{corpus}")


def load_corpus(name: str = "sentences") -> list[dict]:
    import json

    return json.loads((CORPUS / f"{name}.json").read_text(encoding="utf-8"))["sentences"]
