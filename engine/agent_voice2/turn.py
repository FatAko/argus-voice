"""Ist der Nutzer fertig? Klang (Smart Turn) und Wortlaut zusammen, für Deutsch und Englisch zugleich.

Die Sprache ist nicht eingestellt: Die Wortregeln beider Sprachen gelten, gewichtet nach der erkannten Sprache der
Äußerung (``langid``). Ergebnis von ``decide`` ist eine von drei Einschätzungen:

- ``done``: fertig. Ganze Fragen gelten sofort.
- ``likely``: klingt fertig, aber Denkpausen klingen oft genauso. Die Äußerung geht *vorläufig* an Claude
  (Claude denkt schon), bestätigt wird sie erst nach ``confirm_pause`` Stille. Spricht der Nutzer vorher weiter,
  wird sie zurückgezogen und mit der Fortsetzung neu eingereicht. So kostet die Geduld keine Antwortzeit.
  Kurzantworten („Ja.“, „Okay, danke.“) sind ebenfalls vorläufig, nur mit kürzerer Bestätigung (``short_confirm``):
  Auf ein „Ja,“ folgt oft noch „aber …“, und bis dahin dürfen keine Werkzeuge laufen.
- ``wait``: klar unfertig (endet auf „ähm“, „und“, „the“, ein Komma …): weiter zuhören, höchstens ``wait`` Sekunden.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .langid import detect

# Wörter, nach denen ein Satz praktisch nie zu Ende ist (Artikel, Präpositionen, Bindewörter, Füllwörter)
DANGLING_DE = {
    "ähm", "äh", "ehm", "öhm", "hm", "hmm", "mhm", "also", "und", "oder", "aber", "weil", "dass", "wenn", "ob",
    "denn", "sondern", "sowie", "mit", "für", "von", "vom", "zu", "zum", "zur", "in", "im", "an", "am", "auf",
    "aus", "bei", "beim", "über", "unter", "um", "ohne", "gegen", "bis", "nach", "vor", "der", "die", "das",
    "den", "dem", "des", "ein", "eine", "einen", "einem", "einer", "mein", "meine", "meinen", "dein", "deine",
    "hätte", "möchte", "würde", "wobei", "sodass", "sowohl", "entweder", "weder", "nämlich", "beziehungsweise",
}
DANGLING_EN = {
    "um", "uh", "uhm", "erm", "er", "ah", "hmm", "hm", "mhm", "and", "or", "but", "because", "cause", "the", "a",
    "an", "my", "your", "our", "their", "if", "whether", "than", "although", "unless", "whereas", "nor",
}
DANGLING_OK_ALONE = {"also", "hm", "hmm", "mhm", "ah"}  # allein ein ganzer Beitrag („Hm.“)
# halten nur kurze Äußerungen offen („Ich hätte gern …“, „I want to …“), am Ende ganzer Sätze aber normal
WEAK_DE = {"gern", "gerne", "bitte", "noch", "sehr", "ganz", "so", "dann", "jetzt", "mal"}
WEAK_EN = {"to", "like", "just", "with", "of", "for", "from", "about", "so", "then", "also", "maybe", "really",
           "very", "quite", "some", "any", "this", "these", "those", "into", "onto"}
# für sich vollständige Kurzantworten (Smart Turn ist bei Einwortsätzen unzuverlässig)
SHORT = {
    "ja", "nein", "doch", "okay", "ok", "danke", "bitte", "genau", "stimmt", "richtig", "klar", "gut", "super",
    "tschüss", "stopp", "stop", "halt", "weiter", "vielleicht", "gerne", "gern", "nö", "ne", "jo", "schön", "toll",
    "aha", "verstehe", "dankeschön", "moment", "warte", "nochmal", "perfekt", "passt", "läuft", "abbrechen", "fertig",
    "los", "mach", "machs", "cool", "vielen", "dank", "prima", "top", "sicher", "jawohl", "exakt", "eben",
    "yes", "no", "yeah", "yep", "yup", "nope", "thanks", "thank", "you", "sure", "right", "correct", "exactly",
    "great", "good", "fine", "perfect", "nice", "bye", "goodbye", "wait", "continue", "go", "ahead", "please",
    "maybe", "done", "cancel", "again", "sorry", "alright", "awesome", "absolutely", "enough", "hold", "pause",
    "true", "wow", "agreed", "indeed", "definitely", "certainly", "nah", "much", "got", "it", "that's", "sounds",
}
# Begrüßungen sind fast immer nur der Anfang („Hallo, kannst du …“)
GREETINGS = {"hello", "hi", "hey", "hallo", "servus", "moin", "hiya", "there", "claude", "na"}


def words_of(text: str) -> list[str]:
    """Wörter einer Abschrift, klein; Zahlen zählen als Wörter („Setz den Timeout auf 30.“ endet nicht auf „auf“)."""
    return [w.strip("'") for w in re.findall(r"[a-zäöüß']+|\d+(?:[.,]\d+)?", text.lower().replace("’", "'"))
            if w.strip("'")]


# Diese Wörter halten einen Satz auch mit Schlusspunkt offen (Bindewörter, Füllwörter). Artikel, Präpositionen und
# Pronomen dagegen beenden im Deutschen oft ganze Sätze („Führ die Tests aus.“, „Ja, mach das.“, „Wo ist er?“).
STRONG_DANGLING = {"und", "oder", "aber", "weil", "dass", "denn", "sondern", "wenn", "ob", "ähm", "äh", "ehm", "öhm",
                   "and", "or", "but", "because", "cause", "if", "um", "uh", "uhm", "erm"}


@dataclass
class TurnRules:
    threshold: float = 0.5  # Smart-Turn-Wahrscheinlichkeit für „klingt fertig“
    wait_dangling: float = 2.8  # Satz endet auf „ähm“, „und“, „the“ …
    wait_incomplete: float = 1.6  # klingt klar unfertig (Komma, Auslassung, sehr niedriges p)
    wait_unsure: float = 0.8  # Smart Turn unsicher (p zwischen 0,2 und threshold)
    wait_greeting: float = 0.6  # nur „Hallo“: kurz auf die Fortsetzung warten
    confirm_pause: float = 1.0  # so lange Stille bestätigt eine vorläufige Äußerung
    short_confirm: float = 0.6  # Bestätigung einer Kurzantwort („Ja.“, „Danke.“)


def is_short_answer(text: str) -> bool:
    w = words_of(text)
    return 0 < len(w) <= 3 and all(x in SHORT for x in w)


def decide(p_complete: float, text: str, rules: TurnRules, lang_hint: str = "de") -> tuple[str, float]:
    """(Einschätzung, Wartezeit): ('done', 0) | ('likely', confirm_pause) | ('wait', Sekunden)."""
    words = words_of(text)
    if not words:
        return "wait", rules.wait_incomplete
    lang = detect(text, lang_hint)
    fillers = {"um", "uh", "uhm", "erm", "ähm", "äh", "ehm", "öhm", "hm", "hmm", "mhm"}
    dangling = DANGLING_DE | fillers if lang == "de" else DANGLING_EN | fillers | {"und"}
    weak = WEAK_DE if lang == "de" else WEAK_EN
    last = words[-1]
    stripped = text.rstrip()
    if stripped.endswith(("...", "…", ",", ";", ":", "-")):
        return "wait", rules.wait_incomplete
    if len(words) <= 2 and all(w in GREETINGS for w in words):
        return "wait", rules.wait_greeting
    if len(words) <= 3 and all(w in SHORT for w in words):
        return "likely", rules.short_confirm
    question = stripped.endswith(("?", "!"))
    if stripped.endswith("?") and len(words) >= 2 and last not in STRONG_DANGLING:
        return "done", 0.0  # Parakeet setzt ein Fragezeichen nur, wenn es eine Frage gehört hat („Wie heiße ich?“)
    if question and len(words) >= 4:
        return "done", 0.0  # eine ganze Aufforderung, egal womit sie endet
    closed = stripped.endswith((".", "!", "?")) and p_complete >= rules.threshold
    if last in dangling and not (len(words) <= 2 and last in DANGLING_OK_ALONE) and not (closed and last not in STRONG_DANGLING):
        return "wait", rules.wait_dangling
    if last in weak and 2 < len(words) <= (4 if last == "mal" else 3) and not question:
        return "wait", rules.wait_dangling
    if p_complete >= rules.threshold:
        return "likely", rules.confirm_pause
    if question and len(words) >= 2:
        return "likely", rules.confirm_pause
    if stripped.endswith(".") and len(words) >= 3 and p_complete >= 0.15:
        return "likely", rules.confirm_pause
    if p_complete < 0.1:
        # Der Klang sagt fast sicher „unfertig“ (Stimme bleibt oben, bricht mitten im Satz ab). Dem Wortlaut ist dann
        # nicht zu trauen: Parakeet ergänzt abgebrochene Sätze manchmal („I would like“ → „I would like to do that.“).
        return "wait", rules.wait_dangling
    return "wait", rules.wait_unsure if p_complete >= 0.2 else rules.wait_incomplete


# ------------------------------------------------------------------------------------------ Stopp-Befehle
_STOP_KEYS = {"stopp", "stop", "halt", "warte", "wart", "moment", "abbrechen", "abbruch", "ruhe", "still",
              "aufhören", "cancel", "reicht", "genug", "wait", "hold", "pause", "enough", "quiet", "silence",
              "shush", "shh", "abort", "nevermind"}
_STOP_FILLER = {"mal", "bitte", "kurz", "doch", "jetzt", "sofort", "eben", "einen", "eine", "sekunde", "augenblick",
                "okay", "ok", "nein", "ne", "das", "es", "schon", "danke", "du", "hör", "auf", "sei", "brich", "ab",
                "hey", "oh", "ach", "so", "erst", "it", "please", "just", "a", "second", "sec", "minute", "no", "that",
                "that's", "is", "on", "now", "right", "for", "one", "there", "talking", "be", "you", "can", "could",
                "already", "sorry", "uh", "um", "thanks", "thank", "alright", "all", "then", "me", "let", "think", "bit",
                "never", "mind", "shut", "up", "real", "quick", "claude", "äh", "ähm", "öhm", "ehm", "hm", "hmm", "na",
                "naja", "also", "ja", "jetzt", "bitte", "mal"}


def _sound_key(word: str) -> str:
    """Grobe Lautform eines Worts: ähnliche Konsonanten zusammengelegt, Doppelbuchstaben einfach."""
    w = word.replace("sch", "s").replace("sh", "s")
    w = w.translate(str.maketrans({"c": "s", "z": "s", "f": "p", "b": "p", "d": "t", "v": "p", "w": "p"}))
    out: list[str] = []
    for ch in w:
        if not out or out[-1] != ch:
            out.append(ch)
    return "".join(out)


def sounds_like_stop(text: str) -> bool:
    """Ein einzelnes Wort, das wie „Stopp“, „Stop“ oder „Halt“ klingt. Unter Lautsprecher-Echo verhört sich Parakeet
    bei einem kurzen Wort gelegentlich in eine andere seiner 25 Sprachen („čtof“, „Stob“); nur beim Reinreden genutzt."""
    import unicodedata

    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    w = re.findall(r"[a-z]+", plain)
    return len(w) == 1 and 3 <= len(w[0]) <= 8 and _sound_key(w[0]) in {"stop", "halt"}


def is_stop_command(text: str) -> bool:
    """„Stopp“, „Warte mal kurz“, „Das reicht“, „Hold on“, „Never mind“: nur Halt- und Füllwörter, mindestens ein
    Haltwort. „Stopp den Server“ oder „Stop the build“ sind dagegen Bitten an Claude."""
    w = words_of(text)
    if not w or len(w) > 7:
        return False
    joined = " ".join(w)
    has_key = any(x in _STOP_KEYS for x in w) or "never mind" in joined or "shut up" in joined or \
        ("hör" in w and "auf" in w) or ("brich" in w and "ab" in w)
    if not has_key:
        return False
    return all(x in _STOP_KEYS or x in _STOP_FILLER for x in w)
