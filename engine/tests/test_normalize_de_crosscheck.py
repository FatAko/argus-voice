"""Gegenprobe für agent_voice2.normalize_de: neue, knifflige Fälle, unabhängig von den Tests des Erbauers.

Quellen: die Aufgabe (Zahlen in Sätzen, Satzzeichen direkt an Zahlen, mehrere Zahlen in einem Satz) und die Tests
des alten Projekts (agent-voice: test_normalize.py, test_english.py, test_chunker.py, test_speakable.py), auf die
neue Schnittstelle übertragen. Wo das alte Projekt etwas anderes erwartete als die Aufgabe, gilt die Aufgabe:

- Buchstaben bleiben Buchstaben („Plan B“, „n“, „V“); das alte Projekt schrieb Lautnamen („Plan Beh“, „enn“).
- Römische Zahlen nach Herrschernamen werden gelesen („Heinrich V.“ → „Heinrich der Fünfte“); das alte Projekt ließ
  sie stehen.
- Markdown, Emojis, Links und Listenzeichen räumt ``speakable`` weg, nicht die Normalisierung.

Der erste Block hält die Fehler fest, die diese Gegenprobe gefunden hat und die im Modul behoben sind; der Kommentar
nennt jeweils, was vorher herauskam.
"""
import re
import statistics
import time

import pytest

from agent_voice2.normalize_de import normalize_de

# ---------------------------------------------------------------- Behobene Fehler

BEHOBEN = [
    # Großgeschriebene Satzanfänge wie „Etwa“, „Circa“, „Rund“ galten als Bezeichnung („Seite 1“).
    ("Etwa 1 Stunde später", "Etwa eine Stunde später"),  # vorher: „Etwa eins Stunde“
    ("Ca. 1 Stunde.", "Circa eine Stunde."),  # vorher: „Circa eins Stunde.“
    ("Rund 1 Million Menschen", "Rund eine Million Menschen"),  # vorher: „Rund eins Million“
    ("Etwa 1/3 der Nutzer", "Etwa ein Drittel der Nutzer"),  # vorher: „eins von drei der Nutzer“
    # Jahre nach großgeschriebenem Zeitwort oder „Von“ wurden als Menge gelesen.
    ("Ende 1989", "Ende neunzehnhundertneunundachtzig"),  # vorher: „eintausendneunhundert…“
    ("Anfang 1850", "Anfang achtzehnhundertfünfzig"),
    ("Von 1850 bis 1900", "Von achtzehnhundertfünfzig bis neunzehnhundert"),
    ("Ca. 1850 wurde die Kirche gebaut.", "Circa achtzehnhundertfünfzig wurde die Kirche gebaut."),
    # Uhrzeit mit Punkt nach „ab/bis“ wurde zum Datum, Dezimalzahl nach Präposition auch.
    ("Ab 8.10 Uhr", "Ab acht Uhr zehn"),  # vorher: „Ab achten Oktober Uhr“
    ("Wir warten bis 9.05 Uhr.", "Wir warten bis neun Uhr fünf."),  # vorher: „bis neunten Mai Uhr“
    ("nach 1.5 Jahren", "nach eins Punkt fünf Jahren"),  # vorher: „nach ersten Mai Jahren“
    # Englische Dezimalzahl mit Einheit nach „um/bis/ab“ wurde zur Uhrzeit.
    ("bis 2.50 €", "bis zwei Euro fünfzig"),  # vorher: „bis zwei Uhr fünfzig Euro“
    ("ab 1.25 GB", "ab eins Komma zwei fünf Gigabyte"),  # vorher: „ab ein Uhr fünfundzwanzig GB“
    # Ordnungszahl vor „?“, „!“ oder Anführungszeichen: Der Punkt blieb als Satzende stehen.
    ("Kommst du am 3.?", "Kommst du am dritten?"),  # vorher: „am drei.?“
    ("Herzlichen Glückwunsch zum 30.!", "Herzlichen Glückwunsch zum dreißigsten!"),
    ("Er sagte: „der 3.“", "Er sagte: „der dritte“"),
    # Ordnungszahl, nach der der Satz weitergeht (kleines Wort, Komma), oder in „bzw.“-Reihen.
    ("Verstappen wurde 2. hinter Hamilton.", "Verstappen wurde zweiter hinter Hamilton."),  # vorher: „zwei. hinter“
    ("3. bzw. 4. Platz", "dritter beziehungsweise vierter Platz"),  # vorher: „drei. beziehungsweise vier. Platz“
    ("1., 2. oder 3. Klasse", "erste, zweite oder dritte Klasse"),  # vorher: „eins., zwei. oder drei. Klasse“
    # Bruch mit Einheit: Der Einheiten-Durchgang zerriss „1/2 kg“.
    ("1/2 kg Mehl", "ein halbes Kilogramm Mehl"),  # vorher: „eins/zwei Kilogramm Mehl“
    ("3/4 l Milch", "drei Viertel Liter Milch"),  # vorher: „drei/vier Liter Milch“
    ("½ l Milch", "ein halber Liter Milch"),  # vorher: „ein halb l Milch“
    ("1½ kg", "eineinhalb Kilogramm"),  # vorher: „eineinhalb kg“
    ("2½ h", "zweieinhalb Stunden"),
    # „halb“ vor einem Nomen ist ein Adjektiv.
    ("Nach 1/2 Stunde", "Nach einer halben Stunde"),  # vorher: „Nach ein halb Stunde“
    ("Ich brauche 1/2 Tag.", "Ich brauche einen halben Tag."),
    ("½ Jahr", "ein halbes Jahr"),
    # Tausender mit Leerzeichen (DIN 5008) wurden Ziffer für Ziffer gelesen.
    ("100 000 Einwohner", "einhunderttausend Einwohner"),  # vorher: „einhundert null null null“
    ("10 000 €", "zehntausend Euro"),  # schmales geschütztes Leerzeichen
    ("10 000–20 000 €", "zehntausend bis zwanzigtausend Euro"),  # vorher: als Telefonnummer gelesen
    # Variable minus Zahl (altes Projekt: „n+1 und n-1“ → „… plus eins und … minus eins“).
    ("n+1 und n-1", "n plus eins und n minus eins"),  # vorher: „n-eins“
    ("n-1 Vergleiche", "n minus eins Vergleiche"),  # vorher: „n-eine Vergleiche“
    ("|V| − 1 Durchläufe", "|V| minus eins Durchläufe"),  # vorher: „|V| − eine Durchläufe“
    # Wochentage in Reihen.
    ("Mo. bis Fr. geöffnet", "Montag bis Freitag geöffnet"),  # vorher: „Mo. bis Freitag“
    ("Mo., Mi. und Fr.", "Montag, Mittwoch und Freitag."),  # vorher: „Montag, Mi. und Fr.“
    # Schrägstrich zwischen Versionen und Jahren ist kein Bruch.
    ("Windows 10/11", "Windows zehn oder elf"),  # vorher: „Windows zehn von elf“
    ("iOS 16/17", "iOS sechzehn oder siebzehn"),  # vorher: „iOS sechzehn Siebzehntel“
    ("Saison 2024/25", "Saison zweitausendvierundzwanzig fünfundzwanzig"),  # vorher: „… Fünfundzwanzigstel“
    ("Wintersemester 2025/2026", "Wintersemester zweitausendfünfundzwanzig zweitausendsechsundzwanzig"),
    # Uhrzeit mit Punkt am Anfang eines Bereichs.
    ("Geöffnet 9.30–17 Uhr", "Geöffnet neun Uhr dreißig bis siebzehn Uhr"),  # vorher: „neun Punkt dreißig bis …“
    # Maßstab mit Tausenderpunkt.
    ("Maßstab 1:25.000", "Maßstab eins zu fünfundzwanzigtausend"),  # vorher: „eins:fünfundzwanzigtausend“
    # Notrufnummern liest man Ziffer für Ziffer.
    ("Notruf 112", "Notruf eins eins zwei"),  # vorher: „Notruf einhundertzwölf“
]


@pytest.mark.parametrize("text, erwartet", BEHOBEN)
def test_behobene_fehler(text, erwartet):
    assert normalize_de(text) == erwartet


_MONATE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
           "November", "Dezember")


@pytest.mark.parametrize("text", [
    "zwischen 1.5 und 2.5 GB", "seit 2.5 Jahren", "für 1.5 Stunden", "bis 9.12 Uhr", "gegen 8.01 Uhr",
    "vor 7.05 Uhr", "in den 2.5 Jahren",
])
def test_dezimalpunkt_und_uhrzeit_nach_praeposition_sind_kein_datum(text):
    """Vorher wurde „1.5“ oder „9.12“ nach „zwischen/seit/bis/gegen“ zum Datum („ersten Mai“, „neunten Dezember
    Uhr“). Ob eine englisch geschriebene Dezimalzahl „Punkt“ oder „Komma“ heißt, legt dieser Test nicht fest."""
    aus = normalize_de(text)
    assert not any(monat in aus for monat in _MONATE), f"{text!r} -> {aus!r}"
    assert re.search(r"[0-9]", aus) is None, f"{text!r} -> {aus!r}"


# ---------------------------------------------------------------- Grenzen der Korrekturen: hier ändert sich nichts

GRENZEN = [
    ("am 3.10 geht es los", "am dritten Oktober geht es los"),  # nach „am“ bleibt es ein Datum
    ("bis zum 3.10.", "bis zum dritten Oktober."),
    ("0241 123 456", "null zwei vier eins, eins zwei drei, vier fünf sechs"),  # Telefon, keine Tausender
    ("+49 241 123 456", "plus vier neun, zwei vier eins, eins zwei drei, vier fünf sechs"),
    ("Seite 1999", "Seite eintausendneunhundertneunundneunzig"),  # Bezeichnung, kein Jahr
    ("1. installiere numpy", "eins. installiere numpy"),  # Listenpunkt am Zeilenanfang
    ("Update 1/2", "Update eins von zwei"),  # „Update“ ist kein Produktname
    ("Seite 1/2", "Seite eins von zwei"),
    ("Di und Do", "Di und Do"),  # ohne Punkte kein sicherer Wochentag
    ("So. Jetzt geht's los.", "So. Jetzt geht's los."),
    ("2 Stunden plus 1 Stunde Pause", "zwei Stunden plus eine Stunde Pause"),  # keine Rechnung mit Variable
    ("minus 1 Grad", "minus ein Grad"),
    ("Ich habe 3. Etwa 5 davon sind kaputt.", "Ich habe drei. Etwa fünf davon sind kaputt."),  # Satzende
    ("1/2 Mio. Nutzer", "eine halbe Million Nutzer"),
    ("1/1000 s", "ein Tausendstel Sekunde"),
    ("Die Quote liegt bei ⅓.", "Die Quote liegt bei einem Drittel."),
]


@pytest.mark.parametrize("text, erwartet", GRENZEN)
def test_grenzen_der_korrekturen(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- Satzzeichen an Zahlen, mehrere Zahlen im Satz

SAETZE = [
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
    ("Er belegte Platz 3.", "Er belegte Platz drei."),  # Bezeichnung, der Punkt ist Satzende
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
    ("das min. Ergebnis", "das min. Ergebnis"),  # „min.“ nur vor Zahlen
    ("Tel.: 0800 1234567", "Telefon: null acht null null, eins zwei drei vier fünf sechs sieben"),
    ("Ruf mich an: 0171 2345678.", "Ruf mich an: null eins sieben eins, zwei drei vier fünf sechs sieben acht."),
]


@pytest.mark.parametrize("text, erwartet", SAETZE)
def test_saetze_mit_satzzeichen_und_mehreren_zahlen(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- Aus den Tests des alten Projekts

ALT = [
    # test_normalize.py (Fälle, die die neuen Tests nicht haben)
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
    # Buchstaben bleiben (die Aufgabe; das alte Projekt schrieb „emm“, „ess“, „ix“)
    ("Der Buchstabe m und das s bleiben", "Der Buchstabe m und das s bleiben"),
    ("die x-Achse", "die x-Achse"),
    ("Das T-Shirt und die S-Bahn.", "Das T-Shirt und die S-Bahn."),
    ("Die E-Mail ist da.", "Die E-Mail ist da."),
    ("O(n log n)", "O(n log n)"),
    ("Hello, I am a robot.", "Hello, I am a robot."),
    ("Ich hab's dir gesagt, so geht's.", "Ich hab's dir gesagt, so geht's."),
    # test_chunker.py: Sätze, die der Zerleger als Ganzes weitergibt
    ("Der Termin ist am 14. November um 18 Uhr.", "Der Termin ist am vierzehnten November um achtzehn Uhr."),
    ("Sie wurde am 14.11.2026 geboren und kam auf den 3. Platz.",
     "Sie wurde am vierzehnten November zweitausendsechsundzwanzig geboren und kam auf den dritten Platz."),
    ("Das geht z. B. so und kostet ca. 5 Euro.", "Das geht zum Beispiel so und kostet circa fünf Euro."),
    ("17 % von 3.000 € sind 510 €.", "siebzehn Prozent von dreitausend Euro sind fünfhundertzehn Euro."),
    ("Du nimmst 1 % und multiplizierst das mit 17.", "Du nimmst ein Prozent und multiplizierst das mit siebzehn."),
    ("Die Wahrscheinlichkeit ist 91 durch 216.", "Die Wahrscheinlichkeit ist einundneunzig durch zweihundertsechzehn."),
    ("Das sind etwa 42 %.", "Das sind etwa zweiundvierzig Prozent."),
    # test_speakable.py: Zahlen, die ``speakable`` für die Normalisierung stehen lässt
    ("Normaler Satz mit 3,5 % und 14:00 Uhr.", "Normaler Satz mit drei Komma fünf Prozent und vierzehn Uhr."),
    ("14. November ist der Termin.", "vierzehnter November ist der Termin."),
    ("Er wurde 3. Sieger, dann 2. Platz.", "Er wurde dritter Sieger, dann zweiter Platz."),
    ("Version 2.1.325 läuft.", "Version zwei Punkt eins Punkt dreihundertfünfundzwanzig läuft."),
    ("Siehe tts Punkt Pei Zeile 3.", "Siehe tts Punkt Pei Zeile drei."),
    # test_english.py, ins Deutsche übertragen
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


@pytest.mark.parametrize("text, erwartet", ALT)
def test_faelle_aus_dem_alten_projekt(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- Eigenschaften über alle neuen Fälle

ALLE = [t for t, _ in BEHOBEN + GRENZEN + SAETZE + ALT]


def test_keine_ziffer_bleibt_uebrig():
    for text in ALLE:
        aus = normalize_de(text)
        assert re.search(r"[0-9]", aus) is None, f"{text!r} -> {aus!r}"


def test_zweimal_angewandt_aendert_nichts():
    for text in ALLE:
        einmal = normalize_de(text)
        assert normalize_de(einmal) == einmal, f"{text!r} -> {einmal!r} -> {normalize_de(einmal)!r}"


@pytest.mark.parametrize("text", [
    "1/", "/2", "1//2", "½/", "2.", "3.?", "3.!", "„3.“", "Mo. bis", "bis Fr.", "1 000", " 000", "000 000",
    "n-", "-n", "n--1", "|V| −", "9.30–", "–17 Uhr", "1:25.", "2024/", "/25", "1/2 ", "½ ", "Notruf",
])
def test_bruchstuecke_werfen_nie(text):
    aus = normalize_de(text)
    assert isinstance(aus, str)
    assert re.search(r"[0-9]", aus) is None, f"{text!r} -> {aus!r}"


def test_schnell_genug_auch_mit_den_neuen_durchgaengen():
    """Läuft für jeden gestreamten Satz: auch mit den neuen Fällen im Median weit unter einer Millisekunde."""
    for satz in ALLE:  # aufwärmen
        normalize_de(satz)
    zeiten = []
    for _ in range(10):
        for satz in ALLE:
            start = time.perf_counter()
            normalize_de(satz)
            zeiten.append(time.perf_counter() - start)
    assert statistics.median(zeiten) < 0.001
