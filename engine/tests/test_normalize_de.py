"""Tests für agent_voice2.normalize_de: deutsche Zahlen, Daten, Einheiten und Abkürzungen, wie man sie vorliest."""
import re
import statistics
import time

import pytest

from agent_voice2.normalize_de import jahr, normalize_de, ordinal, zahl, ziffern


# ---------------------------------------------------------------- Zahlwörter


@pytest.mark.parametrize("n, erwartet", [
    (0, "null"),
    (1, "eins"),
    (7, "sieben"),
    (11, "elf"),
    (16, "sechzehn"),
    (17, "siebzehn"),
    (21, "einundzwanzig"),
    (30, "dreißig"),
    (71, "einundsiebzig"),
    (100, "einhundert"),
    (101, "einhunderteins"),
    (111, "einhundertelf"),
    (1000, "eintausend"),
    (1001, "eintausendeins"),
    (1250, "eintausendzweihundertfünfzig"),
    (21000, "einundzwanzigtausend"),
    (101000, "einhunderteintausend"),  # num2words schreibt hier „einhunderteinstausend“
    (1_000_000, "eine Million"),
    (1_250_000, "eine Million zweihundertfünfzigtausend"),
    (2_500_000, "zwei Millionen fünfhunderttausend"),
    (101_000_000, "einhunderteine Millionen"),
    (1_000_000_000, "eine Milliarde"),
    (3_000_000_001, "drei Milliarden eins"),
    (-7, "minus sieben"),
])
def test_zahl(n, erwartet):
    assert zahl(n) == erwartet


def test_zahl_stimmt_mit_num2words_ueberein():
    """Gegenprobe bis 99 999, wo num2words richtig liegt (darüber verschluckt es Formen wie „einhunderteintausend“)."""
    num2words = pytest.importorskip("num2words").num2words
    for n in range(0, 100_000, 7):
        assert zahl(n) == num2words(n, lang="de"), n


@pytest.mark.parametrize("n, endung, erwartet", [
    (1, "e", "erste"),
    (3, "en", "dritten"),
    (7, "er", "siebter"),
    (8, "es", "achtes"),
    (14, "er", "vierzehnter"),
    (20, "e", "zwanzigste"),
    (21, "en", "einundzwanzigsten"),
    (100, "e", "hundertste"),
    (101, "er", "einhunderterster"),
    (1000, "e", "tausendste"),
])
def test_ordinal(n, endung, erwartet):
    assert ordinal(n, endung) == erwartet


@pytest.mark.parametrize("n, erwartet", [
    (1999, "neunzehnhundertneunundneunzig"),
    (1901, "neunzehnhunderteins"),
    (1100, "elfhundert"),
    (2000, "zweitausend"),
    (2026, "zweitausendsechsundzwanzig"),
    (800, "achthundert"),
])
def test_jahr(n, erwartet):
    assert jahr(n) == erwartet


def test_ziffern():
    assert ziffern("0241") == "null zwei vier eins"
    assert ziffern("(0) 7") == "null sieben"


# ---------------------------------------------------------------- Beispiele aus der Aufgabe, wörtlich

AUFGABE = [
    ("3", "drei"),
    ("1250", "eintausendzweihundertfünfzig"),
    ("im Jahr 2026", "im Jahr zweitausendsechsundzwanzig"),
    ("1999", "neunzehnhundertneunundneunzig"),
    ("Im Jahr 1250 wurde die Burg gebaut.", "Im Jahr zwölfhundertfünfzig wurde die Burg gebaut."),
    ("3.000", "dreitausend"),
    ("1.250.000", "eine Million zweihundertfünfzigtausend"),
    ("1,25", "eins Komma zwei fünf"),
    ("3,5 %", "drei Komma fünf Prozent"),
    ("1.250,50 €", "eintausendzweihundertfünfzig Euro fünfzig"),
    ("5 €", "fünf Euro"),
    ("0,99 €", "neunundneunzig Cent"),
    ("$20", "zwanzig Dollar"),
    ("20 $", "zwanzig Dollar"),
    ("14.11.2026", "vierzehnter November zweitausendsechsundzwanzig"),
    ("am 14.11.2026", "am vierzehnten November zweitausendsechsundzwanzig"),
    ("am 3. Mai", "am dritten Mai"),
    ("2026-11-14", "vierzehnter November zweitausendsechsundzwanzig"),
    ("18:57", "achtzehn Uhr siebenundfünfzig"),
    ("9:05 Uhr", "neun Uhr fünf"),
    ("12:00", "zwölf Uhr"),
    ("der 3. Platz", "der dritte Platz"),
    ("im 3. Stock", "im dritten Stock"),
    ("3-5", "drei bis fünf"),
    ("10–20 %", "zehn bis zwanzig Prozent"),
    ("2.1.4", "zwei Punkt eins Punkt vier"),
    ("v2.1.4", "Version zwei Punkt eins Punkt vier"),
    ("0241 123456", "null zwei vier eins, eins zwei drei vier fünf sechs"),
    ("100 km/h", "einhundert Kilometer pro Stunde"),
    ("km/h", "Kilometer pro Stunde"),
    ("-3 °C", "minus drei Grad Celsius"),
    ("1 Sekunde", "eine Sekunde"),
    ("1,5 Sekunden", "eins Komma fünf Sekunden"),
    ("1 Euro", "ein Euro"),
    ("1", "eins"),
    ("1 Uhr", "ein Uhr"),
    ("1 Minute", "eine Minute"),
    ("+5", "plus fünf"),
    ("±5 %", "plus minus fünf Prozent"),
    ("1/2", "ein halb"),
    ("3/4", "drei Viertel"),
    ("11/14", "elf Vierzehntel"),
    ("Kapitel V", "Kapitel fünf"),
    ("Plan B", "Plan B"),
    ("x^2", "x hoch zwei"),
    ("Die CPU spricht mit der API über eine URL.", "Die CPU spricht mit der API über eine URL."),
]


@pytest.mark.parametrize("text, erwartet", AUFGABE)
def test_beispiele_aus_der_aufgabe(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- Zahlen, Tausender, Dezimalzahlen, Jahre

ZAHLEN = [
    ("0", "null"),
    ("21", "einundzwanzig"),
    ("1.000.000", "eine Million"),
    ("2.000.000", "zwei Millionen"),
    ("10.000 Schritte", "zehntausend Schritte"),
    ("3,14", "drei Komma eins vier"),
    ("0,5 l", "null Komma fünf Liter"),
    ("Note 1,0", "Note eins Komma null"),
    ("1,2,3", "eins, zwei, drei"),
    ("Ich habe 12.", "Ich habe zwölf."),
    ("Im Jahr 1989 fiel die Mauer.", "Im Jahr neunzehnhundertneunundachtzig fiel die Mauer."),
    ("Er kam 1871 nach Berlin.", "Er kam achtzehnhunderteinundsiebzig nach Berlin."),
    ("seit 1871", "seit achtzehnhunderteinundsiebzig"),
    ("Ich wurde 1990 geboren.", "Ich wurde neunzehnhundertneunzig geboren."),
    ("zwischen 1914 und 1918", "zwischen neunzehnhundertvierzehn und neunzehnhundertachtzehn"),
    ("1950 Dateien", "eintausendneunhundertfünfzig Dateien"),  # Menge vor einem Nomen, kein Jahr
    ("Port 1984", "Port eintausendneunhundertvierundachtzig"),
    ("RTX 4090", "RTX viertausendneunzig"),
    ("Die 1990er waren wild.", "Die neunzehnhundertneunziger waren wild."),
    ("in den 80ern", "in den achtzigern"),
    ("PLZ 52062 Aachen", "PLZ fünf zwei null sechs zwei Aachen"),
    ("007", "null null sieben"),
    ("5k Nutzer", "fünftausend Nutzer"),
]


@pytest.mark.parametrize("text, erwartet", ZAHLEN)
def test_zahlen(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- Geld

GELD = [
    ("5 EUR", "fünf Euro"),
    ("€ 5", "fünf Euro"),
    ("1 €", "ein Euro"),
    ("12,50 €", "zwölf Euro fünfzig"),
    ("Kosten: 12,– €", "Kosten: zwölf Euro"),
    ("0,01 €", "ein Cent"),
    ("1,01 €", "ein Euro eins"),
    ("20 USD", "zwanzig Dollar"),
    ("$19.99", "neunzehn Dollar neunundneunzig"),
    ("5 £", "fünf Pfund"),
    ("100 CHF", "einhundert Franken"),
    ("3 Mio. €", "drei Millionen Euro"),
    ("1 Mio. €", "eine Million Euro"),
    ("2,5 Mrd. Euro", "zwei Komma fünf Milliarden Euro"),
    ("50.000 €", "fünfzigtausend Euro"),
    ("für 1 €", "für einen Euro"),
    ("mit 1 Euro", "mit einem Euro"),
    ("9,99 €/Monat", "neun Euro neunundneunzig pro Monat"),
    ("Das kostet 19,99 € statt 24,99 €.",
     "Das kostet neunzehn Euro neunundneunzig statt vierundzwanzig Euro neunundneunzig."),
]


@pytest.mark.parametrize("text, erwartet", GELD)
def test_geld(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- Datum

DATUM = [
    ("der 14.11.2026", "der vierzehnte November zweitausendsechsundzwanzig"),
    ("Heute ist der 14.11.2026!", "Heute ist der vierzehnte November zweitausendsechsundzwanzig!"),
    ("Zahlbar bis zum 14.11.2026.", "Zahlbar bis zum vierzehnten November zweitausendsechsundzwanzig."),
    ("seit dem 01.02.1999", "seit dem ersten Februar neunzehnhundertneunundneunzig"),
    ("14.11.26", "vierzehnter November zweitausendsechsundzwanzig"),
    ("am 2026-11-14", "am vierzehnten November zweitausendsechsundzwanzig"),
    ("Der 3.10. ist ein Feiertag.", "Der dritte Oktober ist ein Feiertag."),
    ("Wir treffen uns am 3.10.", "Wir treffen uns am dritten Oktober."),
    ("1. Mai 2025", "erster Mai zweitausendfünfundzwanzig"),
    ("am 3. Oktober 1990", "am dritten Oktober neunzehnhundertneunzig"),
    ("14. Nov. 2026", "vierzehnter November zweitausendsechsundzwanzig"),
    ("am 3. und 4. Mai", "am dritten und vierten Mai"),
    ("vom 14. bis 16. November", "vom vierzehnten bis sechzehnten November"),
    ("14.–16.11.2026", "vierzehnter bis sechzehnter November zweitausendsechsundzwanzig"),
    ("vom 14.11. bis 16.11.2026",
     "vom vierzehnten November bis sechzehnten November zweitausendsechsundzwanzig"),
    ("Am Samstag, 14.11.2026, um 9 Uhr.",
     "Am Samstag, dem vierzehnten November zweitausendsechsundzwanzig, um neun Uhr."),
    ("Mo., 16.11.2026", "Montag, sechzehnter November zweitausendsechsundzwanzig"),
    # Keine Daten: Versionen und Gliederungen mit Punkten
    ("Ich nutze Python 3.12.", "Ich nutze Python drei Punkt zwölf."),
    ("Python 3.10.12", "Python drei Punkt zehn Punkt zwölf"),
    ("Kapitel 1.2. Einleitung", "Kapitel eins Punkt zwei. Einleitung"),
]


@pytest.mark.parametrize("text, erwartet", DATUM)
def test_datum(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- Uhrzeit, Dauer, Verhältnis

UHRZEIT = [
    ("18:57 Uhr", "achtzehn Uhr siebenundfünfzig"),
    ("9:00 Uhr", "neun Uhr"),
    ("07:05", "sieben Uhr fünf"),
    ("1:30 Uhr", "ein Uhr dreißig"),
    ("0:15 Uhr", "null Uhr fünfzehn"),
    ("18.30 Uhr", "achtzehn Uhr dreißig"),
    ("um 18.30", "um achtzehn Uhr dreißig"),
    ("von 9.30 bis 11.45", "von neun Uhr dreißig bis elf Uhr fünfundvierzig"),
    ("8 Uhr", "acht Uhr"),
    ("13 Uhr 05", "dreizehn Uhr fünf"),
    ("10:00–12:00", "zehn Uhr bis zwölf Uhr"),
    ("2:15 min", "zwei Minuten fünfzehn"),
    ("1:30 h", "eine Stunde dreißig"),
    ("Stand 2:1", "Stand zwei zu eins"),
    ("Format 16:9", "Format sechzehn zu neun"),
]


@pytest.mark.parametrize("text, erwartet", UHRZEIT)
def test_uhrzeit(text, erwartet):
    assert normalize_de(text) == erwartet


def test_kein_doppeltes_uhr():
    assert "Uhr Uhr" not in normalize_de("Wir sehen uns um 18:57 Uhr oder um 8 Uhr.")


# ---------------------------------------------------------------- Ordnungszahlen

ORDNUNGSZAHLEN = [
    ("am 2. Tag", "am zweiten Tag"),
    ("im 21. Jahrhundert", "im einundzwanzigsten Jahrhundert"),
    ("zum 1. Mal", "zum ersten Mal"),
    ("das 5. Kapitel", "das fünfte Kapitel"),
    ("in der 3. Reihe", "in der dritten Reihe"),
    ("Die 2. Variante ist besser.", "Die zweite Variante ist besser."),
    ("ein 2. Mal", "ein zweites Mal"),
    ("die 3. und 4. Klasse", "die dritte und vierte Klasse"),
    ("die 3.–5. Klasse", "die dritte bis fünfte Klasse"),
    ("Er wurde 3. Sieger.", "Er wurde dritter Sieger."),
    ("Raum B12, 3. OG", "Raum B zwölf, drittes OG"),
    ("Ich habe 3. Dann ging ich.", "Ich habe drei. Dann ging ich."),  # Punkt war Satzende
    ("1. Installiere numpy", "eins. Installiere numpy"),  # Listenpunkt, keine Ordnungszahl
    ("am 3ten Mai", "am dritten Mai"),
]


@pytest.mark.parametrize("text, erwartet", ORDNUNGSZAHLEN)
def test_ordnungszahlen(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- Bereiche

BEREICHE = [
    ("10–12 Uhr", "zehn bis zwölf Uhr"),
    ("10-12 Uhr", "zehn bis zwölf Uhr"),
    ("5–10 Minuten", "fünf bis zehn Minuten"),
    ("1–2 Stunden", "ein bis zwei Stunden"),
    ("2020–2024", "zweitausendzwanzig bis zweitausendvierundzwanzig"),
    ("1618–1648", "sechzehnhundertachtzehn bis sechzehnhundertachtundvierzig"),
    ("20 °C – 25 °C", "zwanzig Grad Celsius bis fünfundzwanzig Grad Celsius"),
    ("Bitte 5–10 Min. warten.", "Bitte fünf bis zehn Minuten warten."),
    ("10 - 3 = 7", "zehn minus drei gleich sieben"),  # Rechnung, kein Bereich
    ("Artikel 4711-0815", "Artikel viertausendsiebenhundertelf, null acht eins fünf"),  # Nummer, kein Bereich
    ("Bestellnummer 4711-0815", "Bestellnummer vier sieben eins eins, null acht eins fünf"),
    ("COVID-19", "COVID-neunzehn"),
    ("Mo.–Fr. 9–17 Uhr", "Montag bis Freitag neun bis siebzehn Uhr"),
]


@pytest.mark.parametrize("text, erwartet", BEREICHE)
def test_bereiche(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- Versionen

VERSIONEN = [
    ("v2", "Version zwei"),
    ("v1.0", "Version eins Punkt null"),
    ("Version v2.1", "Version zwei Punkt eins"),
    ("Version 2.0.1", "Version zwei Punkt null Punkt eins"),
    ("Python 3.12", "Python drei Punkt zwölf"),
    ("Claude 3.5 Sonnet", "Claude drei Punkt fünf Sonnet"),
    ("1.2.3.4", "eins Punkt zwei Punkt drei Punkt vier"),
    ("2.01", "zwei Punkt null eins"),
]


@pytest.mark.parametrize("text, erwartet", VERSIONEN)
def test_versionen(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- Telefonnummern und Ziffernfolgen

TELEFON = [
    ("0241/123456", "null zwei vier eins, eins zwei drei vier fünf sechs"),
    ("+49 241 123456", "plus vier neun, zwei vier eins, eins zwei drei vier fünf sechs"),
    ("(0241) 12 34 56", "null zwei vier eins, eins zwei, drei vier, fünf sechs"),
    ("0151-23456789", "null eins fünf eins, zwei drei vier fünf sechs sieben acht neun"),
    ("Tel. 0241 123456", "Telefon null zwei vier eins, eins zwei drei vier fünf sechs"),
    ("Tel.: +49 (0) 241 12345-0",
     "Telefon: plus vier neun, null, zwei vier eins, eins zwei drei vier fünf, null"),
    ("Sie können uns anrufen unter 0241 123456.",
     "Sie können uns anrufen unter null zwei vier eins, eins zwei drei vier fünf sechs."),
    ("PIN: 1234", "PIN: eins zwei drei vier"),
]


@pytest.mark.parametrize("text, erwartet", TELEFON)
def test_telefon(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- Einheiten, Einzahl und Mehrzahl

EINHEITEN = [
    ("5 km", "fünf Kilometer"),
    ("3 m", "drei Meter"),
    ("20 cm", "zwanzig Zentimeter"),
    ("4 mm", "vier Millimeter"),
    ("1 kg", "ein Kilogramm"),
    ("500 g", "fünfhundert Gramm"),
    ("20 mg", "zwanzig Milligramm"),
    ("2 l", "zwei Liter"),
    ("250 ml", "zweihundertfünfzig Milliliter"),
    ("90°", "neunzig Grad"),
    ("-1 °C", "minus ein Grad Celsius"),
    ("50 m²", "fünfzig Quadratmeter"),
    ("80 qm", "achtzig Quadratmeter"),
    ("512 KB", "fünfhundertzwölf Kilobyte"),
    ("16 GB", "sechzehn Gigabyte"),
    ("2 TB", "zwei Terabyte"),
    ("Die Datei hat 1.5 GB", "Die Datei hat eins Komma fünf Gigabyte"),
    ("250 ms", "zweihundertfünfzig Millisekunden"),
    ("30 s", "dreißig Sekunden"),
    ("1 s", "eine Sekunde"),
    ("1,5 s", "eins Komma fünf Sekunden"),
    ("5 sek", "fünf Sekunden"),
    ("10 min", "zehn Minuten"),
    ("1 min", "eine Minute"),
    ("2 h", "zwei Stunden"),
    ("1 h", "eine Stunde"),
    ("nach 1 h", "nach einer Stunde"),
    ("50 Hz", "fünfzig Hertz"),
    ("2,4 GHz", "zwei Komma vier Gigahertz"),
    ("100 W", "einhundert Watt"),
    ("2 kW", "zwei Kilowatt"),
    ("10 kWh", "zehn Kilowattstunden"),
    ("230 V", "zweihundertdreißig Volt"),
    ("16 A", "sechzehn Ampere"),
    ("10 m/s", "zehn Meter pro Sekunde"),
    ("50%", "fünfzig Prozent"),
    ("1 %", "ein Prozent"),
    ("2 ‰", "zwei Promille"),
    ("100%ig sicher", "einhundertprozentig sicher"),
    ("Das dauert 2 Std. und 30 Min. pro Tag", "Das dauert zwei Stunden und dreißig Minuten pro Tag"),
    ("Das dauert 1 Min. länger", "Das dauert eine Minute länger"),
]


@pytest.mark.parametrize("text, erwartet", EINHEITEN)
def test_einheiten(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- „1“: eins oder Artikel

EINS = [
    ("1 Million Einwohner", "eine Million Einwohner"),
    ("Das dauert 1 Stunde.", "Das dauert eine Stunde."),
    ("Ich habe 1 Fehler gefunden.", "Ich habe einen Fehler gefunden."),
    ("Es dauert 1 Tag.", "Es dauert einen Tag."),
    ("Es gibt 1 Problem.", "Es gibt ein Problem."),
    ("nach 1 Stunde", "nach einer Stunde"),
    ("mit 1 Klick", "mit einem Klick"),
    ("seit 1 Jahr", "seit einem Jahr"),
    ("1 neue Datei", "eine neue Datei"),
    ("Nur 1 Fehler.", "Nur ein Fehler."),
    ("1–2 Tage", "ein bis zwei Tage"),
    ("Zeile 1 Spalte 2", "Zeile eins Spalte zwei"),  # Nummer, kein Artikel
    ("Seite 1 von 3", "Seite eins von drei"),
    ("Das ist 1 von 3.", "Das ist eins von drei."),
    ("M1 Pro", "M eins Pro"),
    ("1-mal", "einmal"),
    ("1-Zimmer-Wohnung", "ein-Zimmer-Wohnung"),
]


@pytest.mark.parametrize("text, erwartet", EINS)
def test_eins(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- Abkürzungen

ABKUERZUNGEN = [
    ("Obst, z. B. Äpfel", "Obst, zum Beispiel Äpfel"),
    ("Obst, z.B. Äpfel", "Obst, zum Beispiel Äpfel"),
    ("Z. B. so.", "Zum Beispiel so."),
    ("d. h. morgen", "das heißt morgen"),
    ("u. a. Python und Rust", "unter anderem Python und Rust"),
    ("heute bzw. morgen", "heute beziehungsweise morgen"),
    ("ca. 5 km", "circa fünf Kilometer"),
    ("Ca. 30 % der Fälle", "Circa dreißig Prozent der Fälle"),
    ("Äpfel, Birnen usw.", "Äpfel, Birnen und so weiter."),
    ("Äpfel usw. Danach gehen wir.", "Äpfel und so weiter. Danach gehen wir."),
    ("Hunde, Katzen etc. sind Tiere", "Hunde, Katzen et cetera sind Tiere"),
    ("Nr. 5", "Nummer fünf"),
    ("Dr. Müller", "Doktor Müller"),
    ("Prof. Dr. Schmidt", "Professor Doktor Schmidt"),
    ("Fr. Meier und Hr. Schulz", "Frau Meier und Herr Schulz"),
    ("ggf. später", "gegebenenfalls später"),
    ("evtl. morgen", "eventuell morgen"),
    ("inkl. MwSt.", "inklusive Mehrwertsteuer."),
    ("vgl. Kapitel 3", "vergleiche Kapitel drei"),
    ("max. 3 Personen, mind. 2", "maximal drei Personen, mindestens zwei"),
    ("min. 5 Personen", "mindestens fünf Personen"),
    ("Das dauert 5 min.", "Das dauert fünf Minuten."),  # nach einer Zahl ist „min.“ die Einheit
    ("Das ist Max.", "Das ist Max."),
    ("3 Mio. Nutzer", "drei Millionen Nutzer"),
    ("1 Mio. Nutzer", "eine Million Nutzer"),
    ("2 Mrd. Anfragen", "zwei Milliarden Anfragen"),
    ("S. 12", "Seite zwölf"),
    ("S. 12 ff.", "Seite zwölf folgende."),
    ("§ 5 Abs. 2", "Paragraf fünf Absatz zwei"),
    ("500 v. Chr. gegründet", "fünfhundert vor Christus gegründet"),
    ("i. d. R. pünktlich", "in der Regel pünktlich"),
    ("Hauptstr. 5", "Hauptstraße fünf"),
    ("Hausnr. 7", "Hausnummer sieben"),
    ("der sog. Cache", "der sogenannte Cache"),
    ("im 19. Jh.", "im neunzehnten Jahrhundert."),
]


@pytest.mark.parametrize("text, erwartet", ABKUERZUNGEN)
def test_abkuerzungen(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- Vorzeichen, Rechenzeichen, Brüche

RECHNEN = [
    ("-5", "minus fünf"),
    ("Temperatur: -5 bis +3 °C", "Temperatur: minus fünf bis plus drei Grad Celsius"),
    ("± 0,5", "plus minus null Komma fünf"),
    ("3 + 4 = 7", "drei plus vier gleich sieben"),
    ("3 x 4", "drei mal vier"),
    ("1920x1080 Pixel", "eintausendneunhundertzwanzig mal eintausendachtzig Pixel"),
    ("Nimm das 2x täglich.", "Nimm das zweimal täglich."),
    ("x^2 + 2x", "x hoch zwei plus zwei x"),
    ("2^10 = 1024", "zwei hoch zehn gleich eintausendvierundzwanzig"),
    ("10⁶", "zehn hoch sechs"),
    ("n/2 Schritte", "n durch zwei Schritte"),
    ("√2 ist irrational", "Wurzel aus zwei ist irrational"),
    ("Die API antwortet in < 100 ms.", "Die API antwortet in unter einhundert Millisekunden."),
    ("p < 0,05", "p kleiner als null Komma null fünf"),
    ("n ≥ 3", "n größer gleich drei"),
    ("~5 Minuten", "etwa fünf Minuten"),
    ("Issue #42", "Issue Nummer zweiundvierzig"),
    ("Müller & Söhne", "Müller und Söhne"),
    ("3/4 Liter", "drei Viertel Liter"),
    ("1½ Stunden", "eineinhalb Stunden"),
    ("½ Stunde", "eine halbe Stunde"),  # vor einem Nomen ist „halb“ ein Adjektiv („ein halb Stunde“ sagt niemand)
    ("Die Quote liegt bei 1/3.", "Die Quote liegt bei einem Drittel."),
    ("Schritt 3/5", "Schritt drei von fünf"),
    ("24/7", "vierundzwanzig sieben"),
]


@pytest.mark.parametrize("text, erwartet", RECHNEN)
def test_rechnen(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- Römische Zahlen, Buchstaben, Akronyme

BUCHSTABEN = [
    ("Teil II", "Teil zwei"),
    ("Typ IV", "Typ vier"),
    ("Heinrich V. war König.", "Heinrich der Fünfte war König."),
    ("unter Ludwig XIV. blühte Frankreich", "unter Ludwig dem Vierzehnten blühte Frankreich"),
    ("Elisabeth II. starb 2022.", "Elisabeth die Zweite starb zweitausendzweiundzwanzig."),
    ("Teil X von Y", "Teil X von Y"),  # Platzhalter, keine Zahl
    ("Vitamin C und Plan B", "Vitamin C und Plan B"),
    ("Für jeden Knoten v in V gilt das.", "Für jeden Knoten v in V gilt das."),
    ("A4", "A vier"),
    ("5G", "fünf G"),
    ("MP3", "MP drei"),
    ("GPT-4", "GPT-vier"),
    ("UTF-8", "UTF-acht"),
    ("C++ und C#", "C++ und C#"),
]


@pytest.mark.parametrize("text, erwartet", BUCHSTABEN)
def test_buchstaben_und_roemische_zahlen(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- Ganze Sätze mit mehreren Zahlen

SAETZE = [
    ("Der Zug fährt am 14.11.2026 um 18:57 Uhr ab und kostet 1.250,50 €.",
     "Der Zug fährt am vierzehnten November zweitausendsechsundzwanzig um achtzehn Uhr siebenundfünfzig ab und "
     "kostet eintausendzweihundertfünfzig Euro fünfzig."),
    ("Bitte rufen Sie uns unter 0241 123456 an, z. B. morgen um 9:00 Uhr.",
     "Bitte rufen Sie uns unter null zwei vier eins, eins zwei drei vier fünf sechs an, zum Beispiel morgen um neun "
     "Uhr."),
    ("Die Wohnung hat 80 m², kostet 950 € inkl. Nebenkosten und liegt im 3. Stock.",
     "Die Wohnung hat achtzig Quadratmeter, kostet neunhundertfünfzig Euro inklusive Nebenkosten und liegt im dritten "
     "Stock."),
    ("Heute sind es -5 °C bei 80 % Luftfeuchtigkeit und Wind mit 30 km/h.",
     "Heute sind es minus fünf Grad Celsius bei achtzig Prozent Luftfeuchtigkeit und Wind mit dreißig Kilometer pro "
     "Stunde."),
    ("Das Paket (2,5 kg) kommt am 1. Dezember, ca. 14 Uhr.",
     "Das Paket (zwei Komma fünf Kilogramm) kommt am ersten Dezember, circa vierzehn Uhr."),
    ("Der Build dauerte 3,5 s, also 3500 ms.",
     "Der Build dauerte drei Komma fünf Sekunden, also dreitausendfünfhundert Millisekunden."),
    ("Wir haben 3 Tests, 12 Warnungen und 0 Fehler.", "Wir haben drei Tests, zwölf Warnungen und null Fehler."),
    ("Version 2.0.1 ist 30 % schneller als 1.9.",
     "Version zwei Punkt null Punkt eins ist dreißig Prozent schneller als eins Punkt neun."),
    ("Laut Kapitel 4 (S. 12) gilt: 5 km/h, nicht 50 km/h!",
     "Laut Kapitel vier (Seite zwölf) gilt: fünf Kilometer pro Stunde, nicht fünfzig Kilometer pro Stunde!"),
    ("Er sagte: „Teil 1 ist fertig.“", "Er sagte: „Teil eins ist fertig.“"),
    ("Am 3.10. um 9:30 Uhr, danach 2 h Pause.", "Am dritten Oktober um neun Uhr dreißig, danach zwei Stunden Pause."),
    ("1 kWh kostet 0,30 €.", "eine Kilowattstunde kostet dreißig Cent."),
    ("Zwischen 2020 und 2024 wuchs der Umsatz um 15 %.",
     "Zwischen zweitausendzwanzig und zweitausendvierundzwanzig wuchs der Umsatz um fünfzehn Prozent."),
]


@pytest.mark.parametrize("text, erwartet", SAETZE)
def test_saetze(text, erwartet):
    assert normalize_de(text) == erwartet


# ---------------------------------------------------------------- Eigenschaften

UNVERAENDERT = [
    "Hallo, wie geht es dir?",
    "Das ist ein ganz normaler Satz ohne Besonderheiten.",
    "Guten Morgen! Ich bin Argus; was kann ich tun?",
    "Der Zug fährt am vierzehnten November um achtzehn Uhr ab.",
    "Ich habe den Pull Request gemergt, die CI ist grün.",
    "Okay.",
    "  doppelte  Leerzeichen\nund Zeilen bleiben  ",
    "",
]


@pytest.mark.parametrize("text", UNVERAENDERT)
def test_text_ohne_zahlen_bleibt_gleich(text):
    assert normalize_de(text) == text


VIELFALT = [t for t, _ in AUFGABE + ZAHLEN + GELD + DATUM + UHRZEIT + ORDNUNGSZAHLEN + BEREICHE + VERSIONEN + TELEFON
            + EINHEITEN + EINS + ABKUERZUNGEN + RECHNEN + BUCHSTABEN + SAETZE] + [
    "Raum B12, 3. OG, Tel.: +49 (0) 241 12345-0",
    "IBAN DE89 3704 0044 0532 0130 00",
    "Bestellnummer 4711-0815 vom 01.02.2003 über 99,90 EUR",
    "5 x 3 = 15 und 2^10 = 1024",
    "Um 0:15 Uhr, 24:00 Uhr oder 13 Uhr 05",
    "100%ig sicher, 3-mal täglich, 5-köpfig, die 80er",
    "Stand 2:1 nach 90 Min.",
    "ISBN 978-3-16-148410-0",
    "1e6 Anfragen, 1.5x schneller, 10k Nutzer",
    "Node 20.11. und numpy 1.26.4",
    "1️⃣ Erstens 2️⃣ Zweitens",
]


def test_keine_ziffer_bleibt_uebrig():
    for text in VIELFALT:
        aus = normalize_de(text)
        assert re.search(r"[0-9]", aus) is None, f"{text!r} -> {aus!r}"


def test_zweimal_angewandt_aendert_nichts():
    for text in VIELFALT:
        einmal = normalize_de(text)
        assert normalize_de(einmal) == einmal, f"{text!r} -> {einmal!r} -> {normalize_de(einmal)!r}"


@pytest.mark.parametrize("text", [
    "", "...", "12.", "€", "1.2.3.4", "::", "🙂", " ", "\n\n", "%", "-", "+49", "1.", "§", "**", "0", "(", "3/0",
    "0/0", "99.99.9999", "32.13.2026", "25:61", "1" * 40, "٣ Äpfel", "1,", ",5", "1-", "-1-", "x^", "^2", "½½",
])
def test_wirft_nie(text):
    aus = normalize_de(text)
    assert isinstance(aus, str)
    assert re.search(r"[0-9]", aus) is None, f"{text!r} -> {aus!r}"


def test_schnell_genug_fuer_jeden_satz():
    """Läuft für jeden gestreamten Satz: im Median weit unter einer Millisekunde (gemessen: etwa 0,1 ms)."""
    saetze = [t for t, _ in SAETZE] + UNVERAENDERT
    for satz in saetze:  # aufwärmen
        normalize_de(satz)
    zeiten = []
    for _ in range(20):
        for satz in saetze:
            start = time.perf_counter()
            normalize_de(satz)
            zeiten.append(time.perf_counter() - start)
    assert statistics.median(zeiten) < 0.001
