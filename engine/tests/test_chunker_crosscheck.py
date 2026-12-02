"""Gegenprüfung des Satzzerlegers: knifflige Fälle aus der Spezifikation und aus den Tests des alten Projekts.

Die Erwartungen aus ``agent-voice/engine/tests`` (test_chunker, test_english, test_normalize, test_speakable) sind auf
die neue Schnittstelle übertragen. Wo sie der Spezifikation widersprechen, gilt die Spezifikation (siehe Kommentare).
Jeder Fall wird zusätzlich Zeichen für Zeichen, in festen und in zufälligen Stücken gefüttert: Das Ergebnis muss
dasselbe sein.
"""
import random

import pytest

from agent_voice2.chunker import SentenceChunker


def feed_all(text, **kw):
    c = SentenceChunker(**kw)
    return c.feed(text) + c.flush()


def feed_steps(text, step, **kw):
    c = SentenceChunker(**kw)
    out = []
    for i in range(0, len(text), step):
        out += c.feed(text[i:i + step])
    return out + c.flush()


def feed_random(text, seed, **kw):
    rng = random.Random(seed)
    c = SentenceChunker(**kw)
    out, i = [], 0
    while i < len(text):
        n = rng.randint(1, 6)
        out += c.feed(text[i:i + n])
        i += n
    return out + c.flush()


def chunks(text, **kw):
    """Ergebnis auf einmal gefüttert; prüft, dass jede Stückelung dasselbe ergibt."""
    whole = feed_all(text, **kw)
    for step in (1, 2, 3, 5):
        assert feed_steps(text, step, **kw) == whole, f"Stückgröße {step} weicht ab"
    for seed in range(3):
        assert feed_random(text, seed, **kw) == whole, f"Zufallsstücke (seed {seed}) weichen ab"
    return whole


def speakable(text):
    return [ch for ch in text if ch.isalnum()]


# --- aus dem alten Projekt: test_chunker.py und test_english.py ---------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("17 % von 3.000 € sind 510 €. Du nimmst 1 % und multiplizierst das mit 17. Das ergibt 510 €.",
     ["17 % von 3.000 € sind 510 €.", "Du nimmst 1 % und multiplizierst das mit 17.", "Das ergibt 510 €."]),
    ("Sie wurde am 14.11.2026 geboren und kam auf den 3. Platz.",
     ["Sie wurde am 14.11.2026 geboren und kam auf den 3. Platz."]),
    ("Das geht z. B. so und kostet ca. 5 Euro.", ["Das geht z. B. so und kostet ca. 5 Euro."]),
    ("Multiply it by 17. That gives 510. Mr. Smith said e.g. the README is fine. Then we push.",
     ["Multiply it by 17.", "That gives 510.", "Mr. Smith said e.g. the README is fine.", "Then we push."]),
])
def test_old_project_chunker_expectations(text, expected):
    assert chunks(text) == expected


# --- Ordnungszahlen und Daten (Fälle aus test_normalize.py / test_speakable.py) ------------------------------------

@pytest.mark.parametrize("sentence", [
    "Das war am 2. Tag.",
    "Das ist das 5. Kapitel.",
    "Sie saß in der 3. Reihe.",
    "Das war am 3. und 4. Mai.",
    "Wir trafen uns am 3. Oktober 1990.",
    "Das war am 14. Nov. 2026.",
    "Seit dem 01.02.1999 gilt das.",
    "Offen vom 14.11. bis 16.11.2026.",
    "Geschlossen 14.–16.11.2026.",
    "Am Samstag, 14.11.2026, um 9 Uhr.",
    "Der 3.10. ist ein Feiertag.",
    "14. November ist der Termin.",
    # Aufzählung von Ordnungszahlen: die zweite Zahl ist genauso Ordnungszahl wie die erste.
    "Sie kamen auf den 3. und 4. Platz.",
    "Das gilt für die 1., 2. und 3. Klasse.",
    "Das betrifft den 3. bzw. 4. Lauf.",
    # Unbestimmte Artikel und weitere Begleiter vor der Ordnungszahl.
    "Ein 2. Versuch lohnt sich.",
    "Wir brauchen eine 2. Meinung.",
    "Jede 3. Anfrage schlägt fehl.",
    "Diese 2. Variante ist besser.",
    # Ohne Begleiter, aber vor einem typischen Ordnungszahl-Nomen (alter Test aus test_speakable.py).
    "Er wurde 3. Sieger, dann 2. Platz.",
    "Als 1. Schritt öffnest du die Datei.",
    "Das ist eine Gleichung 2. Grades.",
    "Der 1000. Kunde bekommt ein Geschenk.",  # vierstellig, aber nach „der“: Ordnungszahl, keine Jahreszahl
    # Aufzählung in einer Zeile.
    "Es gibt drei Schritte: 1. Öffnen, 2. Speichern, 3. Schließen.",
])
def test_ordinals_and_dates_stay_together(sentence):
    assert chunks(sentence + " Gut so.") == [sentence, "Gut so."]


@pytest.mark.parametrize("text, expected", [
    ("Ich habe 3. Dann ging ich.", ["Ich habe 3.", "Dann ging ich."]),  # alter Test aus test_normalize.py
    ("Wir treffen uns am 3.10. Danach essen wir.", ["Wir treffen uns am 3.10.", "Danach essen wir."]),
    ("Die Mauer fiel am 09.11.1989. Danach war alles anders.",
     ["Die Mauer fiel am 09.11.1989.", "Danach war alles anders."]),
    ("Zahlbar bis zum 14.11.2026. Bitte pünktlich überweisen.",
     ["Zahlbar bis zum 14.11.2026.", "Bitte pünktlich überweisen."]),
    ("Heute ist der 14.11.2026! Super.", ["Heute ist der 14.11.2026!", "Super."]),
    # Jahreszahlen sind keine Ordnungszahlen, auch nicht nach „seit“, „bis“, „ab“.
    ("Das gibt es seit 2019. Inzwischen nutzen es viele.", ["Das gibt es seit 2019.", "Inzwischen nutzen es viele."]),
    ("Das gilt bis 2030. Experten erwarten mehr.", ["Das gilt bis 2030.", "Experten erwarten mehr."]),
    ("Das gilt ab 2025. Ältere Versionen laufen aus.", ["Das gilt ab 2025.", "Ältere Versionen laufen aus."]),
    # Ein großes Wort danach, das kein typisches Ordnungszahl-Nomen ist: Satzende.
    ("Wir nutzen Python 3. Version 4 kommt später.", ["Wir nutzen Python 3.", "Version 4 kommt später."]),
    # Die Aufzählungsregel darf echte Satzenden nicht verschlucken.
    ("Am 3. Mai waren es 2, 3 und 17. Das ist viel.", ["Am 3. Mai waren es 2, 3 und 17.", "Das ist viel."]),
    ("Pi ist ungefähr 3.14. Das reicht meistens.", ["Pi ist ungefähr 3.14.", "Das reicht meistens."]),
    ("Der Server läuft auf 192.168.1.10. Docker meldet keinen Fehler.",
     ["Der Server läuft auf 192.168.1.10.", "Docker meldet keinen Fehler."]),
    ("We need 2. The other one is broken.", ["We need 2.", "The other one is broken."]),
    ("Wie viele? 5 Stück.", ["Wie viele?", "5 Stück."]),
])
def test_number_at_sentence_end(text, expected):
    assert chunks(text) == expected


# --- Abkürzungen (Fälle aus test_normalize.py und test_english.py) -------------------------------------------------

@pytest.mark.parametrize("sentence", [
    "Das wurde 500 v. Chr. gegründet.",
    "Er kommt i. d. R. pünktlich.",
    "Das gilt i.d.R. immer.",
    "Geöffnet Mo.–Fr. 9–17 Uhr.",
    "Platz für max. 3 Personen, mind. 2 müssen kommen.",
    "Das sagt Prof. Dr. Schmidt.",
    "Fr. Meier und Hr. Schulz kommen.",
    "Das schrieb Dipl.-Ing. Weber.",
    "Das schrieb Dr.-Ing. Weber.",
    "Ich war bei Dr. med. Müller.",
    "Das prüfte Dr. rer. nat. Schulz.",
    "Ruf an unter Tel. 0241 123456.",
    "Das dauert 2 Std. und 30 Min. pro Tag.",
    "Nimm z. B. Python dafür.",
    "Heinrich V. war König.",
    "J. K. Rowling schrieb es.",
    "Mr. and Mrs. Smith came.",
    "Use Python vs. Rust, i.e. speed vs. safety.",
    "The v2.1.4 vs. v2.2.0 change is small.",
])
def test_abbreviations_do_not_split(sentence):
    assert chunks(sentence + " Danach weiter.") == [sentence, "Danach weiter."]


def test_usw_before_capital_follows_the_spec_not_the_old_normalizer():
    # Das alte test_normalize.py liest „Äpfel usw. Danach …“ als Satzende. Die Spezifikation sagt: nach „usw.“ wird
    # nie geteilt. Die Spezifikation gilt; die Normalisierung bekommt dann beide Sätze in einem Stück.
    assert chunks("Wir kaufen Äpfel usw. Danach gehen wir.") == ["Wir kaufen Äpfel usw. Danach gehen wir."]


# --- Anführungszeichen, Klammern, Markdown, Auslassungen ------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("Er fragte: „Kommst du mit?“ Sie nickte.", ["Er fragte: „Kommst du mit?“", "Sie nickte."]),
    ("„Ja.“ „Nein.“", ["„Ja.“", "„Nein.“"]),
    ("(Das ist „gut.“) Weiter.", ["(Das ist „gut.“)", "Weiter."]),
    ("„Wirklich?!“ Ja, wirklich.", ["„Wirklich?!“", "Ja, wirklich."]),
    ("Das ist **wichtig!** Und das auch.", ["Das ist **wichtig!**", "Und das auch."]),
    ("Hmm… na gut. Los geht's.", ["Hmm… na gut.", "Los geht's."]),
    ("Achtung! wichtig ist nur das.", ["Achtung! wichtig ist nur das."]),  # klein danach: Fortsetzung
])
def test_quotes_brackets_markdown(text, expected):
    assert chunks(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("Mehr unter https://docs.python.org/3/library/re.html. Dort steht alles.",
     ["Mehr unter https://docs.python.org/3/library/re.html.", "Dort steht alles."]),
    ("Schreib an info@beispiel.de. Ich antworte schnell.", ["Schreib an info@beispiel.de.", "Ich antworte schnell."]),
    ("Das läuft mit Node.js. Das ist praktisch.", ["Das läuft mit Node.js.", "Das ist praktisch."]),
])
def test_addresses_at_sentence_end(text, expected):
    assert chunks(text) == expected


# --- Zeilen und Leerraum -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("Zeile eins\r\nZeile zwei\r\n", ["Zeile eins", "Zeile zwei"]),
    ("Steps:\n1. Open the file.\n2. Run the tests.", ["Steps:", "1. Open the file.", "2. Run the tests."]),
    ("Vorgehen:\n1. Die Datei öffnen.\n2. Den Test starten.",
     ["Vorgehen:", "1. Die Datei öffnen.", "2. Den Test starten."]),
    ("**1.** Öffne die Datei\n**2.** Speichere sie", ["**1.** Öffne die Datei", "**2.** Speichere sie"]),
    ("Eins ist gut.\t\tZwei auch.", ["Eins ist gut.", "Zwei auch."]),
])
def test_lines_and_whitespace(text, expected):
    assert chunks(text) == expected


# --- erster Halbsatz -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, words, expected", [
    # Ein Strich zwischen Zahlen ist ein Bereich („zehn bis zwölf“), keine Fuge.
    ("Das dauert 10 – 12 Minuten, dann ist es fertig.", 3, ["Das dauert 10 – 12 Minuten,", "dann ist es fertig."]),
    ("Heute sind es 20 °C – 25 °C, morgen wird es kühler.", 2,
     ["Heute sind es 20 °C – 25 °C,", "morgen wird es kühler."]),
    ("Laut Dr. Müller, unserem Arzt, ist alles gut.", 2, ["Laut Dr. Müller,", "unserem Arzt, ist alles gut."]),
    ("Um 18:57 Uhr: Abfahrt in Aachen.", 2, ["Um 18:57 Uhr:", "Abfahrt in Aachen."]),
    ("Gut. Jetzt, wo alles läuft, testen wir.", 1, ["Gut.", "Jetzt, wo alles läuft, testen wir."]),
    ("Die Preise liegen bei 1,25 €, 2,50 € und 3 €.", 4, ["Die Preise liegen bei 1,25 €,", "2,50 € und 3 €."]),
])
def test_first_clause(text, words, expected):
    assert chunks(text, first_clause_words=words) == expected


# --- kurze Sätze zurückhalten --------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, kw, expected", [
    ("Hi!\n\nWie geht es dir?", {"min_words": 2}, ["Hi!\nWie geht es dir?"]),
    ("Okay. ---", {"min_words": 2}, ["Okay."]),
    ("Ja. Nein. Vielleicht doch.", {"min_words": 2}, ["Ja. Nein.", "Vielleicht doch."]),
    ("Ja, klar, das geht. Gut.", {"min_words": 3, "first_clause_words": 1}, ["Ja, klar, das geht.", "Gut."]),
])
def test_min_words(text, kw, expected):
    assert chunks(text, **kw) == expected


# --- zu lange Sätze ------------------------------------------------------------------------------------------------

def test_long_sentence_is_not_split_inside_a_number_range():
    text = "Wir erwarten morgen tagsüber 20 – 25 Grad bei viel Sonne."
    out = chunks(text, max_chars=40)
    assert len(out) > 1 and all(len(s) <= 40 for s in out), out
    assert "20 – 25" in out[0], out
    assert speakable("".join(out)) == speakable(text)


@pytest.mark.parametrize("text, limit, expected", [
    ("We cannot merge this today because the tests are still failing.", 40,
     ["We cannot merge this today", "because the tests are still failing."]),
    ("Wir können das heute nicht mergen weil die Tests noch scheitern.", 45,
     ["Wir können das heute nicht mergen", "weil die Tests noch scheitern."]),
])
def test_long_sentence_split_before_conjunction(text, limit, expected):
    assert chunks(text, max_chars=limit) == expected


# --- Strom: früh ausgeben, aber erst wenn sicher -------------------------------------------------------------------

def test_coordinated_ordinal_waits_for_the_noun():
    c = SentenceChunker()
    assert c.feed("Sie kamen auf den 3. und 4. Pla") == []
    assert c.feed("tz. G") == ["Sie kamen auf den 3. und 4. Platz."]
    assert c.flush() == ["G"]


def test_compound_abbreviation_split_across_deltas():
    c = SentenceChunker()
    assert c.feed("Das schrieb Dipl.") == []
    assert c.feed("-Ing. W") == []
    assert c.feed("eber. Danach") == ["Das schrieb Dipl.-Ing. Weber."]
    assert c.flush() == ["Danach"]


def test_reset_mid_stream_restores_first_clause_and_drops_held():
    c = SentenceChunker(first_clause_words=2, min_words=2)
    assert c.feed("Okay. Halber Sa") == []
    c.reset()
    assert c.feed("Nach dem Reset, geht es weiter. ") == ["Nach dem Reset,"]
    assert c.flush() == ["geht es weiter."]


def test_random_streams_with_tricky_pieces():
    rng = random.Random(2026)
    pieces = ["Das ist gut. ", "den 3. und 4. Platz ", "1. Öffnen, 2. Speichern ", "Jede 3. Anfrage ",
              "Er wurde 3. Sieger ", "seit 2019. Inzwischen ", "Dipl.-Ing. Weber ", "Mo.–Fr. ", "Dr. med. Müller ",
              "10 – 12 Minuten, ", "20 °C – 25 °C ", "„Ja.“ ", "(gut.) ", "**fett!** ", "Hmm… ", "?! ", "\n",
              "\r\n", "- Punkt\n", "z. B. ", "usw. ", "No. 5 ", "No. ", "mit 17. Das ", "aber ", "weil ",
              "Ein langer Satzteil ohne Zeichen ", "🎉 ", "--- ", "x", "5", ".", ",", " – ", "  "]
    for _ in range(400):
        text = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 30)))
        kw = {"first_clause_words": rng.choice([0, 1, 3]), "max_chars": rng.choice([220, 50, 20]),
              "min_words": rng.choice([1, 1, 2])}
        whole = feed_all(text, **kw)
        assert feed_random(text, rng.random(), **kw) == whole, (text, kw)
        assert speakable("".join(whole)) == speakable(text), (text, kw)
        for s in whole:
            assert s == s.strip() and any(ch.isalnum() for ch in s), (s, text, kw)
            if kw["min_words"] == 1:
                assert len(s) <= kw["max_chars"], (s, text, kw)
