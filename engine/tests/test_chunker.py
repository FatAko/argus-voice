"""Satzgrenzen im Strom: Claudes Antwort wird satzweise gesprochen, egal wie zerstückelt der Text ankommt."""
import random
import re

import pytest

from agent_voice2.chunker import SentenceChunker, count_words


def feed_all(text, **kw):
    """Alles auf einmal füttern, dann ``flush``."""
    c = SentenceChunker(**kw)
    return c.feed(text) + c.flush()


def feed_steps(text, step, **kw):
    """In Stücken fester Länge füttern (``step=1``: Zeichen für Zeichen)."""
    c = SentenceChunker(**kw)
    out = []
    for i in range(0, len(text), step):
        out += c.feed(text[i:i + step])
    return out + c.flush()


def chunks(text, **kw):
    """Ergebnis beim Füttern auf einmal; prüft nebenbei, dass Zeichen für Zeichen dasselbe herauskommt."""
    whole = feed_all(text, **kw)
    for step in (1, 2, 3, 7):
        assert feed_steps(text, step, **kw) == whole, f"Stückgröße {step} weicht ab"
    return whole


def speakable(text):
    """Alle Buchstaben und Ziffern eines Textes in Reihenfolge (um zu prüfen, dass nichts verloren geht)."""
    return [ch for ch in text if ch.isalnum()]


# --- einfache Sätze ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("Das ist gut. Und das auch! Wirklich?", ["Das ist gut.", "Und das auch!", "Wirklich?"]),
    ("This works. Does it? Yes!", ["This works.", "Does it?", "Yes!"]),
    ("Wirklich?! Ja!? Gut.", ["Wirklich?!", "Ja!?", "Gut."]),
    ("Moment… Ich prüfe das. Hmm... Okay.", ["Moment…", "Ich prüfe das.", "Hmm...", "Okay."]),
    ("Ich habe 3 Fehler gefunden. 2 davon sind behoben.", ["Ich habe 3 Fehler gefunden.", "2 davon sind behoben."]),
    ("Fertig. **Achtung:** Das ist wichtig.", ["Fertig.", "**Achtung:** Das ist wichtig."]),
    ("Die Ausgabe ist leer. `main()` ruft `run()` auf.", ["Die Ausgabe ist leer.", "`main()` ruft `run()` auf."]),
    ("Über Nacht lief alles. Ärger gab es nicht.", ["Über Nacht lief alles.", "Ärger gab es nicht."]),
])
def test_splits_sentences(text, expected):
    assert chunks(text) == expected


@pytest.mark.parametrize("text", [
    "Das war… na ja, eher mittel.",  # Kleinbuchstabe nach dem Satzzeichen: Fortsetzung
    "„Kommst du?“, fragte sie leise.",
    "\"Is it done?\" she asked quietly.",
    "Das ist so (wirklich!) gut gelaufen.",
])
def test_lowercase_continuation_is_no_boundary(text):
    assert chunks(text) == [text]


def test_old_regression_text():
    text = ("Die Wahrscheinlichkeit ist 91 durch 216. Das sind etwa 42 %. "
            "Am einfachsten rechnest du über das Gegenereignis.")
    assert chunks(text) == ["Die Wahrscheinlichkeit ist 91 durch 216.", "Das sind etwa 42 %.",
                            "Am einfachsten rechnest du über das Gegenereignis."]


# --- Zahlen, Daten, Ordnungszahlen ------------------------------------------------------------------------------------

@pytest.mark.parametrize("first", [
    "Das sind 1.5 Liter.",
    "Das kostet 1,25 Euro.",
    "Das sind 3.000 Euro.",
    "Sie wurde am 14.11.2026 geboren.",
    "Wir nutzen Version 2.1.4 dafür.",
    "Der Zug fährt um 18:57 ab.",
    "17 % von 3.000 € sind 510 €.",
])
def test_numbers_are_never_split(first):
    assert chunks(first + " Danach geht es weiter.") == [first, "Danach geht es weiter."]


def test_version_number_at_sentence_end():
    assert chunks("Wir nutzen Python 3.12. Das ist neu.") == ["Wir nutzen Python 3.12.", "Das ist neu."]


@pytest.mark.parametrize("text", [
    "Der Termin ist am 14. November um 18 Uhr.",
    "Wir sehen uns am 1. Mai wieder.",
    "Das gilt bis 3. Okt. 2026 so.",
    "Das war schon der 3. Versuch heute.",
    "Im 21. Jahrhundert ist das normal.",
    "Ich mache das zum 2. Mal.",
    "Sie kam auf den 3. Platz.",
])
def test_ordinals_are_no_boundary(text):
    assert chunks(text + " Gut so.") == [text, "Gut so."]


@pytest.mark.parametrize("text, expected", [
    ("Du nimmst 1 % und multiplizierst das mit 17. Das ergibt 510 €.",
     ["Du nimmst 1 % und multiplizierst das mit 17.", "Das ergibt 510 €."]),
    ("Das passiert im Jahr 2026. Danach nicht mehr.", ["Das passiert im Jahr 2026.", "Danach nicht mehr."]),
    ("It costs 17. The total is 20.", ["It costs 17.", "The total is 20."]),
    ("Es war am 3. Der Termin wurde verschoben.", ["Es war am 3.", "Der Termin wurde verschoben."]),
    ("Das Ergebnis ist 42. Wahnsinn, oder?", ["Das Ergebnis ist 42.", "Wahnsinn, oder?"]),
])
def test_number_at_sentence_end_is_a_boundary(text, expected):
    assert chunks(text) == expected


def test_numbered_list_markers_are_no_boundary():
    assert chunks("Wir haben zwei Optionen: 1. Die schnelle Variante.") == [
        "Wir haben zwei Optionen: 1. Die schnelle Variante."]
    assert chunks("Hier die Schritte:\n1. Datei öffnen\n2. Die Tests starten\n") == [
        "Hier die Schritte:", "1. Datei öffnen", "2. Die Tests starten"]


def test_date_with_spaces_is_no_boundary():
    assert chunks("Das war am 14. 11. 2026 in Berlin.") == ["Das war am 14. 11. 2026 in Berlin."]


# --- Abkürzungen und Initialen ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("sentence", [
    "Nimm z. B. Python dafür.",
    "Wir brauchen Zeit, d. h. Montag wird knapp.",
    "Es kamen u. a. Anna und Ben.",
    "Er nutzt Python bzw. Rust dafür.",
    "Das kostet ca. 5 Euro.",
    "Siehe Nr. 3 in der Liste.",
    "Ich habe Dr. Müller gefragt.",
    "Das sagt Hr. Meier.",
    "Das sagt Fr. Schulz.",
    "Wir brauchen Kabel, Stecker usw. Alles liegt bereit.",
    "We need cables, plugs, etc. All of it is ready.",
    "Das steht vgl. Kapitel 2 im Handbuch.",
    "Wir melden uns ggf. Montag.",
    "Es kommt evtl. Regen.",
    "Der Preis ist inkl. Versand.",
    "Der Preis ist zzgl. MwSt. angegeben.",
    "Das steht auf S. 12 im Buch.",
    "Das regelt Abs. 2 des Vertrags.",
    "Das kostet 5 Mio. Euro.",
    "Das kostet 2 Mrd. Dollar.",
    "Use a tool, e.g. Python for this.",
    "Use the main one, i.e. Python for this.",
    "Nimm z.B. Python dafür.",
    "I asked Mr. Smith today.",
    "I asked Mrs. Smith today.",
    "I asked Ms. Jones today.",
    "It is Python vs. Rust again.",
    "It takes approx. 5 minutes.",
    "Look at No. 5 in the list.",
    "We flew to St. Louis yesterday.",
    "J. R. R. Tolkien schrieb den Herrn der Ringe.",
    "Das schrieb Prof. Dr. Weber.",
])
def test_abbreviations_and_initials_are_no_boundary(sentence):
    assert chunks(sentence + " Danach weiter.") == [sentence, "Danach weiter."]


@pytest.mark.parametrize("text, expected", [
    # „No.“ ist nur vor einer Ziffer eine Abkürzung, „ms“ (Millisekunden) nie: Groß- und Kleinschreibung zählt.
    ("No. That is wrong.", ["No.", "That is wrong."]),
    ("The answer is no. We stop here.", ["The answer is no.", "We stop here."]),
    ("Das dauert 5 ms. Danach geht es weiter.", ["Das dauert 5 ms.", "Danach geht es weiter."]),
    ("Vgl. Kapitel 2. Dort steht mehr.", ["Vgl. Kapitel 2.", "Dort steht mehr."]),
])
def test_abbreviation_lookalikes(text, expected):
    assert chunks(text) == expected


def test_abbreviation_inside_brackets_before_sentence_end():
    assert chunks("Das kostet 5 € (inkl. MwSt.). Danach kommt mehr.") == [
        "Das kostet 5 € (inkl. MwSt.).", "Danach kommt mehr."]


# --- Adressen, Dateinamen, Anführungszeichen, Klammern ----------------------------------------------------------------

def test_urls_and_file_names():
    assert chunks("Öffne app.py und www.example.com im Browser. Dann siehst du es.") == [
        "Öffne app.py und www.example.com im Browser.", "Dann siehst du es."]
    assert chunks("Siehe www.example.com. Öffne src/app.py. Fertig.") == [
        "Siehe www.example.com.", "Öffne src/app.py.", "Fertig."]
    assert chunks("Die Datei `config.json` fehlt. Lege sie an.") == ["Die Datei `config.json` fehlt.", "Lege sie an."]


@pytest.mark.parametrize("text, expected", [
    ("Er sagte: „Das ist gut.“ Dann ging er.", ["Er sagte: „Das ist gut.“", "Dann ging er."]),
    ("He said \"Stop!\" Then he left.", ["He said \"Stop!\"", "Then he left."]),
    ("She wrote “Done.” Then she left.", ["She wrote “Done.”", "Then she left."]),
    ("(Siehe oben.) Weiter geht es.", ["(Siehe oben.)", "Weiter geht es."]),
    ("Er rief »Halt!« Alle blieben stehen.", ["Er rief »Halt!«", "Alle blieben stehen."]),
    ("Das ist **wirklich wichtig.** Merk dir das.", ["Das ist **wirklich wichtig.**", "Merk dir das."]),
])
def test_closing_marks_stay_with_the_sentence(text, expected):
    assert chunks(text) == expected


# --- Zeilen -----------------------------------------------------------------------------------------------------------

def test_newlines_end_lines_paragraphs_and_list_items():
    text = "## Ergebnis\nAlles läuft\n\n- Punkt eins\n- Punkt zwei\n\nDas war es. Gut so"
    assert chunks(text) == ["## Ergebnis", "Alles läuft", "- Punkt eins", "- Punkt zwei", "Das war es.", "Gut so"]


def test_lines_without_speakable_content_are_dropped():
    text = "Tabelle:\n| a | b |\n|---|---|\n---\n🎉\n\n...\nEnde."
    assert chunks(text) == ["Tabelle:", "| a | b |", "Ende."]


def test_abbreviation_at_line_end_still_ends_the_line():
    assert chunks("Das gilt z. B.\nNeue Zeile.") == ["Das gilt z. B.", "Neue Zeile."]


# --- Strom: Ergebnis unabhängig von den Stücken -----------------------------------------------------------------------

MIXED = (
    "Klar, das mache ich. Ich habe die Datei app.py geprüft, und sie sieht gut aus. Der Termin ist am 14. November "
    "um 18:57 Uhr. Das kostet ca. 1,25 € bzw. 3.000 € im Jahr. Er sagte: „Das ist gut.“ Danach (siehe oben.) ging "
    "es weiter.\n\n## Schritte\n1. Datei öffnen\n2. Speichern\n\nIt costs 17. The total is approx. 20, e.g. for "
    "Mr. Smith. Wirklich?! Ja… Okay. Fertig"
)


@pytest.mark.parametrize("step", [1, 2, 3, 4, 5, 7, 11, 13, 64, 1000])
def test_streaming_is_independent_of_delta_size(step):
    assert feed_steps(MIXED, step) == feed_all(MIXED)


def test_streaming_mixed_text_result():
    assert feed_all(MIXED) == [
        "Klar, das mache ich.",
        "Ich habe die Datei app.py geprüft, und sie sieht gut aus.",
        "Der Termin ist am 14. November um 18:57 Uhr.",
        "Das kostet ca. 1,25 € bzw. 3.000 € im Jahr.",
        "Er sagte: „Das ist gut.“",
        "Danach (siehe oben.) ging es weiter.",
        "## Schritte",
        "1. Datei öffnen",
        "2. Speichern",
        "It costs 17.",
        "The total is approx. 20, e.g. for Mr. Smith.",
        "Wirklich?!",
        "Ja…",
        "Okay.",
        "Fertig",
    ]


def test_random_deltas_with_all_options_give_the_same_sentences():
    rng = random.Random(7)
    pieces = ["Das ist gut. ", "am 14. November ", "der 3. Versuch ", "mit 17. Das ", "z. B. ", "usw. ",
              "Dr. Müller ", "e.g. ", "app.py ", "1,25 ", "18:57 ", "„Gut.“ ", "(oben.) ", "\n", "- Punkt\n",
              "Hmm… ", "Ich prüfe das, ", "aber ", "und dann ", "weil es geht; ", "– so – ", "No. ", "Ja. ",
              "Ein recht langer Satzteil ohne Satzzeichen ", "🎉 ", "--- "]
    for _ in range(300):
        text = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 30)))
        kw = {"first_clause_words": rng.choice([0, 2, 4]), "max_chars": rng.choice([220, 60, 30]),
              "min_words": rng.choice([1, 2, 3])}
        whole = feed_all(text, **kw)
        c = SentenceChunker(**kw)
        out, i = [], 0
        while i < len(text):
            n = rng.randint(1, 9)
            out += c.feed(text[i:i + n])
            i += n
        assert out + c.flush() == whole, (text, kw)
        assert speakable("".join(whole)) == speakable(text), "es darf nichts Sprechbares verloren gehen"
        for s in whole:
            assert s == s.strip() and any(ch.isalnum() for ch in s), s


def test_sentence_is_emitted_as_soon_as_the_next_one_starts():
    c = SentenceChunker()
    assert c.feed("Das ist gu") == []
    assert c.feed("t.") == []  # Zahl, Abkürzung oder Satzende? Noch offen.
    assert c.feed(" ") == []
    assert c.feed("U") == ["Das ist gut."]
    assert c.feed("nd weiter") == []
    assert c.flush() == ["Und weiter"]


def test_number_split_across_deltas():
    c = SentenceChunker()
    assert c.feed("Das sind 1.") == []
    assert c.feed("5 Liter. G") == ["Das sind 1.5 Liter."]
    assert c.flush() == ["G"]


def test_ordinal_waits_for_the_whole_next_word():
    c = SentenceChunker()
    assert c.feed("Es war am 3. Nov") == []  # „Nov“ könnte „November“ werden, oder „Novum“
    assert c.feed("ember. Gut") == ["Es war am 3. November."]


# --- flush und reset --------------------------------------------------------------------------------------------------

def test_flush_returns_rest_and_empties_the_buffer():
    c = SentenceChunker()
    assert c.feed("Erster Satz. Zweiter Satz ohne Punkt") == ["Erster Satz."]
    assert c.flush() == ["Zweiter Satz ohne Punkt"]
    assert c.flush() == []
    assert c.feed("Neu. ") == []
    assert c.flush() == ["Neu."]


def test_flush_of_abbreviation_and_number_at_the_end():
    assert feed_all("Wir sehen uns am 3.") == ["Wir sehen uns am 3."]
    assert feed_all("Das ist z. B.") == ["Das ist z. B."]
    assert feed_all("Das ist gut.   \n  ") == ["Das ist gut."]


def test_empty_and_whitespace_input():
    c = SentenceChunker()
    assert c.feed("") == []
    assert c.feed("   \n\n ") == []
    assert c.flush() == []


def test_reset_forgets_everything():
    c = SentenceChunker(min_words=2)
    assert c.feed("Ok. Halber Satz") == []
    c.reset()
    assert c.feed("Neuer Anfang hier. ") == []
    assert c.flush() == ["Neuer Anfang hier."]


# --- erster Halbsatz (first_clause_words) -----------------------------------------------------------------------------

def test_first_clause_is_emitted_early():
    c = SentenceChunker(first_clause_words=3)
    assert c.feed("Ich habe die Datei geprüft,") == []  # Komma in einer Zahl? Erst der Leerraum entscheidet.
    assert c.feed(" und") == ["Ich habe die Datei geprüft,"]
    assert c.feed(" sie sieht gut aus. Danach, ganz klar, testen wir.") == ["und sie sieht gut aus."]
    assert c.flush() == ["Danach, ganz klar, testen wir."]  # nur der erste Satz wird früh geteilt


@pytest.mark.parametrize("text, expected", [
    ("Kurz gesagt: Das hier ist ein Test.", ["Kurz gesagt:", "Das hier ist ein Test."]),
    ("Ich habe es geprüft; alles läuft.", ["Ich habe es geprüft;", "alles läuft."]),
    ("Erstens das hier – zweitens nicht.", ["Erstens das hier –", "zweitens nicht."]),
    ("Sure thing, I will check it now.", ["Sure thing,", "I will check it now."]),
])
def test_first_clause_at_colon_semicolon_dash_comma(text, expected):
    assert chunks(text, first_clause_words=2) == expected


def test_first_clause_needs_enough_words():
    # „Ja,“ ist zu kurz; der Halbsatz bis zum nächsten Komma reicht.
    assert chunks("Ja, das ist richtig, aber ich prüfe noch, ob alles passt.", first_clause_words=4) == [
        "Ja, das ist richtig,", "aber ich prüfe noch, ob alles passt."]
    assert chunks("Ja, gut.", first_clause_words=4) == ["Ja, gut."]


def test_first_clause_ignores_number_commas_and_is_off_by_default():
    assert chunks("Das kostet 1,25 Euro, nicht mehr.", first_clause_words=3) == [
        "Das kostet 1,25 Euro,", "nicht mehr."]
    assert chunks("Klar, das mache ich, sofort.") == ["Klar, das mache ich, sofort."]


def test_first_clause_only_once_until_reset():
    c = SentenceChunker(first_clause_words=1)
    assert c.feed("Klar, das geht. Und, ja, das auch. ") == ["Klar,", "das geht."]
    assert c.flush() == ["Und, ja, das auch."]
    assert c.feed("Neue Antwort, gleiche Instanz. ") == []  # flush ist kein reset
    assert c.flush() == ["Neue Antwort, gleiche Instanz."]
    c.reset()
    assert c.feed("Nach dem Reset, wieder früh. ") == ["Nach dem Reset,"]


# --- kurze Sätze zurückhalten (min_words) -----------------------------------------------------------------------------

def test_short_sentence_is_prepended_to_the_next():
    assert chunks("Okay. Ich prüfe das jetzt.", min_words=2) == ["Okay. Ich prüfe das jetzt."]
    assert chunks("Ja. Gut. Weiter geht es.", min_words=3) == ["Ja. Gut. Weiter geht es."]
    assert chunks("Okay. Ich prüfe das jetzt.") == ["Okay.", "Ich prüfe das jetzt."]


def test_short_sentence_at_the_end_comes_with_flush():
    c = SentenceChunker(min_words=2)
    assert c.feed("Das ist erledigt. Fertig. ") == ["Das ist erledigt."]
    assert c.flush() == ["Fertig."]
    assert feed_all("Okay. Und", min_words=3) == ["Okay. Und"]


def test_short_line_keeps_its_line_break_when_joined():
    assert chunks("Hier:\n- A\n- B\n", min_words=2) == ["Hier:\n- A", "- B"]


def test_count_words():
    assert count_words("Okay.") == 1
    assert count_words("– Ja , gut !") == 2
    assert count_words("1. Datei öffnen") == 3


# --- zu lange Sätze (max_chars) ---------------------------------------------------------------------------------------

LONG_DE = ("Wir haben heute sehr viele Dinge erledigt, die Datei wurde angepasst, die Tests laufen wieder durch und "
           "die Dokumentation ist jetzt auch aktuell, aber es fehlt noch der letzte Schritt mit dem Deployment.")
LONG_EN = ("This is a rather long sentence with many words but it should be split because it is far too long for "
           "the voice and so we cut it.")


@pytest.mark.parametrize("text, limit", [(LONG_DE, 80), (LONG_DE, 60), (LONG_EN, 50), (LONG_EN, 40)])
def test_long_sentences_are_split_under_max_chars(text, limit):
    out = chunks(text, max_chars=limit)
    assert len(out) > 1
    assert all(len(s) <= limit for s in out), out
    assert speakable("".join(out)) == speakable(text)


def test_long_sentence_split_points():
    # Jeweils die letzte Fuge, die unter der Grenze bleibt: hier zweimal ein Komma.
    assert chunks(LONG_DE, max_chars=80) == [
        "Wir haben heute sehr viele Dinge erledigt, die Datei wurde angepasst,",
        "die Tests laufen wieder durch und die Dokumentation ist jetzt auch aktuell,",
        "aber es fehlt noch der letzte Schritt mit dem Deployment.",
    ]
    # Liegt das nächste Komma hinter der Grenze, wird vor der Konjunktion geteilt.
    assert chunks("Die Tests laufen wieder durch und die Dokumentation ist jetzt auf dem neuesten Stand, "
                  "aber es fehlt noch etwas.", max_chars=60) == [
        "Die Tests laufen wieder durch",
        "und die Dokumentation ist jetzt auf dem neuesten Stand,",
        "aber es fehlt noch etwas.",
    ]
    assert chunks("Eins zwei drei vier fünf sechs; sieben acht neun zehn elf zwölf.", max_chars=40) == [
        "Eins zwei drei vier fünf sechs;", "sieben acht neun zehn elf zwölf."]
    assert chunks("Eins zwei drei vier fünf sechs – sieben acht neun zehn elf zwölf.", max_chars=40) == [
        "Eins zwei drei vier fünf sechs –", "sieben acht neun zehn elf zwölf."]
    assert chunks("We looked at all the options but the first one is clearly the best.", max_chars=40) == [
        "We looked at all the options", "but the first one is clearly the best."]


def test_long_text_without_any_split_point():
    assert chunks("a" * 25 + " " + "b" * 25, max_chars=30) == ["a" * 25, "b" * 25]
    assert chunks("x" * 50, max_chars=20) == ["x" * 20, "x" * 20, "x" * 10]


def test_default_max_chars_keeps_normal_sentences_whole():
    sentence = "Ich habe die Datei geprüft, die Tests laufen und die Dokumentation ist aktuell."
    assert chunks(sentence + " Gut.") == [sentence, "Gut."]


def test_max_chars_must_be_sensible():
    with pytest.raises(ValueError):
        SentenceChunker(max_chars=5)


# --- Laufzeit ---------------------------------------------------------------------------------------------------------

def test_char_by_char_feeding_is_fast():
    import time
    text = MIXED * 20
    c = SentenceChunker(first_clause_words=3, min_words=2)
    t0 = time.perf_counter()
    out = []
    for ch in text:
        out += c.feed(ch)
    out += c.flush()
    elapsed = time.perf_counter() - t0
    assert len(out) > 100
    assert elapsed < 0.5, f"{elapsed * 1000:.0f} ms für {len(text)} Zeichen"
    assert not any(re.fullmatch(r"\W*", s) for s in out)
