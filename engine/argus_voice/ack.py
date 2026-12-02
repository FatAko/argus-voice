"""Instant acknowledgement: a short "Okay." while Claude is still thinking.

From the end of the utterance to its own first word, Claude Code usually takes more than a second. People bridge such
a gap with a short sound. The voice does this with a precomputed clip in the language of the utterance.

Each phrase is precomputed in several takes; the take kept is the one that Parakeet recognizes word for word and
whose length is the most natural (short texts are the hardest for speech synthesis: this selection catches outliers).
The clips are kept in the state folder, per voice, and at the next start they are only loaded.

No acknowledgement for very short utterances ("ja", "danke"), for stop commands, and not when the model has recently
been answering fast enough by itself (then it would only be in the way).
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

# Bump on changes to the voice, silence gate, level or stop logic: old clips are then computed again.
PIPELINE = "v6-checked-takes"

PHRASES = {
    "de": {"task": ["Okay.", "Mach ich.", "Alles klar.", "Klar."], "question": ["Moment.", "Hm, mal sehen.", "Moment, ich schau."],
           "noted": ["Notiert.", "Okay, notiert."]},
    "en": {"task": ["Okay.", "On it.", "Sure.", "Got it."], "question": ["One moment.", "Hm, let me see.", "Let me check."],
           "noted": ["Noted.", "Okay, noted."]},
}
# Short phrases that replies often begin with: precomputed and checked, because short texts are the hardest for
# speech synthesis (otherwise a voice may add invented syllables after one or two words).
SHORT_PHRASES = {
    "de": ["Okay.", "Klar.", "Ja.", "Nein.", "Gern.", "Gerne.", "Alles klar.", "Verstanden.", "Super.", "Genau.",
           "Stimmt.", "Danke.", "Gern geschehen.", "Fertig.", "Erledigt.", "Kein Problem.", "Gute Frage.", "Ich höre.",
           "Ja, genau.", "Okay, verstanden."],
    "en": ["Okay.", "Sure.", "Yes.", "No.", "Got it.", "Alright.", "Great.", "Exactly.", "Right.", "Thanks.",
           "You're welcome.", "Done.", "No problem.", "Of course.", "Good question.", "I'm listening.", "Sure thing.",
           "Yes, exactly.", "Okay, got it."],
}


# How Parakeet tends to mishear single short words without context (the sound itself is right)
_ASR_SAME = {"yeah": "ja", "yah": "ja", "ya": "ja", "gerne": "gern", "okey": "okay", "ok": "okay"}


def words_close(heard: str, phrase: str) -> bool:
    """Did Parakeet essentially hear the phrase? Same number of words; a single word without context always passes
    (Parakeet often guesses then: "Ja" → "Yeah", "Gern" → "Again"), otherwise at most one word may differ slightly
    ("committe" → "commit"). Extra or missing words never pass."""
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
    """Why a take may not go into the phrase cache, or None.

    - Parakeet does not hear the phrase (missing, wrong or extra words; known mix-ups do not count).
    - After a pause of more than 0.3 s another sound follows: speech synthesis sometimes appends a made-up word to a
      short phrase, and Parakeet does not always transcribe it as a word ("Ich höre. ... espier").
    """
    if not words_close(heard, phrase):
        return "wording"
    hop = max(1, int(0.01 * rate))
    if len(audio) < 2 * hop:
        return "empty"
    frames = audio[: len(audio) // hop * hop].reshape(-1, hop)
    loud = 20 * np.log10(np.sqrt(np.mean(frames ** 2, axis=1)) + 1e-9) > -45.0
    idx = np.flatnonzero(loud)
    if not len(idx):
        return "silent"
    gaps = np.diff(idx)
    for i, g in enumerate(gaps):
        if g > 30:  # more than 0.3 s of silence ...
            after = idx[i + 1:]
            if len(after) >= 6:  # ... followed by at least 60 ms of sound
                return "sound after pause"
    return None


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
    """'task', 'question' or None (no acknowledgement)."""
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
        self._index: dict[tuple[str, str], np.ndarray] = {}  # (language, phrase_key) -> sound
        self.made = 0  # phrases newly computed in this run
        self.progress = progress  # callback per newly computed phrase (setup)
        self._cycle = {key: itertools.cycle(v) for lang, d in PHRASES.items() for key, v in
                       ((f"{lang}:{k}", lst) for k, lst in d.items())}
        self.recent_latency: list[float] = []  # end of speech to Claude's first sound, recent rounds
        self.ready = threading.Event()
        # The phrase cache (acknowledgements, short phrases, tool announcements) is always loaded; ``enabled`` only
        # switches off the acknowledgements themselves.
        threading.Thread(target=self._prepare, name="ack", daemon=True).start()

    def _cache_path(self, lang: str, phrase: str) -> Path | None:
        if not self.state_dir:
            return None
        key = hashlib.sha1(f"{PIPELINE}|{self.voice.name}|{lang}|{phrase}".encode()).hexdigest()[:16]
        return self.state_dir / "phrases" / f"{key}.npy"

    def _best_take(self, phrase: str, lang: str) -> np.ndarray:
        """Up to ``takes`` takes, three more if needed; only flawless ones count (``clip_problem``). If there is none,
        the phrase stays out of the cache (empty array) and is spoken live in the conversation."""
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
        return min(good, key=lambda t: abs(len(t) - med))  # the take with the most typical length

    def _add(self, lang: str, phrase: str, audio: np.ndarray) -> None:
        self.clips[(lang, phrase)] = audio
        self._index[(lang, phrase_key(phrase))] = audio

    def _prepare(self) -> None:
        try:
            for lang in [l for l in PHRASES if l in getattr(self.voice, "languages", lambda: ["de", "en"])()]:
                lists = list(PHRASES[lang].values()) + [SHORT_PHRASES.get(lang, [])]
                for phrases in lists:
                    for phrase in phrases:
                        if (lang, phrase) in self.clips:
                            continue
                        path = self._cache_path(lang, phrase)
                        if path and path.exists():
                            self._add(lang, phrase, np.load(path))
                            continue
                        audio = self._best_take(phrase, lang).astype(np.float32)
                        self._add(lang, phrase, audio)  # empty: no flawless take, spoken live
                        self.made += 1
                        if self.progress is not None:
                            self.progress(lang, phrase)
                        if path:
                            path.parent.mkdir(parents=True, exist_ok=True)
                            np.save(path, audio)
        finally:
            self.ready.set()

    def choose(self, text: str, lang: str, busy: bool = False, interrupted: bool = False) -> str | None:
        """The acknowledgement for an utterance, or None."""
        if not self.enabled:
            return None
        if busy and not interrupted:
            return self._next_phrase(lang, "noted")
        kind = classify(text, lang)
        if kind is None:
            return None
        # if the model recently answered fast every time (under 0.9 s), an acknowledgement tends to get in the way
        if len(self.recent_latency) >= 3 and max(self.recent_latency[-3:]) < 0.9:
            return None
        return self._next_phrase(lang, kind)

    def _next_phrase(self, lang: str, kind: str) -> str | None:
        """The next phrase of a kind in turn that has a checked clip; phrases without one are skipped."""
        for _ in range(len(PHRASES.get(lang, {}).get(kind, ()))):
            phrase = next(self._cycle[f"{lang}:{kind}"])
            if len(self.clips.get((lang, phrase), ())):
                return phrase
        return None

    def clip(self, phrase: str, lang: str) -> np.ndarray | None:
        return self.clips.get((lang, phrase))

    def short_clip(self, text: str, lang: str) -> np.ndarray | None:
        """A precomputed phrase (short phrase, acknowledgement, tool announcement) that matches ``text`` word for word
        (punctuation and case do not matter), else None."""
        key = phrase_key(text)
        if not key or len(key.split()) > 8:
            return None
        audio = self._index.get((lang, key))
        return audio if audio is not None and len(audio) else None

    def rate(self, lang: str) -> int:
        return self.voice.sample_rate
