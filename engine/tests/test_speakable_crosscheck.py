"""Gegenprüfung von ``speakable``: unabhängig abgeleitete, knifflige Fälle aus der Vorgabe und aus den Tests des alten
Projekts (dort andere Schnittstelle; wo die alte Erwartung der Vorgabe widerspricht, gilt die Vorgabe).

Schwerpunkte: Inhalt darf nie verloren gehen (eine nackte Zahl als Antwort, Beträge |V|, Intervalle [a, b],
hervorgehobene Wörter wie *Pause*), Zahlen bleiben für die Normalisierung stehen, und der Codeblock-Filter liefert bei
jeder Zerstückelung des Stroms dasselbe.
"""
import random
import re
import time

import pytest

from agent_voice2.speakable import CodeFenceFilter, speakable


def run(pieces):
    f = CodeFenceFilter()
    return "".join(f.feed(p) for p in pieces) + f.flush(), f


# ---------------------------------------------------------------------------------------------------------------
# CodeFenceFilter
# ---------------------------------------------------------------------------------------------------------------

FENCE_CASES = [
    # (Strom, erwartete Ausgabe, entfernte Blöcke)
    ("Vorher\r\n```py\r\nx = 1\r\n```\r\nNachher", "Vorher\r\n\r\nNachher", 1),                 # Windows-Zeilenenden
    ("Liste:\n1. Schritt\n   ```bash\n   npm i\n   ```\n2. Weiter", "Liste:\n1. Schritt\n   \n2. Weiter", 1),
    ("Text\n\t```\n\tcode\n\t```\nEnde", "Text\n\t\nEnde", 1),                                    # Tab-Einzug
    ("A\n~~~\nx ``` y\n~~~\nB", "A\n\nB", 1),                     # Backticks schließen keinen Tilden-Block
    ("A\n```\nx\n~~~\nnoch Code\n```\nB", "A\n\nB", 1),           # Tilden schließen keinen Backtick-Block
    ("Text\n~~~~\nx\n~~~\nnoch\n~~~~\nEnde", "Text\n\nEnde", 1),  # kürzerer Tilden-Zaun schließt nicht
    ("```\n```\nLeer", "\nLeer", 1),                              # leerer Block
    ('Vor\n```python title="app.py" {1,3}\nx\n```\nNach', "Vor\n\nNach", 1),  # Info-Zeile mit Leerzeichen
    ("Vier ````x```` inline.", "Vier  inline.", 1),
    ("Erst ```js\nlet a = `x`;\n``` dann", "Erst  dann", 1),      # einzelne Backticks im Block schließen nicht
    ("Zwei Backticks `` am Ende", "Zwei Backticks `` am Ende", 0),
    ("Text ~~~ mitten\n~~~\nBlock\n~~~\nEnde", "Text ~~~ mitten\n\nEnde", 1),  # Tilden mitten in der Zeile: Text
    ("x\n~~ durch ~~ y", "x\n~~ durch ~~ y", 0),
    ("Ende```", "Ende", 1),                                        # Zaun ganz am Schluss: Block ohne Inhalt
    ("Hallo ~", "Hallo ~", 0),
]


@pytest.mark.parametrize("text,expected,blocks", FENCE_CASES)
def test_fence_cases_whole_split_and_char_by_char(text, expected, blocks):
    out, f = run([text])
    assert out == expected
    assert f.removed_blocks == blocks
    assert run(list(text))[0] == expected
    for i in range(len(text) + 1):
        assert run([text[:i], text[i:]])[0] == expected, i


def test_random_partitions_give_the_same_text():
    """Zufällige Zerstückelung (fester Startwert): Ergebnis und Blockzahl hängen nie von den Stücken ab."""
    text = ("Einleitung mit `inline` und ``zwei``.\n```python\nprint('```')\n```\nMitte ~5 Minuten, ~~alt~~.\n"
            "~~~sh\nls ~ ~~\n~~~\n````md\n```\ninnen\n```\n````\nA ```x``` B\nSchluss ```js\noffen")
    whole, fw = run([text])
    assert "print" not in whole and "innen" not in whole and "offen" not in whole and "ls" not in whole
    assert whole.startswith("Einleitung mit `inline` und ``zwei``.\n")
    rng = random.Random(1234)
    for _ in range(300):
        cuts = sorted(rng.sample(range(1, len(text)), rng.randint(1, 12)))
        pieces = [text[a:b] for a, b in zip([0] + cuts, cuts + [len(text)])]
        out, f = run(pieces)
        assert out == whole, pieces
        assert f.removed_blocks == fw.removed_blocks


def test_in_block_follows_the_stream():
    f = CodeFenceFilter()
    assert f.feed("Text\n~~") == "Text\n"
    assert not f.in_block                      # zwei Tilden: noch kein Zaun
    assert f.feed("~") == ""
    assert f.in_block                          # drei Tilden am Zeilenanfang: Zaun steht fest
    assert f.feed("py\nx = 1\n~~") == ""
    assert f.in_block
    assert f.feed("~\nDanach") == "\nDanach"
    assert not f.in_block
    assert f.removed_blocks == 1


def test_tildes_held_at_delta_end_mid_line_are_released():
    f = CodeFenceFilter()
    assert f.feed("ungefähr ~~~") == "ungefähr "  # könnte noch weitergehen, wird aber nie Zaun (nicht am Zeilenanfang)
    assert f.feed(" Text") == "~~~ Text"
    assert f.flush() == ""


def test_shorter_backtick_run_inside_block_does_not_close():
    out, f = run(["A\n````\nx ``` y\n```\n````\nB"])
    assert out == "A\n\nB"
    assert f.removed_blocks == 1


# ---------------------------------------------------------------------------------------------------------------
# speakable(): Inhalt darf nicht verloren gehen
# ---------------------------------------------------------------------------------------------------------------

KEEP_CONTENT = [
    # Eine nackte Zahl ist eine Antwort, kein leerer Listenpunkt („Wie viel ist 8 plus 9?“ – „17.“).
    ("de", "17.", "17."),
    ("de", "42", "42"),
    # Beträge und Mächtigkeiten aus der Mathematik (altes Projekt: „|V| − 1 Durchläufe“) sind keine Tabellen.
    ("de", "|V| − 1 Durchläufe", "V − 1 Durchläufe"),
    ("de", "Für |V| Knoten und |E| Kanten gilt das.", "Für V Knoten und E Kanten gilt das."),
    ("de", "Wenn a || b gilt, dann x.", "Wenn a oder b gilt, dann x."),
    ("en", "Home|About|Contact", "Home, About, Contact"),
    # Eckige Klammern mit Inhalt sind keine Regieanweisung (altes Projekt: „[1]“ und „[a, b]“ bleiben).
    ("de", "Das Intervall [a, b] ist abgeschlossen.", "Das Intervall [a, b] ist abgeschlossen."),
    ("de", "Siehe [1] dazu.", "Siehe [1] dazu."),
    ("de", "Die Liste [1, 2, 3] hat drei Elemente.", "Die Liste [1, 2, 3] hat drei Elemente."),
    # Hervorgehobene Wörter, die zufällig auch Regieanweisungen sein könnten, sind Inhalt.
    ("de", "Mach eine *Pause* jetzt.", "Mach eine Pause jetzt."),
    ("de", "Gönn dir eine *Pause*.", "Gönn dir eine Pause."),
    ("de", "*Lachen* ist gesund.", "Lachen ist gesund."),
    ("en", "Just *smile* and wave.", "Just smile and wave."),
    ("en", "Let's *beat* the record.", "Let's beat the record."),
    # Multiplikation ist keine Hervorhebung: aus „n*m“ darf nicht „nm“ werden.
    ("de", "n+1 und n-1 und n*m.", "n+1 und n-1 und n mal m."),
    ("de", "Die Fläche ist a*b.", "Die Fläche ist a mal b."),
    ("en", "The complexity is O(n*m) here.", "The complexity is O(n times m) here."),
    ("en", "Compute a * b first.", "Compute a times b first."),
    ("en", "Use *args and **kwargs in Python.", "Use args and kwargs in Python."),
]


@pytest.mark.parametrize("lang,raw,expected", KEEP_CONTENT)
def test_content_is_kept(lang, raw, expected):
    assert speakable(raw, lang) == expected


# ---------------------------------------------------------------------------------------------------------------
# speakable(): Regieanweisungen
# ---------------------------------------------------------------------------------------------------------------

STAGE = [
    ("de", "Na ja [seufzt] gut.", "Na ja gut."),                  # altes Projekt (StageFilter)
    ("de", "[froh] Das freut mich!", "Das freut mich!"),          # altes Projekt
    ("en", "[excited] That's great!", "That's great!"),           # Audio-Tags im Stil von ElevenLabs
    ("en", "[clears throat] Well then.", "Well then."),
    ("de", "_flüstert_ Psst, leise.", "Psst, leise."),           # Unterstriche statt Sternchen
    ("de", "Na gut. _seufzt_ Dann eben.", "Na gut. Dann eben."),
    ("de", "Na gut. *seufzt* Dann eben.", "Na gut. Dann eben."),
    ("de", "Na gut *seufzt* dann eben.", "Na gut dann eben."),
    ("de", "Das ist witzig *lacht*.", "Das ist witzig."),
    ("en", "*Pause* Then we go.", "Then we go."),                # allein stehend: Regie
    ("en", "Okay. *sigh* Fine.", "Okay. Fine."),
    ("de", "(Pause) Weiter.", "Weiter."),
    ("de", "- [ ] offen", "offen"),                               # Kontrollkästchen
    ("en", "Note (see below) applies.", "Note (see below) applies."),
]


@pytest.mark.parametrize("lang,raw,expected", STAGE)
def test_stage_directions(lang, raw, expected):
    assert speakable(raw, lang) == expected


# ---------------------------------------------------------------------------------------------------------------
# speakable(): Code, Adressen, Markdown
# ---------------------------------------------------------------------------------------------------------------

CODE_AND_ADDRESSES = [
    # Zuweisungen in Code: kein Unterstrich und kein „=“ für die Stimme
    ("de", "Setze `NODE_ENV=production` vorher.", "Setze NODE ENV gleich production vorher."),
    ("en", "Set `DEBUG=1` first.", "Set DEBUG equals 1 first."),
    ("de", "Mit `--model=opus` starten.", "Mit model opus starten."),        # Schalter bleiben, wie sie waren
    ("de", "Die Variable `$MY_VAR` ist leer.", "Die Variable $MY VAR ist leer."),
    # Namensräume
    ("de", "Rufe `Vec::new()` auf.", "Rufe Vec new auf."),
    ("en", "Use `std::vector` here.", "Use std vector here."),
    # Rechner mit Port ohne http://
    ("de", "Starte auf `localhost:3000`.", "Starte auf localhost Port 3000."),
    ("de", "Öffne localhost:5173 im Browser.", "Öffne localhost Port 5173 im Browser."),
    ("en", "The API runs on 127.0.0.1:8000 now.", "The API runs on 127 dot 0 dot 0 dot 1 port 8000 now."),
    ("de", "Treffen um 14:30 Uhr.", "Treffen um 14:30 Uhr."),                  # Uhrzeit ist kein Port
    # Pfade, Dateien, Bezeichner
    ("de", "Die Datei `.github/workflows/ci.yml` startet CI.", "Die Datei ci Punkt yml startet CI."),
    ("de", "Lies `~/.zshrc` und `/etc/hosts`.", "Lies Punkt zshrc und hosts."),
    ("de", "`CLAUDE.md` und `claude.md`", "CLAUDE und claude Punkt md"),
    ("de", "Version `v2.1.0` und Python `3.12`.", "Version v2.1.0 und Python 3.12."),
    ("de", "Die Klasse `UserService` hat `getById()`.", "Die Klasse User Service hat get By Id."),
    ("en", "Use `npx create-react-app my-app`.", "Use npx create react app my app."),
    ("de", "Die Datei __init__.py fehlt.", "Die Datei init Punkt py fehlt."),
    ("en", "I changed `src/app.py` and **README.md**.", "I changed app dot py and README."),  # altes Projekt
    ("en", "See package.json and config.yaml.", "See package dot json and config dot yaml."),  # altes Projekt
    # Links und Adressen
    ("de", "Klick [hier](https://x.de/a_(b)) jetzt.", "Klick hier jetzt."),
    ("de", "Siehe <https://docs.anthropic.com/de/docs> dazu.", "Siehe docs Punkt anthropic Punkt com dazu."),
    ("de", "Mehr auf https://example.com/path?a=1&b=2 lesen.", "Mehr auf example Punkt com lesen."),
    ("en", "Email me at john.doe@gmail.com today.", "Email me at john dot doe at gmail dot com today."),
    ("de", "[Link](https://example.com)", "Link"),                              # altes Projekt
    # Markdown über mehrere Zeilen
    ("de", "**Wichtig:** bitte *sofort* `anrufen`", "Wichtig: bitte sofort anrufen"),  # altes Projekt
    ("de", "# Titel\nText", "Titel. Text"),                                     # altes Projekt
    ("de", "* Äpfel\n* Birnen", "Äpfel. Birnen"),                               # altes Projekt
    ("de", "1. Erstens\n   - Unterpunkt\n2. Zweitens", "Erstens. Unterpunkt. Zweitens"),
    ("de", "> **Hinweis:** Das ist wichtig.\n> Zweite Zeile.", "Hinweis: Das ist wichtig. Zweite Zeile."),
    ("de", "Setext Titel\n============\nText", "Setext Titel. Text"),
    ("de", "| Name | Wert |\n| --- | --- |\n| a | 1 |", ""),
    ("de", "| Name | Wert", ""),                                                # Tabellenzeile ohne Randstrich
    ("de", "<details>\n<summary>Mehr</summary>\n\nVersteckter Text\n</details>", "Mehr. Versteckter Text"),
    ("de", "<script>alert(1)</script>Sichtbar", "Sichtbar"),
    ("en", "Use <kbd>Ctrl</kbd>+<kbd>C</kbd> to copy.", "Use Ctrl+C to copy."),
    ("de", "### Schritt 2: Konfigurieren ###", "Schritt 2: Konfigurieren"),
    ("en", "1. Run the tests", "Run the tests"),                                # altes Projekt
    # Symbole und Emojis
    ("en", "Build -> deploy", "Build to deploy"),                               # altes Projekt
    ("de", "Das war's – fürs Erste – danke!", "Das war's, fürs Erste, danke!"),
    ("de", "Das ist 10 - 3 = 7.", "Das ist 10 - 3 gleich 7."),
    ("de", "⚠️ Achtung: Das löscht alles.", "Achtung: Das löscht alles."),
    ("de", "Deutschland 🇩🇪 gewinnt, Daumen 👍🏽 hoch, Familie 👨‍👩‍👧 da.", "Deutschland gewinnt, Daumen hoch, Familie da."),
    ("de", "Hallo 🙂 Welt 🎉", "Hallo Welt"),                                    # altes Projekt
    ("de", "Text :-( traurig, um 10:30 wieder froh :)", "Text traurig, um 10:30 wieder froh"),
    ("de", "  viel   Platz  ", "viel Platz"),                                   # altes Projekt
]


@pytest.mark.parametrize("lang,raw,expected", CODE_AND_ADDRESSES)
def test_code_addresses_markdown(lang, raw, expected):
    assert speakable(raw, lang) == expected


@pytest.mark.parametrize("raw,de,en", [
    ("`NODE_ENV=production`", "NODE ENV gleich production", "NODE ENV equals production"),
    ("`localhost:3000`", "localhost Port 3000", "localhost port 3000"),
    ("a*b", "a mal b", "a times b"),
    ("a || b", "a oder b", "a or b"),
    ("x ≠ y, x ≥ 3 ± 1", "x ungleich y, x größer gleich 3 plus minus 1",
     "x not equal to y, x greater than or equal to 3 plus or minus 1"),
])
def test_language_dependent(raw, de, en):
    assert speakable(raw, "de") == de
    assert speakable(raw, "en") == en


# ---------------------------------------------------------------------------------------------------------------
# speakable(): Zahlen, Daten, Einheiten, Abkürzungen bleiben für die Normalisierung stehen
# ---------------------------------------------------------------------------------------------------------------

UNTOUCHED = [
    "17 % von 3.000 € sind 510 €.",                                 # altes Projekt (Satzzerlegung)
    "Der Termin ist am 14. November um 18 Uhr.",
    "Sie wurde am 14.11.2026 geboren und kam auf den 3. Platz.",
    "Das geht z. B. so und kostet ca. 5 Euro.",
    "Mr. Smith said e.g. the README is fine.",
    "-5 °C draußen, Rabatt: -20 %.",
    "Tel. 0241/123456 oder +49 241 123456.",
    "100 km/h und 3/4 Liter, 24/7 erreichbar.",
    "Python 3.12.1 und Node 20.x, Kapitel 1.2.3.",
    "Am 3.10. ist frei, Nr. 5 auch.",
    "3. Oktober ist Feiertag.",
    "v2.1.4 vs. v2.2.0",
    "It took 300ms, about 0.3 s, sometimes 1.5s.",
    "In the 1990s we had 17% and Python 3.12.",
    "Seite 3–5 lesen.",
    "O(n log n) ist schnell.",
    "Die x-Achse, die E-Mail und das T-Shirt.",
    "Ich hab's dir gesagt, so geht's.",
    "Heinrich V. war König.",
    "Mr. Smith lives in the U.S.A. since 9 a.m.",
]


@pytest.mark.parametrize("text", UNTOUCHED)
def test_numbers_and_abbreviations_untouched(text):
    lang = "en" if re.search(r"\b(?:the|It|In|vs)\b", text) else "de"
    assert speakable(text, lang) == text


# ---------------------------------------------------------------------------------------------------------------
# Eigenschaften
# ---------------------------------------------------------------------------------------------------------------

ALL_CASES = ([(lang, raw) for lang, raw, _ in KEEP_CONTENT + STAGE + CODE_AND_ADDRESSES]
             + [("de", t) for t in UNTOUCHED])


def test_no_markdown_or_code_characters_reach_the_voice():
    """Backticks, Sternchen, Unterstriche, senkrechte Striche und Rauten bleiben nie übrig."""
    for lang, raw in ALL_CASES:
        out = speakable(raw, lang)
        assert not re.search(r"[`*_|]|~~|\]\(|#", out), (raw, out)


def test_idempotent():
    """Ein zweiter Durchgang ändert nichts mehr."""
    for lang, raw in ALL_CASES:
        once = speakable(raw, lang)
        assert speakable(once, lang) == once, (raw, once)


def test_long_messy_sentence_is_fast():
    """Ein Satz an der Längengrenze des Zerlegers (220 Zeichen) mit allem, was teuer sein könnte."""
    s = ("**Wichtig:** `NODE_ENV=production` in `~/.config/app/settings.json` setzen, dann *Pause* machen; |V| "
         "und [a, b] prüfen, https://github.com/x/y öffnen, n*m ≈ 5 × 3 → grün ✅ (lacht) _seufzt_ [froh] ~~alt~~")
    assert len(s) >= 200
    speakable(s, "de")
    t = time.perf_counter()
    for _ in range(1000):
        speakable(s, "de")
    assert time.perf_counter() - t < 1.5  # großzügig: die Maschine ist geteilt


@pytest.mark.parametrize("raw", ["*" * 400, "**a " * 100, "__a " * 100, "~~a " * 100, "[" * 400, "(" * 400 + "lacht",
                                 "|" * 400, "a." * 200, "/a" * 200, "`a " * 100, "<a " * 100, "*lacht " * 60])
def test_pathological_input_stays_fast(raw):
    t = time.perf_counter()
    speakable(raw, "de")
    assert time.perf_counter() - t < 0.05
