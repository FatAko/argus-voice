"""Making text speakable: code blocks in the stream (also cut up), Markdown, addresses, paths, identifiers, symbols."""
import time

import pytest

from argus_voice.speakable import CodeFenceFilter, speakable


# ---------------------------------------------------------------------------------------------------------------
# speakable(): German
# ---------------------------------------------------------------------------------------------------------------

DE = [
    # Emphasis, headings, quotes, lists
    ("**Wichtig:** das geht.", "Wichtig: das geht."),
    ("Das ist _kursiv_ und *betont* und __fett__.", "Das ist kursiv und betont und fett."),
    ("~~alt~~ neu", "alt neu"),
    ("## Überschrift", "Überschrift"),
    ("## Überschrift\nText", "Überschrift. Text"),
    ("> Ein Zitat", "Ein Zitat"),
    ("- Erstens", "Erstens"),
    ("- Erstens\n- Zweitens", "Erstens. Zweitens"),
    ("1. Erst das\n2) Dann das", "Erst das. Dann das"),
    ("Drei Dinge:\n- Äpfel\n- Birnen", "Drei Dinge: Äpfel. Birnen"),
    ("**Fazit**\nAlles gut.", "Fazit. Alles gut."),
    ("- [ ] offen\n- [x] erledigt", "offen. erledigt"),
    ("→ Fertig", "Fertig"),
    # Ordinals and dates are not lists
    ("14. November ist der Termin.", "14. November ist der Termin."),
    ("Er wurde 3. Sieger, dann 2. Platz.", "Er wurde 3. Sieger, dann 2. Platz."),
    # Numbers, units, abbreviations stay untouched
    ("Normaler Satz mit 3,5 % und 14:00 Uhr.", "Normaler Satz mit 3,5 % und 14:00 Uhr."),
    ("Version 2.1.325 läuft, Python 3.12 auch.", "Version 2.1.325 läuft, Python 3.12 auch."),
    ("z. B. und d.h. bleiben, u.a. auch z.H. Herrn X.", "z. B. und d.h. bleiben, u.a. auch z.H. Herrn X."),
    ("Die Kosten liegen bei 1.000 € (ca. 5 %).", "Die Kosten liegen bei 1.000 € (ca. 5 %)."),
    ("I/O, TCP/IP, und/oder, km/h und 24/7 bleiben.", "I/O, TCP/IP, und/oder, km/h und 24/7 bleiben."),
    ("Ein Open-Source-Projekt mit E-Mail.", "Ein Open-Source-Projekt mit E-Mail."),
    # Links and addresses
    ("Siehe [die Doku](https://x.de/a) dazu.", "Siehe die Doku dazu."),
    ("Siehe [Quelle][1] dazu.", "Siehe Quelle dazu."),
    ("![Logo](logo.png) Text", "Text"),
    ("Mehr unter https://www.github.com/anthropics/claude-code und fertig.",
     "Mehr unter github Punkt com und fertig."),
    ("Siehe github.com/anthropics für mehr.", "Siehe github Punkt com für mehr."),
    ("Läuft auf http://localhost:8080/api jetzt.", "Läuft auf localhost Port 8080 jetzt."),
    ("Wiki: https://de.wikipedia.org/wiki/Foo_(Bar) ok", "Wiki: de Punkt wikipedia Punkt org ok"),
    ("Schreib an max.mustermann@firma.de bitte.", "Schreib an max Punkt mustermann at firma Punkt de bitte."),
    # Inline code: paths, files, identifiers, flags
    ("Ich habe `src/server.ts` geändert.", "Ich habe server Punkt ts geändert."),
    ("Ich habe `README.md` aktualisiert.", "Ich habe README aktualisiert."),
    ("Die `package.json` ist ok.", "Die package Punkt json ist ok."),
    ("Branch `feature/voice` ist gemergt.", "Branch voice ist gemergt."),
    ("Die `.env` und `~/.claude/settings.json` Dateien.", "Die Punkt env und settings Punkt json Dateien."),
    ("Ruf `getUserName` und `my_function` auf.", "Ruf get User Name und my function auf."),
    ("Mit `git push --force` geht es.", "Mit git push force geht es."),
    ("Mit `--model=opus` starten.", "Mit model opus starten."),
    ("Nutze `self.model.generate()` oder `os.path.join`.", "Nutze self model generate oder os path join."),
    ("Die Funktion `foo(x, y)` und `console.log(\"hi\")`.", "Die Funktion foo x y und console log hi."),
    ("Läuft `docker ps` gut? 👍", "Läuft docker ps gut?"),
    ("`/agent-voice` startet es.", "agent voice startet es."),
    ("Siehe C:\\Users\\fatih\\app.py dazu.", "Siehe app Punkt py dazu."),
    # Paths and files in prose
    ("Siehe engine/agent_voice/tts.py Zeile 3.", "Siehe tts Punkt py Zeile 3."),
    ("Siehe ./scripts/run.sh dazu.", "Siehe run Punkt sh dazu."),
    ("Die Datei package.json ist ok.", "Die Datei package Punkt json ist ok."),
    ("Das läuft mit Node.js.", "Das läuft mit Node JS."),
    ("Gib /model ein.", "Gib model ein."),
    ("Ruf console.log() auf, dann error.log lesen.", "Ruf console log auf, dann error Punkt log lesen."),
    ("snake_case im Text", "snake case im Text"),
    ("__init__ ist da", "init ist da"),
    # Stage directions
    ("[seufzt] Na gut. (lacht) Okay.", "Na gut. Okay."),
    ("(kurze Pause) Weiter geht's.", "Weiter geht's."),
    ("*räuspert sich* Also.", "Also."),
    ("Text mit (siehe unten) Klammer.", "Text mit (siehe unten) Klammer."),
    ("(Pause bis 14 Uhr) bleibt.", "(Pause bis 14 Uhr) bleibt."),
    # Symbols
    ("Ergebnis → grün ✓", "Ergebnis zu grün"),
    ("A -> B => C", "A zu B zu C"),
    ("Äpfel & Birnen", "Äpfel und Birnen"),
    ("Das dauert ≈ 5 Minuten, also ~5.", "Das dauert ungefähr 5 Minuten, also ungefähr 5."),
    ("Mit 3 × 4 und 3 * 4 = 12.", "Mit 3 mal 4 und 3 mal 4 gleich 12."),
    ("Setze `x = 1` und `a >= b`.", "Setze x gleich 1 und a größer gleich b."),
    ("Warte… gleich.", "Warte... gleich."),
    ("Das ist gut – oder?", "Das ist gut, oder?"),
    ("PR #42 ist gemergt, C# und C++ auch.", "PR Nummer 42 ist gemergt, C Sharp und C plus plus auch."),
    # HTML, emojis, the rest
    ("<details>Mehr</details>", "Mehr"),
    ("Hallo<br>Welt &amp; Co&nbsp;hier", "Hallo Welt und Co hier"),
    ("<!-- versteckt --> Sichtbar", "Sichtbar"),
    ("✅ Tests grün, ❌ Lint rot 🚀", "Tests grün, Lint rot"),
    ("## 🎉 Ergebnis", "Ergebnis"),
    ("Davor ```py\nx = 1\n``` danach.", "Davor danach."),
    ("Tabelle:\n| a | b |\n|---|---|\n| 1 | 2 |\nEnde.", "Tabelle: Ende."),
]


@pytest.mark.parametrize("raw,expected", DE)
def test_speakable_de(raw, expected):
    assert speakable(raw, "de") == expected


# ---------------------------------------------------------------------------------------------------------------
# speakable(): English
# ---------------------------------------------------------------------------------------------------------------

EN = [
    ("**Important:** it works.", "Important: it works."),
    ("I'm *really* sure it's __bold__ text.", "I'm really sure it's bold text."),
    ("Use **bold** and ***both*** here.", "Use bold and both here."),
    ("## Summary\n- Tests pass\n- Build is green", "Summary. Tests pass. Build is green"),
    ("See https://github.com/x/y.", "See github dot com."),
    ("Check out anthropic.com/news for details.", "Check out anthropic dot com for details."),
    ("Try claude.ai and docs.anthropic.com.", "Try claude dot ai and docs dot anthropic dot com."),
    ("The file package.json is fine.", "The file package dot json is fine."),
    ("I changed `app.py` and `README.md`.", "I changed app dot py and README."),
    ("Open `src/components/UserCard.tsx` now.", "Open User Card dot tsx now."),
    ("Edit vite.config.ts and archive.tar.gz", "Edit vite dot config dot ts and archive dot tar dot gz"),
    ("The `HTTPServer` and `parseJSON` run.", "The HTTP Server and parse JSON run."),
    ("The class `SomeClass` and `MAX_RETRIES`.", "The class Some Class and MAX RETRIES."),
    ("Run `npm install --save-dev`.", "Run npm install save dev."),
    ("*sighs* Fine, I'll do it.", "Fine, I'll do it."),
    ("(laughs softly) Sure.", "Sure."),
    ("<laughs> Sure thing.", "Sure thing."),
    ("A -> B & C ≈ 5 and 3 × 4", "A to B and C about 5 and 3 times 4"),
    ("Q&A session, R&D team", "Q and A session, R and D team"),
    ("He said — wait — no.", "He said, wait, no."),
    ("`a == b` but `a != c` and x ≤ 3", "a equals b but a not equal to c and x less than or equal to 3"),
    ("Write to max@example.com.", "Write to max at example dot com."),
    ("It runs on Node.js 20.", "It runs on Node JS 20."),
    ("Wait… done!", "Wait... done!"),
]


@pytest.mark.parametrize("raw,expected", EN)
def test_speakable_en(raw, expected):
    assert speakable(raw, "en") == expected


@pytest.mark.parametrize("raw,de,en", [
    ("`app.py`", "app Punkt py", "app dot py"),
    ("https://www.github.com", "github Punkt com", "github dot com"),
    ("Tom & Jerry", "Tom und Jerry", "Tom and Jerry"),
    ("a -> b", "a zu b", "a to b"),
    ("≈ 3", "ungefähr 3", "about 3"),
    ("2 × 3", "2 mal 3", "2 times 3"),
    ("Issue #7", "Issue Nummer 7", "Issue number 7"),
    ("`.gitignore`", "Punkt gitignore", "dot gitignore"),
])
def test_language_dependent_words(raw, de, en):
    assert speakable(raw, "de") == de
    assert speakable(raw, "en") == en


def test_language_codes_with_region_and_fallback():
    assert speakable("`app.py`", "en-US") == "app dot py"
    assert speakable("`app.py`", "de-DE") == "app Punkt py"
    assert speakable("`app.py`", "") == "app Punkt py"  # unknown: the language of the conversation is German


@pytest.mark.parametrize("raw", [
    "", "   ", "\n\n", "*", "---", "***", "1)", "-", "🎉🎉", "✅", "| a | b |", "|---|:--:|", "a | b | c",
    "```py\nprint(1)\n```", "```js\nconst a = 1", "[seufzt]", "(laughs)", "<br>", "…", "#",
])
def test_nothing_speakable_left(raw):
    assert speakable(raw, "de") == ""
    assert speakable(raw, "en") == ""


def test_bare_number_is_an_answer_not_an_empty_list_item():
    # "Wie viel ist 8 plus 9?" – "17.": if that were dropped as an empty list item, the answer would stay silent.
    assert speakable("17.", "de") == "17."
    assert speakable("1.", "en") == "1."


def test_plain_sentence_is_untouched():
    for s in ["Das ist ein ganz normaler Satz.", "Er sagte: „Gut.“", "This is fine, isn't it?", "Am 14.11.2026 um 9 Uhr."]:
        assert speakable(s, "de") == s


@pytest.mark.parametrize("raw,expected", DE[:40])
def test_idempotent(raw, expected):
    assert speakable(expected, "de") == expected


def test_fast_enough_for_every_sentence():
    s = "Ich habe **`src/server.ts`** geändert, siehe https://github.com/x/y – das läuft jetzt ~5 % schneller → grün ✅."
    speakable(s, "de")
    t = time.perf_counter()
    for _ in range(1000):
        speakable(s, "de")
    assert time.perf_counter() - t < 1.0  # measured at about 0.05 s; generous because the machine is shared


# ---------------------------------------------------------------------------------------------------------------
# CodeFenceFilter: code blocks in the stream
# ---------------------------------------------------------------------------------------------------------------

def run(pieces):
    f = CodeFenceFilter()
    return "".join(f.feed(p) for p in pieces) + f.flush(), f


def test_block_split_over_pieces_is_removed():
    out, f = run(["Hier der Code:", "\n``", "`python\nprint(1)\n", "x = 2\n`", "``\nUnd fertig."])
    assert out == "Hier der Code:\n\nUnd fertig."
    assert f.removed_blocks == 1


def test_inline_triple_backticks_and_two_blocks():
    out, f = run(["A ```x``` B ```y``` C"])
    assert out == "A  B  C"
    assert f.removed_blocks == 2


def test_inline_code_passes_through():
    out, f = run(["Nimm `ls -la`", " oder ``a`b``", " dafür."])
    assert out == "Nimm `ls -la` oder ``a`b`` dafür."
    assert f.removed_blocks == 0


def test_unclosed_block_stays_silent_until_the_end():
    f = CodeFenceFilter()
    assert f.feed("Text ```js\nconst a = 1") == "Text "
    assert f.in_block
    assert f.feed("\nnoch mehr Code\n") == ""
    assert f.flush() == ""
    assert f.removed_blocks == 1
    assert not f.in_block


def test_tilde_fence_only_at_line_start():
    out, _ = run(["Vorher\n~~~\ncode ~~~ hier\n~~~\nNachher, ~5 Minuten und ~~durch~~."])
    assert out == "Vorher\n\nNachher, ~5 Minuten und ~~durch~~."
    out, _ = run(["Mitten ~~~ im Satz bleibt."])
    assert out == "Mitten ~~~ im Satz bleibt."


def test_longer_fence_needs_longer_close():
    out, f = run(["Vor\n````md\n```py\nx\n```\n````\nNach"])
    assert out == "Vor\n\nNach"
    assert f.removed_blocks == 1


def test_minimal_delay():
    f = CodeFenceFilter()
    assert f.feed("Hallo Welt, ") == "Hallo Welt, "      # no backticks: passes straight through
    assert f.feed("nimm `") == "nimm "                   # only the backtick waits
    assert f.feed("ls` jetzt") == "`ls` jetzt"
    assert f.feed(" und ``") == " und "
    assert f.feed("`bash\nrm -rf x\n``") == ""          # block open, nothing comes out
    assert f.in_block
    assert f.feed("`\nWeiter.") == "\nWeiter."
    assert not f.in_block
    assert f.flush() == ""


def test_backticks_at_the_end_are_released_on_flush():
    f = CodeFenceFilter()
    assert f.feed("Ende mit ``") == "Ende mit "
    assert f.flush() == "``"


def test_flush_resets_for_the_next_answer():
    f = CodeFenceFilter()
    f.feed("Code: ```py\nx = 1")
    assert f.flush() == ""
    assert f.feed("Neue Antwort ohne Code.") == "Neue Antwort ohne Code."
    assert f.flush() == ""
    assert f.removed_blocks == 1
    f.reset()
    assert f.removed_blocks == 0


STREAMS = [
    "Hier der Code:\n```python\nprint(1)\n```\nUnd fertig.",
    "A ```x``` B `inline` C ``zwei`` D",
    "Vorher\n~~~sh\nls ~ ~~\n~~~\nNachher ~5.",
    "Vor\n````md\n```py\nx\n```\n````\nNach",
    "Offen ```js\nconst a = `${b}`;\n",
    "Kein Code, nur `ticks` und ~tilden~~ hier.",
    "  ```\nEingerückt\n  ```\nDanach",
]


@pytest.mark.parametrize("text", STREAMS)
def test_split_at_every_position_gives_same_result(text):
    whole, fw = run([text])
    for i in range(len(text) + 1):
        out, f = run([text[:i], text[i:]])
        assert out == whole, i
        assert f.removed_blocks == fw.removed_blocks
    assert run(list(text))[0] == whole  # character by character


def test_split_into_three_pieces_everywhere():
    text = "Ja ```py\nx = 1\n``` und `y` ~~~ ok\n~~~\nz\n~~~ Ende"
    whole, _ = run([text])
    assert whole == "Ja  und `y` ~~~ ok\n Ende"
    for i in range(len(text) + 1):
        for j in range(i, len(text) + 1):
            assert run([text[:i], text[i:j], text[j:]])[0] == whole, (i, j)


def test_filter_then_speakable():
    out, _ = run(["Ausgabe:\n\n```bash\nls -la\n```\n\n", "Fertig, siehe `app.py`."])
    assert speakable(out, "de") == "Ausgabe: Fertig, siehe app Punkt py."
