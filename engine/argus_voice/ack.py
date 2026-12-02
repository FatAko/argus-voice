"""Sofort-Quittung: ein kurzes „Okay.“, während Claude noch nachdenkt.

Claude Code braucht vom Ende der Äußerung bis zum ersten eigenen Wort meist über eine Sekunde. Menschen überbrücken
so etwas mit einem kurzen Laut. Die Stimme tut das mit einem vorberechneten Clip in der Sprache der Äußerung.

Vorberechnet wird je Satz in mehreren Takes; behalten wird der Take, den Parakeet wortgetreu wiedererkennt und der
am natürlichsten lang ist (kurze Texte sind für Sprachsynthese am schwierigsten: Ausreißer fängt diese Auswahl ab).
Die Clips liegen im Zustandsordner, je Stimme, und werden beim nächsten Start nur geladen.

Keine Quittung bei sehr kurzen Äußerungen („ja“, „danke“), bei Stopp-Befehlen, und nicht, wenn das Modell in letzter
Zeit selbst schnell genug antwortet (dann wäre sie nur im Weg).
"""
from __future__ import annotations

import hashlib
import itertools
import re
import statistics
import threading
from pathlib import Path

import numpy as np

from .turn import is_short_answer, words_of

# Bei Änderungen an Stimme, Stille-Gate, Pegel oder Stopp-Logik erhöhen: alte Clips werden dann neu berechnet.
PIPELINE = "v5-kurz-stopp-gepruefte-takes"

PHRASES = {
    "de": {"task": ["Okay.", "Mach ich.", "Alles klar.", "Klar."], "question": ["Moment.", "Hm, mal sehen.", "Moment, ich schau."],
           "noted": ["Notiert.", "Okay, notiert."]},
    "en": {"task": ["Okay.", "On it.", "Sure.", "Got it."], "question": ["One moment.", "Hm, let me see.", "Let me check."],
           "noted": ["Noted.", "Okay, noted."]},
}
# Kurzsätze, mit denen Antworten oft beginnen: vorberechnet und geprüft, weil kurze Texte für Sprachsynthese am
# schwierigsten sind (ZONOS3 spricht nach ein, zwei Wörtern sonst gern erfundene Silben weiter).
SHORT_PHRASES = {
    "de": ["Okay.", "Klar.", "Ja.", "Nein.", "Gern.", "Gerne.", "Alles klar.", "Verstanden.", "Super.", "Genau.",
           "Stimmt.", "Danke.", "Gern geschehen.", "Fertig.", "Erledigt.", "Kein Problem.", "Gute Frage.", "Ich höre.",
           "Ja, genau.", "Okay, verstanden."],
    "en": ["Okay.", "Sure.", "Yes.", "No.", "Got it.", "Alright.", "Great.", "Exactly.", "Right.", "Thanks.",
           "You're welcome.", "Done.", "No problem.", "Of course.", "Good question.", "I'm listening.", "Sure thing.",
           "Yes, exactly.", "Okay, got it."],
}


# Wie Parakeet einzelne kurze Wörter ohne Zusammenhang gern verhört (der Ton ist dabei richtig)
_ASR_SAME = {"yeah": "ja", "yah": "ja", "ya": "ja", "gerne": "gern", "okey": "okay", "ok": "okay"}


def words_close(heard: str, phrase: str) -> bool:
    """Hat Parakeet im Wesentlichen den Satz gehört? Gleich viele Wörter; ein einzelnes Wort ohne Zusammenhang zählt
    immer (Parakeet rät dann oft: „Ja“ → „Yeah“, „Gern“ → „Again“), sonst darf höchstens ein Wort leicht abweichen
    („committe“ → „commit“). Angehängte oder fehlende Wörter zählen nie."""
    import difflib

    a = [_ASR_SAME.get(w, w) for w in words_of(heard)]
    b = [_ASR_SAME.get(w, w) for w in words_of(phrase)]
    if a == b:
        return True
    if len(a) != len(b):
        return False
    if len(b) == 1:
        return True
    diff = [(x, y) for x, y in zip(a, b) if x != y]
    return len(diff) == 1 and difflib.SequenceMatcher(None, diff[0][0], diff[0][1]).ratio() >= 0.6


def clip_problem(audio: np.ndarray, rate: int, phrase: str, heard: str) -> str | None:
    """Warum ein Take nicht in den Vorrat darf, oder None.

    - Parakeet hört nicht den Satz (fehlende, falsche oder angehängte Wörter; bekannte Verwechsler zählen nicht).
    - Nach einer Pause von mehr als 0,3 s kommt noch ein Laut: ZONOS3 hängt nach kurzen Sätzen manchmal ein Fantasie-
      wort an, das Parakeet nicht immer als Wort mitschreibt („Ich höre. … espier“).
    """
    if not words_close(heard, phrase):
        return "Wortlaut"
    hop = max(1, int(0.01 * rate))
    if len(audio) < 2 * hop:
        return "leer"
    frames = audio[: len(audio) // hop * hop].reshape(-1, hop)
    loud = 20 * np.log10(np.sqrt(np.mean(frames ** 2, axis=1)) + 1e-9) > -45.0
    idx = np.flatnonzero(loud)
    if not len(idx):
        return "stumm"
    gaps = np.diff(idx)
    for i, g in enumerate(gaps):
        if g > 30:  # mehr als 0,3 s Stille …
            after = idx[i + 1:]
            if len(after) >= 6:  # … und danach noch mindestens 60 ms Ton
                return "Laut nach Pause"
    return None


def narration_phrases(lang: str) -> list[str]:
    """Die festen Werkzeug-Ansagen (ohne Dateinamen) einer Sprache, für den geprüften Vorrat."""
    from .narrate import P

    i = 0 if lang == "de" else 1
    seen: list[str] = []
    for pair in P.values():
        text = pair[i]
        if "{" not in text and text not in seen:
            seen.append(text)
    return seen


def phrase_key(text: str) -> str:
    return " ".join(re.findall(r"[a-zäöüß']+", text.lower()))


_REQUEST_DE = re.compile(r"^(?:kannst du|könntest du|würdest du|bitte|mach|mache|erstell|erstelle|lösch|lösche|starte?|"
                         r"zeig|zeige|öffne|schreib|schreibe|änder|ändere|füg|füge|prüf|prüfe|teste?|bau|baue|schau|guck|"
                         r"lies|räum|commit|push|installier|benenn|verschieb|kopier|such|suche|finde?|lass|führ|nimm|"
                         r"setz|stell|richte?|hol|schick|sende?)\b", re.I)
_REQUEST_EN = re.compile(r"^(?:can you|could you|would you|will you|please|make|create|delete|remove|start|run|show|open|"
                         r"write|change|add|fix|check|test|build|look|read|clean|commit|push|install|update|rename|move|"
                         r"copy|search|find|let's|go|put|set|get|send|explain|summari[sz]e|list|give|tell|implement|"
                         r"refactor|edit|undo|revert|merge|rebase|pull|fetch|generate|draft|prepare|review|replace)\b", re.I)
_QWORDS = {"was", "wie", "warum", "wieso", "weshalb", "wo", "wann", "wer", "welche", "welcher", "welches", "wohin",
           "woher", "wozu", "womit", "worum", "wofür", "gibt", "ist", "sind", "hast", "hat", "what", "what's", "how",
           "why", "where", "when", "who", "which", "is", "are", "was", "were", "do", "does", "did", "have", "has",
           "should", "will", "would", "any"}


def classify(text: str, lang: str) -> str | None:
    """'task', 'question' oder None (keine Quittung)."""
    w = words_of(text)
    if len(w) < 2 or is_short_answer(text):
        return None
    if (_REQUEST_EN if lang == "en" else _REQUEST_DE).match(text.strip()):
        return "task"
    if text.rstrip().endswith("?") or w[0] in _QWORDS:
        return "question"
    return "task"


class Acknowledger:
    def __init__(self, voice, asr=None, state_dir: Path | None = None, enabled: bool = True, takes: int = 3,
                 progress=None):
        self.voice = voice
        self.asr = asr
        self.enabled = enabled
        self.takes = takes
        self.state_dir = state_dir
        self.clips: dict[tuple[str, str], np.ndarray] = {}
        self._index: dict[tuple[str, str], np.ndarray] = {}  # (Sprache, phrase_key) -> Ton
        self.made = 0  # in diesem Lauf neu berechnete Sätze
        self.progress = progress  # Rückmeldung je neu berechnetem Satz (Einrichtung)
        self._cycle = {key: itertools.cycle(v) for lang, d in PHRASES.items() for key, v in
                       ((f"{lang}:{k}", lst) for k, lst in d.items())}
        self.recent_latency: list[float] = []  # Sprechende bis erster Ton von Claude, letzte Runden
        self.ready = threading.Event()
        # Der Vorrat (Quittungen, Kurzsätze, Werkzeug-Ansagen) wird immer geladen; ``enabled`` schaltet nur die
        # Quittungen selbst ab.
        threading.Thread(target=self._prepare, name="ack", daemon=True).start()

    def _cache_path(self, lang: str, phrase: str) -> Path | None:
        if not self.state_dir:
            return None
        key = hashlib.sha1(f"{PIPELINE}|{self.voice.name}|{lang}|{phrase}".encode()).hexdigest()[:16]
        return self.state_dir / "quittungen" / f"{key}.npy"

    def _best_take(self, phrase: str, lang: str) -> np.ndarray:
        """Bis zu ``takes`` Takes, bei Bedarf drei weitere; nur einwandfreie zählen (``clip_problem``). Gibt es keinen,
        bleibt der Satz aus dem Vorrat (leeres Array) und wird im Gespräch live gesprochen."""
        if self.asr is None:
            takes = [self.voice.synthesize(phrase, lang) for _ in range(self.takes)]
            takes = [t for t in takes if len(t)]
            return takes[0] if takes else np.zeros(0, dtype=np.float32)
        import soxr

        rate = self.rate(lang)
        good: list[np.ndarray] = []
        for attempt in range(self.takes + 3):
            if attempt >= self.takes and good:
                break
            t = self.voice.synthesize(phrase, lang)
            if not len(t):
                continue
            heard = self.asr.transcribe(soxr.resample(t, rate, 16000).astype(np.float32)).text
            if clip_problem(t, rate, phrase, heard) is None:
                good.append(t)
        if not good:
            return np.zeros(0, dtype=np.float32)
        med = statistics.median(len(t) for t in good)
        return min(good, key=lambda t: abs(len(t) - med))  # der Take mit der typischsten Länge

    def _add(self, lang: str, phrase: str, audio: np.ndarray) -> None:
        self.clips[(lang, phrase)] = audio
        self._index[(lang, phrase_key(phrase))] = audio

    def _prepare(self) -> None:
        try:
            for lang in [l for l in PHRASES if l in getattr(self.voice, "languages", lambda: ["de", "en"])()]:
                lists = list(PHRASES[lang].values()) + [SHORT_PHRASES.get(lang, []), narration_phrases(lang)]
                for phrases in lists:
                    for phrase in phrases:
                        if (lang, phrase) in self.clips:
                            continue
                        path = self._cache_path(lang, phrase)
                        if path and path.exists():
                            self._add(lang, phrase, np.load(path))
                            continue
                        audio = self._best_take(phrase, lang).astype(np.float32)
                        self._add(lang, phrase, audio)  # leer: kein einwandfreier Take, wird live gesprochen
                        self.made += 1
                        if self.progress is not None:
                            self.progress(lang, phrase)
                        if path:
                            path.parent.mkdir(parents=True, exist_ok=True)
                            np.save(path, audio)
        finally:
            self.ready.set()

    def choose(self, text: str, lang: str, busy: bool = False, interrupted: bool = False) -> str | None:
        """Die Quittung für eine Äußerung, oder None."""
        if not self.enabled:
            return None
        if busy and not interrupted:
            phrase = next(self._cycle[f"{lang}:noted"])
            return phrase if len(self.clips.get((lang, phrase), ())) else None
        kind = classify(text, lang)
        if kind is None:
            return None
        # antwortet das Modell zuletzt durchweg schnell (unter 0,9 s), stört eine Quittung eher
        if len(self.recent_latency) >= 3 and max(self.recent_latency[-3:]) < 0.9:
            return None
        phrase = next(self._cycle[f"{lang}:{kind}"])
        return phrase if len(self.clips.get((lang, phrase), ())) else None

    def clip(self, phrase: str, lang: str) -> np.ndarray | None:
        return self.clips.get((lang, phrase))

    def short_clip(self, text: str, lang: str) -> np.ndarray | None:
        """Ein vorberechneter Satz (Kurzsatz, Quittung, Werkzeug-Ansage), der wortgleich zu ``text`` passt
        (Satzzeichen und Groß/klein egal), sonst None."""
        key = phrase_key(text)
        if not key or len(key.split()) > 8:
            return None
        audio = self._index.get((lang, key))
        return audio if audio is not None and len(audio) else None

    def rate(self, lang: str) -> int:
        return self.voice.rate_for(lang) if hasattr(self.voice, "rate_for") else self.voice.sample_rate
