# agent-voice-2

> **Standardstimmen seit 19.11.2026:** Deutsch spricht der **Butler** (Qwen3-TTS 0.6B über MLX, `voice_de: butler`, Aufnahme `engine/models/butler.wav`; erster Ton 0,13–0,14 s auf einem M1 Pro), Englisch ebenfalls der **Butler** (eine Stimme für beide Sprachen; Spencer/Phonon per `voice_en: Spencer`). Die Tabellen unten beschreiben die frühere Auswahl (Liesel/Hadley); beide bleiben per `voice_de: liesel` / `voice_en: Hadley` wählbar.


Sprachmodus für Claude Code, zweisprachig: Du sprichst Deutsch oder Englisch, Claude antwortet in derselben Sprache
mit Stimme, während es arbeitet. Gedacht und gehandelt wird ausschließlich vom Modell, das in Claude Code per `/model`
gewählt ist, mit allen Werkzeugen, Berechtigungen und dem Verlauf der laufenden Sitzung. Hören und Sprechen laufen
lokal auf dem Mac (Apple Silicon):

- **Hören:** NVIDIA **Parakeet TDT 0.6B v3** (CC-BY-4.0), erkennt Deutsch und Englisch ohne Einstellung.
- **Sprechen:** Deutsch mit Zyphra **ZONOS3-Mini** (Apache-2.0, 44,1 kHz), Englisch mit Gradium **Phonon 31M**
  (Apache-2.0), je mit einer muttersprachlichen Stimme. Kein Qwen-Modell im Spiel.

Audio verlässt den Rechner nie; zu Claude geht nur der erkannte Text.

```
/agent-voice-2          Sprachmodus an oder aus
```

Nachfolger von [`agent-voice`](../agent-voice). Was besser ist und was nicht, steht unter
[Gegenüber dem Vorgänger](#gegenüber-dem-vorgänger); die Belege unter [Gemessene Werte](#gemessene-werte) und in
`docs/`.

## Einrichtung

Voraussetzungen: macOS auf Apple Silicon, [uv](https://docs.astral.sh/uv/), rund 4,5 GB Platz (Modelle: Parakeet 2,3 GB,
meist schon im Hugging-Face-Cache; ZONOS3 1,3 GB; Phonon mit Stimmen 0,13 GB; Python-Umgebung rund 0,8 GB). Neu geladen
werden also rund 2,2 GB. Das Terminal braucht die Mikrofon-Berechtigung.

```bash
claude plugin marketplace add ~/dev/agent-voice-v2
claude plugin install agent-voice-2@agent-voice-2
```

Dann in Claude Code, einmalig:

```
/agent-voice-2 setup
```

Das richtet die Python-Umgebung unter `~/.claude/agent-voice-v2/venv` ein (außerhalb des Plugins: Claude Code kopiert
Plugins ohne symbolische Links in seinen Cache), lädt die Modelle und rechnet einmalig einen Vorrat an geprüften Sätzen:
Quittungen, häufige Kurzsätze und Werkzeug-Ansagen, je dreimal gesprochen und von Parakeet nachgehört (einige Minuten).
Danach startet der Sprachmodus in wenigen Sekunden.

Das alte Plugin `agent-voice` bleibt davon unberührt; beide lassen sich nebeneinander installieren (eigener Befehl,
eigene Umgebung, eigener Zustandsordner).

## Bedienung

Einfach lossprechen, auf Deutsch oder Englisch. Über dem Prompt steht eine Statuszeile:

```
🎙 hört zu DE ▅  „Kannst du die Tests laufen lassen“                   1.6 s  stumm aus
```

| Was | Wie |
|---|---|
| Sprachmodus an / aus | `/agent-voice-2` (oder `aus`), Taste `aus` in der Statuszeile |
| Sprache wechseln | einfach in der anderen Sprache weitersprechen |
| Claude unterbrechen | reinreden; „Stopp“, „Warte mal“, „Das reicht“, „Stop“, „Wait“, „Hold on“, „Never mind“ halten an, ohne eine neue Frage zu stellen |
| Lange Antwort beenden | `/agent-voice-2 still` oder die Taste `still`; Esc bricht den Turn wie gewohnt ab |
| Mikrofon stumm | `/agent-voice-2 stumm` / `laut` oder die Taste in der Statuszeile |
| Etwas sagen, während Claude arbeitet | einfach sprechen: Claude bekommt es beim nächsten Schritt nachgereicht |
| Zustand und Messwerte | `/agent-voice-2 status` |

Einstellungen mit `/plugin configure agent-voice-2`: `language` (Startsprache für Begrüßung und Ansagen),
`backend` (`mixed` = Deutsch ZONOS3, Englisch Phonon, Standard; `zonos`; `phonon`, das für Deutsch Phonon 40M
braucht und ohne es auf ZONOS3 ausweicht), `voice_de`, `voice_en`, `effort`, `acknowledge`, `greeting`, `input`,
`output`.

### Stimmen

Voreingestellt sind die in den Messungen besten Stimmen, beide weiblich. Männliche gibt es auch (gemessen wie in
[docs/STIMME.md](docs/STIMME.md), UTMOS = geschätzte Natürlichkeit):

| Sprache | Stimme | Einstellung | UTMOS | Bemerkung |
|---|---|---|---|---|
| Deutsch | **Liesel** (weiblich, Standard) | `voice_de: liesel` | 4,04 | kleinster Akzentabstand aller Kandidaten (0,153) |
| Deutsch | Wolfgang (männlich) | `voice_de: wolfgang` | 3,50 | ebenso muttersprachlich (0,155), klingt weniger natürlich |
| Deutsch | Thorsten (männlich, aus freien Aufnahmen geklont) | `voice_de: ~/.claude/agent-voice-v2/stimmen/de_M_thorsten.wav` | 3,75 | Vorlese-Tonfall |
| Englisch | **Hadley** (weiblich, Standard) | `voice_en: Hadley` | 4,49 | |
| Englisch | Toby, Easton, Micah, Edwin (männlich) | `voice_en: Toby` usw. | 4,38–4,42 | Toby und Edwin britisch |

Englische Werte aus dem Vergleich aller mitgelieferten Phonon-Stimmen ([docs/phonon-stimmen-en.json](docs/phonon-stimmen-en.json)),
deutsche aus dem Prüfstand. Alle 102 Phonon-Stimmen stehen mit Beschreibung in `voices.jsonl` im Hugging-Face-Cache
(`models--gradium--phonon-voices`), die 27 ZONOS3-Stimmen in `models--mlx-community--ZONOS3-Mini/…/voices/` (für
Deutsch passen nur Liesel und Wolfgang). Eigene Aufnahmen (.wav, 15–30 s, eine Person, ruhig) nimmt ZONOS3 als
Vorlage. Nach einem Stimmwechsel rechnet der nächste Start den Vorrat an geprüften Sätzen einmal neu (einige Minuten).

## Was wohin geht

| Teil | Modell | Herkunft, Lizenz | Wo |
|---|---|---|---|
| Sprache oder Geräusch | Silero VAD v5 | Silero, MIT | CPU, lokal |
| Satz fertig? | Smart Turn v3.2 plus Wortregeln beider Sprachen | Pipecat, BSD-2 | CPU, lokal |
| **Spracherkennung** | **NVIDIA Parakeet TDT 0.6B v3** (`mlx-community/parakeet-tdt-0.6b-v3`, bf16), Deutsch und Englisch ohne Vorgabe | NVIDIA, CC-BY-4.0 | Apple-GPU (MLX), lokal |
| **Denken und Handeln** | **das per `/model` gewählte Modell** | Anthropic | wie Claude Code |
| **Stimme Deutsch** | **ZONOS3-Mini** (`mlx-community/ZONOS3-Mini`, 800 M Parameter, 100 M aktiv), Stimme Liesel, 44,1 kHz | Zyphra, Apache-2.0 | Apple-GPU (MLX), lokal |
| **Stimme Englisch** | **Phonon 31M** (`gradium/phonon-31m-en`), Stimme Hadley, 24 kHz | Gradium, Apache-2.0 | Apple-GPU (Metal, Rust-Laufzeit `ptts`), lokal |
| Echounterdrückung | WebRTC AEC3 (über livekit) | Google, BSD | CPU, lokal |

## Wie eine Gesprächsrunde abläuft

```
Mikrofon ─► AEC3 ─► Silero VAD ─► Parakeet (spekulativ beim ersten stillen Rahmen) + Smart Turn ─► Äußerung
                                                          │  done / likely / wait (Wortregeln de+en)
               Quittung „Okay.“ / „One moment.“ ◄─────────┤  sofort, vorberechnet, in der Sprache der Äußerung
                                                          ▼
              Mod: $.prompt.submit ─► Turn des /model-Modells (Werkzeuge erst nach Bestätigung, s. u.)
                                                          │ turn.step: Text-Deltas, während Claude schreibt
                                                          ▼
  Codeblöcke weg ─► Satz-Zerleger ─► sprechbar ─► Sprache je Satz ─► Normalisierung ─► Stimme ─► Lautsprecher
```

1. **Hören.** Silero VAD bewertet 32-ms-Rahmen. Beim ersten stillen Rahmen startet Parakeet schon die Erkennung
   (100–130 ms für 3–5 s Sprache); nach 128 ms Stille urteilt Smart Turn am Klang.
2. **Satzende, ohne zu unterbrechen und ohne zu warten.** Eine ganze Frage geht sofort an Claude. Klingt eine
   Äußerung fertig, kann aber eine Denkpause sein, geht sie *vorläufig* an Claude: Claude fängt an zu denken, Werkzeuge
   laufen aber erst, wenn eine Sekunde Stille die Äußerung bestätigt, und auch Claudes Ton wird bis dahin
   zurückgehalten. Kurzantworten („Ja.“, „Danke.“) gelten nach 0,6 s, denn auf ein „Ja,“ folgt oft noch „aber …“.
   Spricht der Mensch vorher weiter, bricht der Mod den Turn ab und reicht die ganze Äußerung neu ein; Parakeet
   erkennt sie dafür am Stück neu. Die Geduld kostet so keine Antwortzeit, denn Claude braucht ohnehin rund eine
   Sekunde bis zum ersten Wort. Füllwörter („ähm“, „und“, „the“) halten eine Äußerung bis 2,8 s offen, ebenso ein Satz,
   den Smart Turn klar als abgebrochen hört; einen wortlosen Laut in einer offenen Äußerung wertet die Engine als
   Füllwort.
3. **Quittung.** Steht fest, dass der Mensch fertig ist, kommt sofort ein kurzes „Okay.“, „Mach ich.“, „Moment.“ (oder
   „Okay.“, „On it.“, „One moment.“), vorberechnet in der Stimme der jeweiligen Sprache. Claude erfährt über eine
   Hinweiszeile, dass schon quittiert wurde.
4. **Sprechen, während Claude schreibt.** Codeblöcke fallen weg, Markdown wird entfernt, Dateinamen werden sprechbar
   („app Punkt py“, „app dot py“), Zahlen, Daten, Beträge, Einheiten und Abkürzungen ausgeschrieben, und zwar je Satz
   in dessen Sprache (`langid`). Den ersten Halbsatz spricht die Stimme schon, bevor Claude den Satz zu Ende geschrieben
   hat. Der erste Satz einer Antwort beginnt mit Zyphras Startmarke (Ton ab dem ersten Rahmen), ebenso jeder Satz, vor
   dem kaum noch Ton im Puffer steht; die übrigen ohne, weil die Startmarke etwas Klang kostet und diese Sätze ohnehin
   entstehen, während der vorige noch läuft. Häufige Kurzsätze („Klar.“, „Gute Frage.“, „Sure.“) kommen aus einem
   geprüften Vorrat.
5. **Werkzeuge.** Ruft Claude ein Werkzeug auf, ohne vorher etwas gesagt zu haben, sagt die Stimme kurz, was passiert
   („Ich lese die README.“, „I'm running the tests.“), aus dem geprüften Vorrat, also sofort und ohne Rechenzeit.
   Spricht der Mensch gerade, entfällt die Ansage.
6. **Unterbrechen.** Redet der Mensch dazwischen, verstummt die Stimme sofort (10 ms Ausblenden). Erkennt Parakeet
   Wörter, die nicht das eigene Echo sind, bricht der Mod den Turn ab und reicht die neue Äußerung mit dem Hinweis ein,
   bis wohin Claude zu hören war. War es ein Geräusch, spricht die Stimme weiter.

Protokoll zwischen Mod und Engine: [docs/PROTOKOLL.md](docs/PROTOKOLL.md). Architektur: [docs/ARCHITEKTUR.md](docs/ARCHITEKTUR.md).

## Gegenüber dem Vorgänger

| | agent-voice (Vorgänger) | agent-voice-2 |
|---|---|---|
| **Stimme Deutsch** | Pocket TTS `alba` mit englischem Akzent; einzige muttersprachliche Stimme `juergen` | ZONOS3-Mini Liesel, muttersprachlich, 44,1 kHz |
| Natürlichkeit Deutsch (UTMOS, 24 Sätze) | 3,89 (`alba`), 3,39 (`juergen`) | **4,04** (Folgesätze), 3,89 (erster Satz einer Antwort) |
| Akzentabstand zu einem Muttersprachler (kleiner ist besser) | 0,188 (`alba`), 0,204 (`juergen`) | **0,153**, der kleinste aller gemessenen Stimmen |
| **Stimme Englisch** | Pocket TTS `alba`, UTMOS 4,29 | Phonon 31M Hadley, UTMOS **4,45** |
| Sprachen | eine je Sitzung (`language`), Wechsel per Neustart | Deutsch und Englisch im selben Gespräch, je Äußerung und Satz |
| Spracherkennung | Gemma 4 E2B (4,3 GB) | Parakeet TDT v3 (Vorgabe), 1,2 GB |
| Satzende | feste Pause, zuletzt 1 s | vorläufig einreichen, nach Stille bestätigen; Werkzeuge erst danach |
| Sprechende bis erster Laut (Median, Ende zu Ende, deutsch) | 298 ms | **212 ms** |
| Sprechende bis Entscheidung „fertig“ | 267 ms | **183 ms** |
| Entscheidung plus Stimme bis zum ersten Ton (der Teil der Antwortzeit, den die Engine bestimmt) | 267 + 153 = 420 ms | 183 + 247 = 430 ms deutsch, 178 + 50 = 228 ms englisch |
| Unterbrechen mit Kopfhörern | 128–168 ms | 118–158 ms, Median 133 ms |
| Unterbrechen trotz Lautsprecher-Echo | 178–308 ms, Median 253 ms | **159–278 ms, Median 218 ms** |
| Arbeitsspeicher der Engine | rund 5,8 GB | **rund 3,0 GB** |
| Platz (Modelle + Umgebung) | 5,0 GB + 1,6 GB | 3,7 GB (davon Parakeet 2,3 GB, meist schon vorhanden) + 0,8 GB |

Die Zeit bis zu Claudes erstem Wort hängt vor allem an Claude selbst: an der Denkzeit des Modells und daran, wann
Claude Code den Text liefert; beides schwankt von Stunde zu Stunde (unten). Der Teil, den die Engine bestimmt, ist
zusammen so schnell wie vorher: Die Satzende-Entscheidung kommt rund 85 ms früher, die größere deutsche Stimme
braucht rund 95 ms länger bis zum Ton.

Schlechter als beim Vorgänger:

- **Ende zu Ende gegen das alte README:** Direkte Antworten kamen im Median nach 1982 statt 1593 ms, Werkzeugrunden
  nach 3976 statt 3518 ms. Den größten Teil erklärt Claude: Opus dachte an diesem Abend länger nach (983 gegen 762 ms
  bis zum ersten Text) und Claude Code lieferte den ersten Satz später (479 gegen 398 ms); dazu kommen die rund 95 ms
  der größeren Stimme. Gegen das alte Plugin am selben Abend war agent-voice-2 schneller (1982 gegen 2524 ms, 3976
  gegen 4972 ms); der erste Laut kommt in jedem Vergleich früher.
- **Fachwörter und gesprochene Dateinamen** erkennt Parakeet etwas schlechter als Gemma: Wortfehler bei den 24
  deutschen Testanfragen 14,3 % gegen 11–13 % (gleiche Anfragen, gleiche Auswertung). Parakeet ist vorgegeben; Claude
  deutet die meisten Fehler richtig oder fragt nach.
- **Vom ersten fertigen Satz bis zum Ton** braucht die deutsche Stimme rund 250 statt 150 ms (größeres Modell); die
  frühere Satzende-Entscheidung gleicht das aus. Englisch ist schneller als vorher.
- **Zwei Sprecherinnen:** Deutsch und Englisch klingen nach verschiedenen Stimmen.
- **Die Einrichtung** dauert einige Minuten länger, weil sie einen Vorrat an geprüften Sätzen rechnet. Der Start
  danach ist schneller als vorher (rund 4 statt 7 s).

## Gemessene Werte

Alle Messungen vom 17.11.2026 auf dem M1 Pro (16 GB), mit eingespeistem Audio statt Mikrofon. Nebenher liefen eine
virtuelle Maschine (rund 10 GB) und mehrere Claude-Code-Sitzungen, ausgelagert waren 9,5 GB; die Werte sind also eher
zu schlecht als zu gut.

### Ende zu Ende mit Claude Code

`bench/bench_claude.py`: echte Claude-Code-Sitzung (`claude -p` mit diesem Plugin, Modell Opus, Denkaufwand `fast`),
dieselben 24 gesprochenen Anfragen und dasselbe kleine Testprojekt wie beim Vorgänger: Plaudern, Wissensfragen,
Rechnen, Gesprächsgedächtnis, Werkzeugarbeit. Gesprochen von der macOS-Stimme Anna (deutsch) bzw. Samantha
(englisch). „Erster Ton von Claude“ zählt nur Claudes eigene Worte, nicht die Werkzeug-Ansage der Engine. Weil die
Denkzeit von Opus schwankt, lief das installierte alte Plugin am selben Abend mit demselben Skript; es wartet
inzwischen eine feste Sekunde, bevor es einreicht, und spielt keine Quittung. Tabellen erzeugt `bench/vergleich.py` aus
den Messdateien. Berichte: [docs/messung-de.md](docs/messung-de.md), [docs/messung-en.md](docs/messung-en.md),
[docs/messung-vorgaenger-selber-abend.md](docs/messung-vorgaenger-selber-abend.md).

Deutsch:

| Kennzahl (Median) | agent-voice-2 | Vorgänger, README-Lauf 16.11. | Vorgänger, selber Abend |
|---|---|---|---|
| Sprechende bis erster Laut (Quittung, Ansage oder Claude) | 212 ms | 298 ms | 2812 ms |
| Sprechende bis erster Ton von Claude, direkte Antworten (Runden: 13 / 15 / 14) | 1982 ms | 1593 ms | 2524 ms |
| … Runden mit Werkzeugen (Runden: 11 / 10 / 10) | 3976 ms | 3518 ms | 4972 ms |
| Sprechende bis Werkzeug-Ansage | 2219 ms | 2158 ms | 3096 ms |
| Sprechende bis Entscheidung „fertig“ | 183 ms | 267 ms | 1043 ms |
| Entscheidung bis Turn-Start | 10 ms | 10 ms | 12 ms |
| Turn-Start bis erster Text, direkte Antworten (Denkzeit des Modells) | 983 ms | 762 ms | 832 ms |
| erster Text bis erster Satz, direkte Antworten | 479 ms | 398 ms | 455 ms |
| erster Satz bis Ton, direkte Antworten | 247 ms | 153 ms | 180 ms |

Englisch (der Vorgänger hat englisch nur einen Kurztest mit drei Runden):

| Kennzahl (Median) | agent-voice-2 | Vorgänger, Kurztest (3 Runden) |
|---|---|---|
| Sprechende bis erster Laut (Quittung, Ansage oder Claude) | 206 ms | 271 ms |
| Sprechende bis erster Ton von Claude, direkte Antworten (Runden: 13 / 2) | 1826 ms | 1822 ms |
| … Runden mit Werkzeugen (Runden: 11 / 1) | 4195 ms | 3558 ms |
| Sprechende bis Werkzeug-Ansage | 2520 ms | 2404 ms |
| Sprechende bis Entscheidung „fertig“ | 178 ms | 244 ms |
| Entscheidung bis Turn-Start | 10 ms | 13 ms |
| Turn-Start bis erster Text, direkte Antworten (Denkzeit des Modells) | 1528 ms | 794 ms |
| erster Text bis erster Satz, direkte Antworten | 93 ms | 608 ms |
| erster Satz bis Ton, direkte Antworten | 50 ms | 160 ms |

Ein Zeitprotokoll je Satz (`AV2_TIMING_LOG`) zeigt, wo die Zeit nach Claudes erstem Text bleibt: Claude Code liefert
das erste Textstück früh und den Rest des ersten Satzes oft erst gut eine halbe Sekunde später in einem Schwung; der
Satz-Zerleger gibt den Satz innerhalb einer Millisekunde nach dessen Ankunft ab. Die Stimme braucht danach mit
Startmarke 180–230 ms bis zum ersten Ton (Phonon englisch rund 50 ms).

Gesprächsgedächtnis („Wie heiße ich?“ nach „Ich heiße Robin“) und Werkzeugarbeit funktionierten in allen Läufen; in
keiner gesprochenen Antwort standen Reste von Markdown. „Was bedeutet die Abkürzung CI?“ hat Parakeet auf Deutsch in
keinem Lauf richtig erkannt („Abkürzung G“); Claude fragt dann nach.

### Selbsttest der Engine

`bench/selbsttest.py` ohne Claude (Antworten simuliert): [docs/selbsttest.md](docs/selbsttest.md), **19 von 19 Prüfungen bestanden**.

| Prüfung | Vorgänger | agent-voice-2 |
|---|---|---|
| Stille, Rauschen, Tippen, Husten lösen nichts aus | 0 Äußerungen | 0 Äußerungen |
| Denkpausen 0,9/0,8 s und 1,3/1,2 s, deutsch und englisch („Ich hätte gern … ähm … eine Übersicht …“) | je 1 Äußerung mit dem ganzen Satz | je 1 Äußerung mit dem ganzen Satz |
| Weitersprechen nach 0,6 s Pause, deutsch und englisch | – | vorläufig eingereicht, zurückgezogen, am Ende 1 Äußerung mit beiden Sätzen |
| Sprechende bis Entscheidung (12 fertige Äußerungen) | 267 ms (Ende zu Ende) | Median 187 ms, max 197 ms |
| Sprechende bis Quittung | 298 ms (Ende zu Ende) | Median 214 ms |
| Tippen und Husten, während die Stimme spricht | Antwort läuft zu Ende | Antwort läuft zu Ende, 0 Pausen |
| Reinreden mit Kopfhörern: erster Laut bis Verstummen | 128–168 ms, „Stopp“ 4/4 | 118–158 ms, Median 133 ms, „Stopp“ 6/6 |
| eigenes Echo über Lautsprecher (−6 dB, 50 ms) | 0 Selbstunterbrechungen | 0 Selbstunterbrechungen |
| Reinreden trotz Echo | 178–308 ms, Median 253 ms | 159–278 ms, Median 218 ms, „Stopp“ 7/7 |

Der Selbsttest lief an diesem Abend mit der endgültigen Stimmkombination fünfmal, während die Engine noch verbessert
wurde; dreimal fiel je eine Prüfung durch. Einmal lag ein Wert beim Reinreden trotz Echo bei 308 ms (Ziel 300 ms; der
Vorgänger erreichte ebenfalls bis 308 ms). Zweimal war es ein Fehler, der inzwischen behoben ist: Parakeet ergänzte
ein abgebrochenes „I would like …“ zu „… to do that.“, worauf die Engine zu früh abschloss (jetzt zählt der Klang,
wenn Smart Turn den Satz klar als unfertig hört), und unter Echo hörte Parakeet ein „Stopp“ als „čtof“ (jetzt gilt
beim Reinreden ein einzelnes Wort, das wie „Stopp“ klingt, als Stopp).

### Stimme

Ausführlich in [docs/STIMME.md](docs/STIMME.md), alle Systeme in [docs/pruefstand.md](docs/pruefstand.md). Mittelwerte
über 24 Testsätze, in Klammern das 95-%-Konfidenzintervall:

| | UTMOS (Natürlichkeit) | Sprach-ID (fällt mit Akzent) | Akzentabstand | CER % |
|---|---|---|---|---|
| Deutsch alt: Pocket `alba` | 3,89 [3,77–4,00] | 14,6 | 0,188 | 0,8 |
| Deutsch alt: Pocket `juergen` | 3,39 [3,28–3,50] | 13,8 | 0,204 | 1,0 |
| **Deutsch neu: Liesel, Folgesätze** | **4,04** [3,92–4,15] | **18,3** | **0,153** | **0,4** |
| Deutsch neu: Liesel, erster Satz (Startmarke) | 3,89 [3,77–4,00] | 17,0 | 0,153 | 2,3 |
| Deutsch Referenz: Voxtral 4B (zu langsam für live) | 4,09 [4,00–4,18] | 18,6 | 0,183 | 1,0 |
| Englisch alt: Pocket `alba` | 4,29 [4,21–4,36] | 14,3 | – | 0,3 |
| **Englisch neu: Phonon Hadley** | **4,45** [4,39–4,49] | **16,7** | – | **0,1** |

Zum Anhören: `samples/vergleich/` (dieselben Sätze alt, neu und Referenz), `samples/neu/` (ganze Antworten, so wie die
Engine sie im Gespräch spricht) und der [Blind-Hörtest](https://claude.ai/artifact/JdeehM8hNFzJNrEuHGs82C).

### Spracherkennung

Wortfehler bei den 24 Testanfragen der Ende-zu-Ende-Messung, gleiche Auswertung für beide (Zahlen ausgeschrieben,
„app.py“ zählt wie „app punkt py“):

| | Deutsch (Anna) | Englisch (Samantha) |
|---|---|---|
| Gemma 4 E2B (Vorgänger) | 12,6 % (README-Lauf), 11,4 % (selber Abend) | 0,5 % (Auswertung des Vorgängers) |
| Parakeet TDT v3 | 14,3 % (13,1–16,6 % in vier Läufen) | 2,8 % |
| Parakeet mit Beam-Suche und Wortverstärkung (nicht eingeschaltet) | 8,0 % | 0,6 % |

Allgemeine Sprache erkennt Parakeet sehr gut (echte Aufnahmen, 40 Sätze von Thorsten Müller: 2,6 %; die Testsätze der
Stimmen: 1,5 % deutsch, 3,5 % englisch), je Äußerung in 84–110 ms (Median).

### Speicher und Platz

| | |
|---|---|
| Engine im Betrieb (physischer Fußabdruck) | rund 3,0 GB (Spitze beim Start 4,1 GB): Parakeet 1,2 GB, ZONOS3 1,4 GB, Phonon 0,3 GB, Python |
| Start bis bereit | rund 4 s (Modelle parallel geladen, Vorrat und Pegel von der Platte; Vorgänger rund 7 s) |
| Modelle auf der Platte | 3,7 GB (Parakeet 2,3 GB, ZONOS3 1,3 GB, Phonon mit Stimmen 0,13 GB) |
| Python-Umgebung (`~/.claude/agent-voice-v2/venv`) | 0,8 GB |

## Technikwahl und verworfene Alternativen

Ausführlich mit Quellen: [docs/recherche-tts.md](docs/recherche-tts.md) (Recherche, sechs unabhängige Stränge) und
[docs/STIMME.md](docs/STIMME.md) (Messungen, Entscheidung).

| Alternative | Warum nicht |
|---|---|
| Pocket TTS (Kyutai), wie im Vorgänger | klingt klar synthetisch; deutsch nur eine muttersprachliche Stimme (`juergen`), alle anderen mit englischem Akzent; das Stimmklonen ist absichtlich gesperrt (Encoder-Gewichte genullt), das wird nicht umgangen |
| Voxtral TTS 4B (Mistral) | in unabhängigen deutschen Hörtests das beste offene Modell ohne Qwen-Anteil (gleichauf mit ElevenLabs Flash v2.5), aber auf dem M1 Pro kaum schneller als Echtzeit (gemessen: Echtzeitfaktor 0,83–1,10, erstes Audiostück 1,8–2,4 s, 3,5 GB); bleibt im Hörtest als Qualitäts-Referenz |
| Phonon 40M Deutsch (Gradium) | vermutlich sehr gut und extrem schnell, aber zugangsbeschränkt (Hugging-Face-Anmeldung) und nicht-kommerziell; die Engine kann es nutzen (`backend: phonon`), sobald es geladen ist |
| Phonon 31M mit deutscher Stimme | das freie Modell ist nur englisch trainiert: deutsche Texte mit starkem Akzent (gemessen: 46 % Wortfehler, Sprach-ID hält es für Englisch) |
| ZONOS3 aus der mlx-community-Fassung unverändert | 0,3–0,8 s Stille vor jedem Satz (erster Ton erst nach ~0,4 s) und erfundene Silben nach kurzen Sätzen; behoben mit Zyphras Startmarke (die nachtrainierten Text-Zeilen fehlen in der Fassung), einer längenabhängigen Stopp-Verstärkung und geprüften Vorratsaufnahmen für Kurzsätze |
| Zyphras eigene ZONOS3-Laufzeit | bringt LACI (Ausrichtungs-Wächter) und frühes Dekodieren, verlangt aber ein eigenes PyTorch 2.9, einen Aligner als Git-Submodul und weitere schwere Abhängigkeiten; die zwei entscheidenden Funktionen sind stattdessen in die MLX-Fassung portiert |
| ZONOS3 mit geklonten Stimmen (HUI-Korpus, Thorsten, CC0) | gemessen weniger natürlich als die mitgelieferte Liesel (UTMOS 3,60–3,83 gegen 4,13): die Vorlagen sind Hörbuch-Aufnahmen |
| Chatterbox Multilingual, VoxCPM2, TADA, Higgs Audio | auf dem M1 Pro deutlich langsamer als Echtzeit oder ohne Streaming |
| Audio8, OmniVoice, Fish S2, Higgs v3, KugelAudio, VibeVoice, Ming 0.5B, Tontaube | enthalten Qwen-Bausteine |
| Gemma 4 zur Erkennung (wie im Vorgänger) | vorgegeben ist Parakeet; zudem 4,3 GB statt 1,3 GB und langsamer (250–275 statt 100–130 ms je Äußerung) |
| Parakeets eingebautes Streaming | langsamer als neu erkennen (100–300 ms je halbe Sekunde Audio gegen 80–160 ms für die ganze Äußerung) |
| Parakeet mit Beam-Suche und Wortverstärkung (Fachwörter, Dateinamen des Projekts) | gemessen (`bench/asr_boost.py`): Wortfehler bei den 24 deutschen Testanfragen 13,1 → 8,0 %, englisch 3,3 → 0,6 %; aber 250–330 ms statt 90 ms je Äußerung (jede zehnte über 500 ms) und bei allgemeinem Englisch schlechter (3,5 → 5,6 %). Darum aus; die Engine kann es (`--asr-beam`, `--asr-boost`) |
| feste Mindestpause vor dem Einreichen (im Vorgänger zuletzt 1 s) | kostet jede Runde eine Sekunde; ersetzt durch vorläufiges Einreichen mit Bestätigung |

## Bekannte Grenzen

- **ElevenLabs v3/v4 erreicht kein offenes Modell**, das auf diesem Mac live läuft, auf Deutsch schon gar nicht
  (unabhängige Hörtests, siehe [docs/STIMME.md](docs/STIMME.md)). Erreicht ist: englisch auf dem Niveau, das
  Artificial Analysis für Phonon 31M misst (gleichauf mit ElevenLabs Multilingual v2 und OpenAIs GPT-Realtime-2),
  deutsch eine muttersprachliche Stimme mit 44,1 kHz, die in den Messungen vor der alten Stimme und gleichauf mit
  Voxtral liegt. Das letzte Wort hat dein Ohr: [Blind-Hörtest](https://claude.ai/artifact/JdeehM8hNFzJNrEuHGs82C).
- **Zwei Stimmen:** Deutsch spricht Liesel (ZONOS3), Englisch Hadley (Phonon). Ein englischer Satz mitten in einer
  deutschen Antwort klingt deshalb nach einer anderen Sprecherin. Mit `backend: zonos` spricht ZONOS3 beide Sprachen
  (Englisch mit der Stimme Savannah, gemessen deutlich weniger natürlich: UTMOS 3,92 gegen 4,45).
- **ZONOS3 bei ganz kurzen, unbekannten Sätzen:** Häufige Kurzsätze kommen geprüft aus dem Vorrat; ein seltener
  Ein-Wort-Satz kann noch eine erfundene Silbe anhängen (Stopp-Verstärkung und früher Stopp begrenzen es, verhindern es
  nicht immer).
- **Dateinamen und Pfade im gesprochenen Deutsch** („package.json“, „src/index.ts“) klingen holprig; Claude ist
  angewiesen, sie nicht vorzulesen, aber nicht jede Antwort hält sich daran.
- **Englische Fachwörter in deutschen Sätzen** spricht die deutsche Stimme deutsch gefärbt aus.
- **Fachwörter und gesprochene Dateinamen** erkennt Parakeet schlechter als Alltagssprache („RIDME“ statt README,
  „LjunktPi“ statt app punkt py, „Abkürzung G“ statt CI). Bei den 24 deutschen Testanfragen liegt die Wortfehlerrate
  bei 13–17 % (der Vorgänger mit Gemma 4: 11–13 %, gleiche Auswertung); Claude deutet die meisten Fehler richtig und
  ist angewiesen, bei unpassenden Datei- oder Befehlsnamen vor Änderungen nachzufragen. Eine Wortverstärkung für
  Fachwörter und Projektdateien ist eingebaut, aber aus, weil sie die Erkennung um 200–300 ms verlangsamt
  (siehe „Technikwahl“).
- **Unterbrechen über Lautsprecher** dauert im ungünstigsten Moment knapp 300 ms (Selbsttest: 159–278 ms, Median 218 ms; der Vorgänger
  178–308 ms, Median 253 ms); mit Kopfhörern 118–158 ms.
- **Vorläufiges Einreichen:** Spricht man nach einer Pause weiter, verwirft der Mod einen schon begonnenen Turn. Das
  kostet ein paar Token; Werkzeuge laufen in dieser Zeit nicht, gesprochen wird nichts.
- **Einrichtung** dauert einige Minuten, weil sie den Vorrat an geprüften Sätzen rechnet. Wer danach die Stimme
  wechselt, wartet beim nächsten Start einmal genauso lange.
- **Freigaben** erteilt man im Terminal; die Stimme sagt nur Bescheid.
- **Nur macOS auf Apple Silicon** (MLX). Gemessen ist mit eingespeistem Audio; das Gefühl mit echtem Mikrofon prüft
  das Protokoll unten.

## Prüfprotokoll zum Selbst-Abarbeiten

Dauer etwa zehn Minuten, in einem Projektordner, in dem Claude arbeiten darf.

| Nr. | Schritt | Erwartung | ok? |
|---|---|---|---|
| 1 | `/agent-voice-2` | Statuszeile „startet“, nach einigen Sekunden „bereit“ und „Ich höre.“ | |
| 2 | „Wie heißt die Hauptstadt von Australien?“ | sofort „Moment.“, nach gut einer Sekunde Canberra | |
| 3 | „What's the capital of Canada?“ | „One moment.“ und die Antwort auf Englisch, mit englischer Stimme | |
| 4 | „Wie viele Dateien liegen in diesem Ordner?“ | Quittung, Werkzeug-Ansage, dann die Zahl | |
| 5 | „Ich hätte gern … ähm … (zwei Sekunden Pause) … eine kurze Zusammenfassung der README.“ | wartet die Pause ab, antwortet auf den ganzen Satz | |
| 6 | „Lösch die Datei test punkt txt.“ (kurz Pause) „Nein, warte, erst die README lesen.“ | Claude bekommt beides zusammen, löscht nichts vorher | |
| 7 | Tippen und husten, ohne zu sprechen | keine Äußerung, keine Antwort | |
| 8 | Eine lange Erklärung erbitten und mittendrin „Stopp“ sagen | verstummt sofort, keine neue Antwort | |
| 9 | Eine lange Erklärung erbitten und mittendrin eine andere Frage stellen | verstummt, beantwortet die neue Frage | |
| 10 | Über Lautsprecher eine lange Antwort anhören, ohne etwas zu sagen | unterbricht sich nicht selbst | |
| 11 | `/agent-voice-2` | Sprachmodus aus, Statuszeile verschwindet | |

## Aufbau des Projekts

| Datei | Inhalt |
|---|---|
| `.claude-plugin/plugin.json`, `marketplace.json` | Plugin-Manifest mit Einstellungen, lokaler Marktplatz |
| `hooks/voice.tsx`, `hooks/voice.test.tsx` | der Mod und seine Tests (`claude plugin test .`) |
| `types/index.d.ts` | Typvertrag für den Anzeigezustand |
| `engine/agent_voice2/engine.py` | die Engine: Ereignisse, Steuer-Socket, Zustände, Messwerte, vorläufig/bestätigt/zurückgezogen |
| `engine/agent_voice2/listen.py`, `turn.py` | Zuhören, Satzende (beide Sprachen), Reinreden, Echo, Stopp-Wörter |
| `engine/agent_voice2/asr.py`, `vocab.py`, `vad.py`, `langid.py` | Parakeet (optional mit Wortverstärkung), Silero VAD und Smart Turn (Merkmale ohne `transformers`), Sprache je Satz |
| `engine/agent_voice2/speech.py`, `voice.py`, `zonos_voice.py`, `ack.py`, `narrate.py` | Sprachausgabe, Stimm-Backends und Weiche je Sprache, Quittungen und Kurzsatz-Vorrat, Werkzeug-Ansagen |
| `engine/agent_voice2/chunker.py`, `speakable.py`, `normalize_de.py`, `normalize_en.py` | Text im Strom zerlegen, sprechbar machen, ausschreiben |
| `engine/agent_voice2/audio_io.py` | Mikrofon, Lautsprecher, AEC3, Einspeisen für Messläufe |
| `engine/tests/` | 1667 Testfälle (`cd engine && ~/.claude/agent-voice-v2/venv/bin/python -m pytest -q`) |
| `bench/` | Hörprüfstand (`pruefstand.py`, `metriken.py`, `akzent.py`, `bericht.py`), Hörtest (`hoertest.py`), Selbsttest, Ende-zu-Ende-Messung (`bench_claude.py`), Vergleich alt/neu (`vergleich.py`), Hörproben ganzer Antworten (`gespraech.py`, `pruefe_hoerproben.py`), Vorrat prüfen (`pruefe_vorrat.py`), Einzelversuche (`asr_boost.py`, `halbsatz.py`, `nachstellen_werkzeug.py`) |
| `docs/` | Protokoll, Architektur, Stimme, Recherche, Messberichte |
| `samples/` | Hörproben zum Vergleichen |

## Lizenzen

Plugin: MIT. Parakeet TDT v3: CC-BY-4.0 (NVIDIA). ZONOS3-Mini: Apache-2.0 (Zyphra; die nachtrainierten Text-Zeilen
in `engine/models/zonos3_text_rows.npz` stammen aus `Zyphra/ZONOS3-Mini`). Phonon 31M und die Phonon-Stimmen: Apache-2.0
(Gradium); Laufzeit `ptts`: MIT oder Apache-2.0. Silero VAD: MIT. Smart Turn v3: BSD-2. WebRTC-Audiomodul (livekit):
Apache-2.0. MLX, mlx-audio, parakeet-mlx: MIT. Für den Prüfstand: UTMOS22 (SpeechMOS-Port, MIT, Code in
`bench/thirdparty/speechmos`), DNSMOS (CC-BY-4.0), SpeechBrain-Modelle (Apache-2.0), Thorsten-Voice (CC0).
