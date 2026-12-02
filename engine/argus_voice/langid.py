"""Deutsch oder Englisch? Für einen Satz der Antwort oder eine Äußerung des Nutzers.

Der Sprachmodus ist zweisprachig: Parakeet erkennt, was gesprochen wird, und Claude antwortet in der Sprache des
Nutzers. Die Stimme muss je Satz wissen, in welcher Sprache sie ihn spricht (Aussprache, Zahlen, Satzmelodie).

Entschieden wird über Funktionswörter (Artikel, Pronomen, Hilfsverben, Präpositionen, Konjunktionen): Sie stehen in
fast jedem Satz, sind kurz und je Sprache eindeutig. Inhaltswörter zählen nicht, weil deutsche Sätze voller
englischer Fachwörter stecken („Ich habe den Pull Request gemergt“). Umlaute und ß sprechen für Deutsch. Ohne
klaren Befund (kurze Sätze wie „Okay.“ oder „Super!“) gilt die Sprache des Gesprächs (``fallback``).
"""
from __future__ import annotations

import re

_WORD = re.compile(r"[A-Za-zÄÖÜäöüß']+")

# Nur Wörter, die in der jeweils anderen Sprache nicht (oder kaum) als eigenes Wort vorkommen. Bewusst nicht dabei:
# „in“, „an“, „so“, „was“, „will“, „hat“, „die“ (engl. „to die“), „also“, „man“, „war“, „bitte“ ist eindeutig.
GERMAN = frozenset("""
der die des dem den das ein eine einer eines einem einen kein keine keinen keinem keiner
ich du er wir ihr sie mich dich mir dir uns euch ihm ihn ihnen sich mein meine dein deine sein seine unser euer
ist sind bin bist seid war waren wäre wären wird werden wurde wurden worden habe hast hat haben hatte hatten
kann kannst können konnte muss musst müssen soll sollst sollen sollte willst wollen möchte möchtest darf
und oder aber denn sondern weil dass ob wenn als wie wo wer wann warum wieso weshalb welche welcher welches
nicht nichts auch noch schon nur doch mal ja nein genau eben gerade gern gerne bitte danke vielleicht etwas
mit von zu zum zur für auf aus bei nach vor über unter zwischen durch gegen ohne um bis seit während wegen
hier dort da jetzt heute dann damit dabei dafür davon dazu darauf daran darüber darin deshalb trotzdem
alle alles viel viele mehr sehr ganz einfach immer wieder diese dieser dieses diesem diesen jede jeder jedes
gibt geht gehen macht machen kommt kommen sagen sagt sieh siehe schau weiß wissen glaube denke finde
klar prima ordnung stimmt richtig fertig erledigt
""".split())

ENGLISH = frozenset("""
the a this that these those there their they them he she his her its it's we our us you your you're i'm i've
i'd i'll i me my mine is are were be been being isn't aren't wasn't weren't do does did don't doesn't didn't
have has had haven't hasn't can can't could couldn't would wouldn't should shouldn't won't shall may might must
and or but because if then than that's what's what which who whom whose where when why how
not no yes yeah just only still already even really very much many more most some any every each
of to for on with at from by about into over under between through without after before during since until
here now today then there's let's let please thanks thank sure right alright done ready
get got go goes going make makes made see look think know say said tell want need like
""".split())

# Kommen in beiden Listen vor und entscheiden darum nichts.
_BOTH = GERMAN & ENGLISH


def score(text: str) -> tuple[int, int]:
    """(deutsche Hinweise, englische Hinweise) eines Textes."""
    de = en = 0
    for raw in _WORD.findall(text):
        w = raw.lower()
        if w in _BOTH:
            continue
        if re.search(r"[äöüß]", w):
            de += 1
        elif w in GERMAN:
            de += 1
        elif w in ENGLISH:
            en += 1
    return de, en


def detect(text: str, fallback: str = "de") -> str:
    """'de' oder 'en'. Bei Gleichstand oder zu wenig Hinweisen gilt ``fallback`` (die Sprache des Gesprächs)."""
    de, en = score(text)
    if de == en:
        return fallback
    # Ein einzelner Treffer gegen mehrere andere reicht nicht: „Ich habe den Build gestartet“ bleibt deutsch.
    if de > en:
        return "de" if de >= 1 else fallback
    return "en" if en >= 1 else fallback
