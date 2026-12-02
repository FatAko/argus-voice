"""Cross-check for argus_voice.normalize_de: new, tricky cases, independent of the builder's own tests.

Sources: the task (numbers in sentences, punctuation right next to numbers, several numbers in one sentence) and the
tests of the old project (agent-voice: test_normalize.py, test_english.py, test_chunker.py, test_speakable.py),
carried over to the new interface. Where the old project expected something other than the task, the task wins:

- Letters stay letters ("Plan B", "n", "V"); the old project wrote out letter names ("Plan Beh", "enn").
- Roman numerals after ruler names are read ("Heinrich V." -> "Heinrich der Fünfte"); the old project left them
  as they were.
- Markdown, emojis, links and list markers are removed by ``speakable``, not by the normalization.

The first block records the bugs that this cross-check found and that are fixed in the module; each comment says
what came out before.
"""
import re
import statistics
import time

import pytest

from argus_voice.normalize_de import normalize_de

# ---------------------------------------------------------------- Fixed bugs

FIXED = [
    # Capitalized sentence starts such as "Etwa", "Circa", "Rund" counted as a label ("Seite 1").
    ("Etwa 1 Stunde später", "Etwa eine Stunde später"),  # previously: "Etwa eins Stunde"
    ("Ca. 1 Stunde.", "Circa eine Stunde."),  # previously: "Circa eins Stunde."
    ("Rund 1 Million Menschen", "Rund eine Million Menschen"),  # previously: "Rund eins Million"
    ("Etwa 1/3 der Nutzer", "Etwa ein Drittel der Nutzer"),  # previously: "eins von drei der Nutzer"
    # Years after a capitalized time word or "Von" were read as a quantity.
    ("Ende 1989", "Ende neunzehnhundertneunundachtzig"),  # previously: "eintausendneunhundert…"
    ("Anfang 1850", "Anfang achtzehnhundertfünfzig"),
    ("Von 1850 bis 1900", "Von achtzehnhundertfünfzig bis neunzehnhundert"),
    ("Ca. 1850 wurde die Kirche gebaut.", "Circa achtzehnhundertfünfzig wurde die Kirche gebaut."),
    # A time with a dot after "ab/bis" became a date, and so did a decimal number after a preposition.
    ("Ab 8.10 Uhr", "Ab acht Uhr zehn"),  # previously: "Ab achten Oktober Uhr"
    ("Wir warten bis 9.05 Uhr.", "Wir warten bis neun Uhr fünf."),  # previously: "bis neunten Mai Uhr"
    ("nach 1.5 Jahren", "nach eins Punkt fünf Jahren"),  # previously: "nach ersten Mai Jahren"
    # An English decimal number with a unit after "um/bis/ab" became a time.
    ("bis 2.50 €", "bis zwei Euro fünfzig"),  # previously: "bis zwei Uhr fünfzig Euro"
    ("ab 1.25 GB", "ab eins Komma zwei fünf Gigabyte"),  # previously: "ab ein Uhr fünfundzwanzig GB"
    # Ordinal before "?", "!" or quotation marks: the dot stayed as a sentence end.
    ("Kommst du am 3.?", "Kommst du am dritten?"),  # previously: "am drei.?"
    ("Herzlichen Glückwunsch zum 30.!", "Herzlichen Glückwunsch zum dreißigsten!"),
    ("Er sagte: „der 3.“", "Er sagte: „der dritte“"),
    # Ordinal after which the sentence goes on (lowercase word, comma), or in "bzw." series.
    ("Verstappen wurde 2. hinter Hamilton.", "Verstappen wurde zweiter hinter Hamilton."),  # previously: "zwei. hinter"
    ("3. bzw. 4. Platz", "dritter beziehungsweise vierter Platz"),  # previously: "drei. beziehungsweise vier. Platz"
    ("1., 2. oder 3. Klasse", "erste, zweite oder dritte Klasse"),  # previously: "eins., zwei. oder drei. Klasse"
    # Fraction with a unit: the unit pass tore "1/2 kg" apart.
    ("1/2 kg Mehl", "ein halbes Kilogramm Mehl"),  # previously: "eins/zwei Kilogramm Mehl"
    ("3/4 l Milch", "drei Viertel Liter Milch"),  # previously: "drei/vier Liter Milch"
    ("½ l Milch", "ein halber Liter Milch"),  # previously: "ein halb l Milch"
    ("1½ kg", "eineinhalb Kilogramm"),  # previously: "eineinhalb kg"
    ("2½ h", "zweieinhalb Stunden"),
    # "halb" before a noun is an adjective.
    ("Nach 1/2 Stunde", "Nach einer halben Stunde"),  # previously: "Nach ein halb Stunde"
    ("Ich brauche 1/2 Tag.", "Ich brauche einen halben Tag."),
    ("½ Jahr", "ein halbes Jahr"),
    # Thousands separated by spaces (DIN 5008) were read digit by digit.
    ("100 000 Einwohner", "einhunderttausend Einwohner"),  # previously: "einhundert null null null"
    ("10 000 €", "zehntausend Euro"),  # narrow no-break space
    ("10 000–20 000 €", "zehntausend bis zwanzigtausend Euro"),  # previously: read as a phone number
    # Variable minus number (old project: "n+1 und n-1" -> "… plus eins und … minus eins").
    ("n+1 und n-1", "n plus eins und n minus eins"),  # previously: "n-eins"
    ("n-1 Vergleiche", "n minus eins Vergleiche"),  # previously: "n-eine Vergleiche"
    ("|V| − 1 Durchläufe", "|V| minus eins Durchläufe"),  # previously: "|V| − eine Durchläufe"
    # Weekdays in series.
    ("Mo. bis Fr. geöffnet", "Montag bis Freitag geöffnet"),  # previously: "Mo. bis Freitag"
    ("Mo., Mi. und Fr.", "Montag, Mittwoch und Freitag."),  # previously: "Montag, Mi. und Fr."
    # A slash between versions and years is not a fraction.
    ("Windows 10/11", "Windows zehn oder elf"),  # previously: "Windows zehn von elf"
    ("iOS 16/17", "iOS sechzehn oder siebzehn"),  # previously: "iOS sechzehn Siebzehntel"
    ("Saison 2024/25", "Saison zweitausendvierundzwanzig fünfundzwanzig"),  # previously: "… Fünfundzwanzigstel"
    ("Wintersemester 2025/2026", "Wintersemester zweitausendfünfundzwanzig zweitausendsechsundzwanzig"),
    # Time with a dot at the start of a range.
    ("Geöffnet 9.30–17 Uhr", "Geöffnet neun Uhr dreißig bis siebzehn Uhr"),  # previously: "neun Punkt dreißig bis …"
    # Scale with a thousands dot.
    ("Maßstab 1:25.000", "Maßstab eins zu fünfundzwanzigtausend"),  # previously: "eins:fünfundzwanzigtausend"
    # Emergency numbers are read digit by digit.
    ("Notruf 112", "Notruf eins eins zwei"),  # previously: "Notruf einhundertzwölf"
]


@pytest.mark.parametrize("text, expected", FIXED)
def test_fixed_bugs(text, expected):
    assert normalize_de(text) == expected


_MONTHS = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
           "November", "Dezember")


@pytest.mark.parametrize("text", [
    "zwischen 1.5 und 2.5 GB", "seit 2.5 Jahren", "für 1.5 Stunden", "bis 9.12 Uhr", "gegen 8.01 Uhr",
    "vor 7.05 Uhr", "in den 2.5 Jahren",
])
def test_decimal_point_and_time_after_preposition_are_not_dates(text):
    """Previously "1.5" or "9.12" after "zwischen/seit/bis/gegen" became a date ("ersten Mai", "neunten Dezember
    Uhr"). Whether a decimal number written the English way reads "Punkt" or "Komma" is not fixed by this test."""
    out = normalize_de(text)
    assert not any(month in out for month in _MONTHS), f"{text!r} -> {out!r}"
    assert re.search(r"[0-9]", out) is None, f"{text!r} -> {out!r}"


# ---------------------------------------------------------------- Boundaries of the fixes: nothing changes here

BOUNDARIES = [
    ("am 3.10 geht es los", "am dritten Oktober geht es los"),  # after "am" it stays a date
    ("bis zum 3.10.", "bis zum dritten Oktober."),
    ("0241 123 456", "null zwei vier eins, eins zwei drei, vier fünf sechs"),  # phone number, not thousands
    ("+49 241 123 456", "plus vier neun, zwei vier eins, eins zwei drei, vier fünf sechs"),
    ("Seite 1999", "Seite eintausendneunhundertneunundneunzig"),  # label, not a year
    ("1. installiere numpy", "eins. installiere numpy"),  # list item at the start of a line
    ("Update 1/2", "Update eins von zwei"),  # "Update" is not a product name
    ("Seite 1/2", "Seite eins von zwei"),
    ("Di und Do", "Di und Do"),  # without dots not reliably a weekday
    ("So. Jetzt geht's los.", "So. Jetzt geht's los."),
    ("2 Stunden plus 1 Stunde Pause", "zwei Stunden plus eine Stunde Pause"),  # not a calculation with a variable
    ("minus 1 Grad", "minus ein Grad"),
    ("Ich habe 3. Etwa 5 davon sind kaputt.", "Ich habe drei. Etwa fünf davon sind kaputt."),  # sentence end
    ("1/2 Mio. Nutzer", "eine halbe Million Nutzer"),
    ("1/1000 s", "ein Tausendstel Sekunde"),
    ("Die Quote liegt bei ⅓.", "Die Quote liegt bei einem Drittel."),
]


@pytest.mark.parametrize("text, expected", BOUNDARIES)
def test_boundaries_of_the_fixes(text, expected):
    assert normalize_de(text) == expected


# ---------------------------------------------------------------- Punctuation at numbers, several numbers in a sentence

SENTENCES = [
    ("Ich habe 3, du hast 5.", "Ich habe drei, du hast fünf."),
    ("Sind es 42?", "Sind es zweiundvierzig?"),
    ("(3)", "(drei)"),
    ("„42“", "„zweiundvierzig“"),
    ("Antwort: 42.", "Antwort: zweiundvierzig."),
    ("Es waren 3, 4 oder 5 Leute.", "Es waren drei, vier oder fünf Leute."),
    ("Von 10 Tests sind 8 grün und 2 rot.", "Von zehn Tests sind acht grün und zwei rot."),
    ("Das Paket wiegt 2 kg, kostet 15 € und kommt am 3.12.",
     "Das Paket wiegt zwei Kilogramm, kostet fünfzehn Euro und kommt am dritten Dezember."),
    ("Er belegte den 2. Platz.", "Er belegte den zweiten Platz."),
    ("Er belegte Platz 3.", "Er belegte Platz drei."),  # label, the dot ends the sentence
    ("Am 1., 2. und 3. Mai", "Am ersten, zweiten und dritten Mai"),
    ("Mittwoch, 18.11., 14 Uhr", "Mittwoch, achtzehnter November, vierzehn Uhr"),
    ("Im 1. Quartal 2026", "Im ersten Quartal zweitausendsechsundzwanzig"),
    ("Mitte des 19. Jahrhunderts", "Mitte des neunzehnten Jahrhunderts"),
    ("1848 begann die Revolution.", "achtzehnhundertachtundvierzig begann die Revolution."),
    ("Das Buch hat 1200 Seiten.", "Das Buch hat eintausendzweihundert Seiten."),
    ("Es sind 2.000.", "Es sind zweitausend."),
    ("Das kostet 1,50 €.", "Das kostet einen Euro fünfzig."),
    ("15 €/m²", "fünfzehn Euro pro Quadratmeter"),
    ("Die Fläche beträgt 120 m².", "Die Fläche beträgt einhundertzwanzig Quadratmeter."),
    ("Um 7:30 geht's los.", "Um sieben Uhr dreißig geht's los."),
    ("12:30:45", "zwölf Uhr dreißig und fünfundvierzig Sekunden"),
    ("Es steht 1:0.", "Es steht eins zu null."),
    ("Ihr 4. Album", "Ihr viertes Album"),
    ("Jeder 2. Deutsche", "Jeder zweite Deutsche"),
    ("Papst Benedikt XVI.", "Papst Benedikt der Sechzehnte."),
    ("Kapitel XII", "Kapitel zwölf"),
    ("a^2 + b^2 = c^2", "a hoch zwei plus b hoch zwei gleich c hoch zwei"),
    ("5² = 25", "fünf hoch zwei gleich fünfundzwanzig"),
    ("Die GPU hat 16 GB VRAM und 4 kHz.", "Die GPU hat sechzehn Gigabyte VRAM und vier Kilohertz."),
    ("Akku: 5000 mAh", "Akku: fünftausend Milliamperestunden"),
    ("Er ist 3x so schnell und 10-fach günstiger.", "Er ist dreimal so schnell und zehnfach günstiger."),
    ("Mit 1 kleinen Änderung", "Mit einer kleinen Änderung"),
    ("1 oder 2 Tage", "ein oder zwei Tage"),
    ("Option 1 oder 2", "Option eins oder zwei"),
    ("inkl. 19 % MwSt.", "inklusive neunzehn Prozent Mehrwertsteuer."),
    ("ca. 3 Mio. Einwohner", "circa drei Millionen Einwohner"),
    ("Äpfel, Birnen etc.", "Äpfel, Birnen et cetera."),
    ("Vgl. Abschnitt 2", "Vergleiche Abschnitt zwei"),
    ("Er kam min. 3 Mal", "Er kam mindestens drei Mal"),
    ("das min. Ergebnis", "das min. Ergebnis"),  # "min." only before numbers
    ("Tel.: 0800 1234567", "Telefon: null acht null null, eins zwei drei vier fünf sechs sieben"),
    ("Ruf mich an: 0171 2345678.", "Ruf mich an: null eins sieben eins, zwei drei vier fünf sechs sieben acht."),
]


@pytest.mark.parametrize("text, expected", SENTENCES)
def test_sentences_with_punctuation_and_several_numbers(text, expected):
    assert normalize_de(text) == expected


# ---------------------------------------------------------------- From the tests of the old project

OLD_PROJECT = [
    # test_normalize.py (cases the new tests do not have)
    ("1 t", "eine Tonne"),
    ("1 km", "ein Kilometer"),
    ("3 m³", "drei Kubikmeter"),
    ("1500 €", "eintausendfünfhundert Euro"),
    ("10 $", "zehn Dollar"),
    ("19,99 €", "neunzehn Euro neunundneunzig"),
    ("3.10.", "dritter Oktober."),
    ("Die Mauer fiel am 09.11.1989.", "Die Mauer fiel am neunten November neunzehnhundertneunundachtzig."),
    ("5 V Spannung", "fünf Volt Spannung"),
    ("Das wiederholst du V minus 1 mal.", "Das wiederholst du V minus eins mal."),
    ("f(x) = 2x + 1", "f(x) gleich zwei x plus eins"),
    # letters stay (the task; the old project wrote "emm", "ess", "ix")
    ("Der Buchstabe m und das s bleiben", "Der Buchstabe m und das s bleiben"),
    ("die x-Achse", "die x-Achse"),
    ("Das T-Shirt und die S-Bahn.", "Das T-Shirt und die S-Bahn."),
    ("Die E-Mail ist da.", "Die E-Mail ist da."),
    ("O(n log n)", "O(n log n)"),
    ("Hello, I am a robot.", "Hello, I am a robot."),
    ("Ich hab's dir gesagt, so geht's.", "Ich hab's dir gesagt, so geht's."),
    # test_chunker.py: sentences that the chunker passes on as a whole
    ("Der Termin ist am 14. November um 18 Uhr.", "Der Termin ist am vierzehnten November um achtzehn Uhr."),
    ("Sie wurde am 14.11.2026 geboren und kam auf den 3. Platz.",
     "Sie wurde am vierzehnten November zweitausendsechsundzwanzig geboren und kam auf den dritten Platz."),
    ("Das geht z. B. so und kostet ca. 5 Euro.", "Das geht zum Beispiel so und kostet circa fünf Euro."),
    ("17 % von 3.000 € sind 510 €.", "siebzehn Prozent von dreitausend Euro sind fünfhundertzehn Euro."),
    ("Du nimmst 1 % und multiplizierst das mit 17.", "Du nimmst ein Prozent und multiplizierst das mit siebzehn."),
    ("Die Wahrscheinlichkeit ist 91 durch 216.", "Die Wahrscheinlichkeit ist einundneunzig durch zweihundertsechzehn."),
    ("Das sind etwa 42 %.", "Das sind etwa zweiundvierzig Prozent."),
    # test_speakable.py: numbers that ``speakable`` leaves for the normalization
    ("Normaler Satz mit 3,5 % und 14:00 Uhr.", "Normaler Satz mit drei Komma fünf Prozent und vierzehn Uhr."),
    ("14. November ist der Termin.", "vierzehnter November ist der Termin."),
    ("Er wurde 3. Sieger, dann 2. Platz.", "Er wurde dritter Sieger, dann zweiter Platz."),
    ("Version 2.1.325 läuft.", "Version zwei Punkt eins Punkt dreihundertfünfundzwanzig läuft."),
    ("Siehe tts Punkt Pei Zeile 3.", "Siehe tts Punkt Pei Zeile drei."),
    # test_english.py, carried over into German
    ("Das sind 3.000 Euro.", "Das sind dreitausend Euro."),
    ("Es kostet 3.250 $ oder 15,50 €.", "Es kostet dreitausendzweihundertfünfzig Dollar oder fünfzehn Euro fünfzig."),
    ("Nur noch 1 € übrig.", "Nur noch ein Euro übrig."),
    ("Es dauerte 300ms, etwa 0,3 s, manchmal 1,5s.",
     "Es dauerte dreihundert Millisekunden, etwa null Komma drei Sekunden, manchmal eins Komma fünf Sekunden."),
    ("Die Datei ist 2,5 MB groß.", "Die Datei ist zwei Komma fünf Megabyte groß."),
    ("21 °C", "einundzwanzig Grad Celsius"),
    ("Veröffentlicht am 2026-11-17.", "Veröffentlicht am siebzehnten November zweitausendsechsundzwanzig."),
    ("Siehe Issue #42.", "Siehe Issue Nummer zweiundvierzig."),
    ("Es ist 5-10 mal schneller, etwa 2x.", "Es ist fünf bis zehn mal schneller, etwa zweimal."),
    ("v2.1.4 vs. v2.2.0", "Version zwei Punkt eins Punkt vier versus Version zwei Punkt zwei Punkt null"),
    ("Etwa 1,5k Nutzer und 2 Mio. Anfragen.", "Etwa eintausendfünfhundert Nutzer und zwei Millionen Anfragen."),
    ("In den 1990ern hatten wir 17 % und Python 3.12.",
     "In den neunzehnhundertneunzigern hatten wir siebzehn Prozent und Python drei Punkt zwölf."),
]


@pytest.mark.parametrize("text, expected", OLD_PROJECT)
def test_cases_from_the_old_project(text, expected):
    assert normalize_de(text) == expected


# ---------------------------------------------------------------- Properties across all new cases

ALL_CASES = [t for t, _ in FIXED + BOUNDARIES + SENTENCES + OLD_PROJECT]


def test_no_digit_left_over():
    for text in ALL_CASES:
        out = normalize_de(text)
        assert re.search(r"[0-9]", out) is None, f"{text!r} -> {out!r}"


def test_applying_twice_changes_nothing():
    for text in ALL_CASES:
        once = normalize_de(text)
        assert normalize_de(once) == once, f"{text!r} -> {once!r} -> {normalize_de(once)!r}"


@pytest.mark.parametrize("text", [
    "1/", "/2", "1//2", "½/", "2.", "3.?", "3.!", "„3.“", "Mo. bis", "bis Fr.", "1 000", " 000", "000 000",
    "n-", "-n", "n--1", "|V| −", "9.30–", "–17 Uhr", "1:25.", "2024/", "/25", "1/2 ", "½ ", "Notruf",
])
def test_fragments_never_raise(text):
    out = normalize_de(text)
    assert isinstance(out, str)
    assert re.search(r"[0-9]", out) is None, f"{text!r} -> {out!r}"


def test_fast_enough_with_the_new_passes_too():
    """Runs for every streamed sentence: median well below one millisecond, even with the new cases."""
    for sentence in ALL_CASES:  # warm up
        normalize_de(sentence)
    timings = []
    for _ in range(10):
        for sentence in ALL_CASES:
            start = time.perf_counter()
            normalize_de(sentence)
            timings.append(time.perf_counter() - start)
    assert statistics.median(timings) < 0.001
