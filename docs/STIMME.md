# Stimme: Auswahl, Messungen, Entscheidung

Rohdaten (lokal, nicht im Repository, weil Claude Code ein installiertes Plugin vollständig kopiert):
`~/.claude/argus-voice/kandidaten*/*/messung.json`, `akzent.json`, `zeiten.json`. Gesamtübersicht aller gemessenen Systeme:
[pruefstand.md](pruefstand.md) (erzeugt von `bench/bericht.py`). Recherche mit Quellen: [recherche-tts.md](recherche-tts.md).
Hörproben: `samples/vergleich/` (gleiche Sätze, alt gegen neu), `samples/neu/` (ganze Antworten durch die Engine) und
der [Blind-Hörtest](https://claude.ai/artifact/JdeehM8hNFzJNrEuHGs82C).

## Ergebnis

| Sprache | Stimme | Modell | warum |
|---|---|---|---|
| Deutsch | Liesel | ZONOS3-Mini (Zyphra, Apache-2.0), mit eigenen Änderungen (unten) | muttersprachlich, kleinster Akzentabstand aller Kandidaten, natürlicher als die alte Stimme, live schnell genug |
| Englisch | Hadley | Phonon 31M (Gradium, Apache-2.0) über die Rust-Laufzeit `ptts` | natürlichste der 37 mitgelieferten englischen Stimmen (UTMOS 4,49, [phonon-stimmen-en.json](phonon-stimmen-en.json)), erstes Audiostück unter 40 ms |

Zwei Modelle statt eines zweisprachigen: Für Englisch ist Phonon klar besser als ZONOS3 (UTMOS 4,45 gegen 3,92) und
viel schneller; für Deutsch hat Phonon frei verfügbar nur ein englisches Modell (deutscher Text damit: 50 %
Wortfehler, Sprach-ID hält es für Englisch). Die Engine wählt die Stimme je Satz nach dessen Sprache.

## Ziel und Messlatte

Klang auf dem Niveau von ElevenLabs oder dem Sprachmodus von ChatGPT, auf Deutsch und Englisch, muttersprachlich,
lokal auf dem M1 Pro, und dabei so schnell wie die alte Stimme (Pocket TTS: erster Satz bis hörbarer Ton 165 ms Median
im Ende-zu-Ende-Lauf, erstes Audiostück ~57 ms).

Unabhängige Hörtests (Artificial Analysis, Stand November 2026) setzen den realistischen Rahmen für offene Modelle:
Auf Englisch liegt Phonon 31M (1109) gleichauf mit ElevenLabs Multilingual v2 (1093) und GPT-Realtime-2 (1072, der
nächste Stellvertreter für den ChatGPT-Sprachmodus), aber unter ElevenLabs v3/v4. Auf Deutsch ist das beste Modell
ohne Qwen-Anteil Voxtral (1046, gleichauf mit ElevenLabs Flash v2.5); kein offenes Modell erreicht ElevenLabs v3/v4.
ZONOS3-Mini ist dort nicht gelistet; in meinen Messungen liegt Liesel bei UTMOS gleichauf mit Voxtral und beim
Akzentabstand davor.

## Werkzeuge

| Werkzeug | misst |
|---|---|
| `bench/pruefstand.py` | je Satz: Verständlichkeit (Parakeet erkennt die Aufnahme wieder, WER/CER mit Zahlen-Abgleich), UTMOS22 (geschätzte Natürlichkeit), DNSMOS P.835 (Artefakte), Sprach-ID VoxLingua107 (grober Akzent), Sprecherkonstanz (ECAPA), Tonumfang, Tempo, Bandbreite |
| `bench/akzent.py` | Aussprache-Abstand zu einem Muttersprachler, der denselben Satz spricht (40 Sätze von Thorsten Müller, CC0): DTW über die Schichten 8, 12 und 16 von Parakeets Encoder, nach Bartelds et al. 2022 |
| `bench/bericht.py` | Übersicht mit 95-%-Bootstrap-Konfidenzintervallen |
| `bench/hoertest.py` + Artefakt | Blind-Hörtest: je Satz alle Fassungen gemischt, Bewertung 1–5 und „Akzent hörbar?“, gespeichert und erst beim Auflösen zugeordnet |
| `bench/gespraech.py` | ganze Antworten durch die echte Sprachausgabe der Engine (Satz-Zerleger, Normalisierung, Startmarke, Kurzsatz-Vorrat, Pausen), als Datei statt über den Lautsprecher |
| `bench/gen_*.py`, `bench/zonos_sweep.py` | Testsätze je Kandidat und Einstellung, mit erstem Audiostück, Echtzeitfaktor, Speicher |

Geeicht an Ankern: muttersprachlich (echte Aufnahmen von Thorsten, Pocket `juergen`), grob englisch gefärbt (englisches
Phonon-Modell mit deutschem Text: Sprach-ID −3,8, Akzentabstand 0,39 gegen 0,15–0,21), alte Technik (macOS Anna,
Samantha). Den feinen Akzent der Pocket-Stimme `alba` trennen die Maße nicht sicher von Muttersprachlern (Akzentabstand
0,188 gegen macOS Anna 0,187); dafür ist der Blind-Hörtest da.

## Messwerte

Mittelwert über 24 Testsätze je Sprache (Fragen, Zahlen, Daten, Fachwörter, lange Sätze, Kurzsätze), in eckigen
Klammern das 95-%-Konfidenzintervall. Akzentabstand: 40 andere Sätze, kleiner ist muttersprachlicher. 1. Stück: erstes
hörbares Audiostück nach Aufruf (Median). RTF: Rechenzeit je Sekunde Ton.

### Deutsch

| System | UTMOS ↑ | DNSMOS ↑ | Sprach-ID ↑ | CER % ↓ | WER % ↓ | Akzentabstand ↓ | 1. Stück ms | RTF |
|---|---|---|---|---|---|---|---|---|
| alt: Pocket TTS `alba` (Standard) | 3.89 [3.77–4.00] | 3.26 [3.21–3.31] | 14.6 [12.6–16.6] | 0.8 [0.1–1.8] | 2.4 [0.5–5.2] | 0.188 | 57 | 0.24 |
| alt: Pocket TTS `juergen` (einzige muttersprachliche) | 3.39 [3.28–3.50] | 3.24 [3.18–3.29] | 13.8 [11.8–15.9] | 1.0 [0.3–1.8] | 5.3 [1.1–10.9] | 0.204 | 58 | 0.25 |
| **neu: ZONOS3-Mini Liesel, Folgesätze** | **4.04** [3.92–4.15] | **3.38** [3.32–3.42] | **18.3** [16.0–20.5] | **0.4** [0.0–1.2] | **1.3** [0.0–3.2] | **0.153** | 441 | 0.77 |
| **neu: ZONOS3-Mini Liesel, erster Satz (Startmarke)** | 3.89 [3.77–4.00] | 3.33 [3.24–3.40] | 17.0 [14.4–19.7] | 2.3 [0.5–4.9] | 4.8 [1.4–9.1] | 0.153 | 166 | 0.65 |
| ZONOS3-Mini Liesel, unverändert (mlx-community) | 4.11 [4.01–4.22] | 3.40 [3.36–3.44] | 17.3 [14.7–19.9] | 20.5 [0.3–50.5] | 19.9 [0.8–47.6] | 0.153 | 114* | 0.61 |
| Versuch: geklonte Stimme (HUI-Korpus, Eva K, CC0) | 3.83 [3.71–3.93] | 3.32 [3.25–3.38] | 16.8 [14.6–19.0] | 1.3 [0.0–3.7] | 3.4 [0.0–8.4] | – | 495 | 0.77 |
| Versuch: geklonte Stimme (Thorsten, CC0) | 3.75 [3.64–3.85] | 3.37 [3.32–3.41] | 18.8 [16.5–21.2] | 0.3 [0.0–0.6] | 1.1 [0.0–2.3] | – | 521 | 0.79 |
| Referenz: Voxtral 4B `de_female` | 4.09 [4.00–4.18] | 3.20 [3.09–3.29] | 18.6 [16.2–20.8] | 1.0 [0.1–2.5] | 2.1 [0.3–4.7] | 0.183 | 1836 | 0.83 |
| Anker: macOS Anna | 2.87 [2.74–2.99] | 2.97 [2.87–3.06] | 18.9 [16.7–20.9] | 1.2 [0.1–3.4] | 2.3 [0.3–5.6] | 0.187 | – | – |
| Anker: Phonon 31M (englisch) mit deutschem Text | – | – | −3.8 [−6.0–−1.2] | 22.2 [14.3–32.0] | 49.8 [35.7–65.6] | 0.392 | 21 | 0.11 |

\* erstes Audiostück, aber darin 0,3–0,8 s erzeugte Stille: hörbar wird es erst nach ~0,4–0,5 s.

### Englisch

| System | UTMOS ↑ | DNSMOS ↑ | Sprach-ID ↑ | CER % ↓ | WER % ↓ | 1. Stück ms | RTF |
|---|---|---|---|---|---|---|---|
| alt: Pocket TTS `alba` (Standard) | 4.29 [4.21–4.36] | 3.25 [3.19–3.30] | 14.3 [12.4–16.0] | 0.3 [0.0–0.9] | 1.1 [0.0–3.1] | 58 | 0.25 |
| **neu: Phonon 31M Hadley** | **4.45** [4.39–4.49] | **3.31** [3.24–3.38] | **16.7** [15.0–18.0] | **0.1** [0.0–0.4] | **0.3** [0.0–0.9] | 31 | 0.10 |
| Phonon 31M Zoey | 4.44 [4.40–4.47] | 3.34 [3.28–3.40] | 16.6 [15.1–17.9] | 0.1 [0.0–0.4] | 0.3 [0.0–0.9] | 19 | 0.11 |
| ZONOS3-Mini Savannah (Startmarke) | 3.92 [3.75–4.07] | 3.26 [3.18–3.34] | 14.6 [13.3–15.8] | 2.7 [0.6–5.3] | 3.7 [1.0–7.5] | 165 | 0.57 |
| Referenz: Voxtral 4B `casual_female` | 4.22 [4.13–4.30] | 3.13 [3.03–3.22] | 13.7 [12.0–15.3] | 1.7 [0.5–3.3] | 3.8 [1.3–6.7] | 2299 | 0.99 |
| Referenz: Voxtral 4B `neutral_male` | 4.23 [4.08–4.33] | 3.21 [3.11–3.29] | 15.8 [14.0–17.2] | 0.0 [0.0–0.0] | 0.0 [0.0–0.0] | 1842 | 0.85 |
| Anker: macOS Samantha | 4.02 [3.95–4.08] | 3.18 [3.10–3.24] | 15.1 [13.3–16.6] | 1.1 [0.0–3.2] | 1.7 [0.0–4.8] | – | – |

Phonon-Zeiten auf der CPU gemessen; in der Engine läuft Phonon auf der GPU (Metal).

### Was die Zahlen sagen

- **Deutsch, Akzent:** Liesel hat den kleinsten Abstand zur muttersprachlichen Referenz (0,153; alte Stimmen
  0,188 und 0,204) und die höchste Sprach-ID unter den lebensnahen Stimmen. Der englische Akzent der alten deutschen
  Stimmen ist damit weg; ob man ihn bei `alba` hört, entscheidet das Ohr im Hörtest, die Maße sind da zu grob.
- **Deutsch, Natürlichkeit:** Folgesätze UTMOS 4,04 gegen 3,89 (`alba`) und 3,39 (`juergen`, die bisher einzige
  muttersprachliche Stimme). Gleichauf mit Voxtral 4B (4,09), das hier zu langsam für live ist. Der erste Satz einer
  Antwort (mit Startmarke) liegt bei 3,89: der Preis für Ton ab dem ersten Rahmen (siehe unten).
- **Deutsch, Verständlichkeit:** CER 0,4 % (Folgesätze) und 2,3 % (erster Satz) statt 20,5 % in der unveränderten
  Fassung; das ist die Wirkung der Stopp-Verstärkung.
- **Englisch:** Hadley UTMOS 4,45 gegen 4,29 (`alba`), Fehlerquote nahe null, erstes Audiostück schneller als
  die alte Stimme.

## Was ich an ZONOS3 geändert habe

Die mlx-community-Fassung von ZONOS3-Mini klang schon gut, war aber so nicht brauchbar: vor jedem Satz 0,3–0,8 s
Stille und nach kurzen Sätzen oft erfundene Silben (CER 20,5 %). Geändert (alles in `engine/argus_voice/zonos_voice.py`,
ohne die Bibliothek anzufassen):

1. **Startmarke nachgerüstet.** Zyphra hat 143 zusätzliche Text-Zeilen nachtrainiert (Startmarke U+E002, Pausen-
   marken), die in der MLX-Fassung fehlen. Ich habe sie aus `Zyphra/ZONOS3-Mini` herausgelöst
   (`engine/models/zonos3_text_rows.npz`) und hänge sie beim Laden an die Einbettungstabelle; der Tokenizer setzt die
   Marke hinter den Satzanfang. Ergebnis: Ton ab dem ersten Rahmen, erstes hörbares Stück nach 166 ms statt ~450 ms.
2. **Längenabhängige Stopp-Verstärkung.** Aus der Textlänge schätzt die Engine die erwartete Zahl der Rahmen
   (1,1 je UTF-8-Byte plus 4). Ist sie überschritten, bekommt das Ende-Token beim Ziehen einen wachsenden Bonus (4,0 plus
   0,6 je Rahmen darüber). Erfundene Silben nach kurzen Sätzen werden so selten (CER 20,5 % → 0,4 %).
3. **Startmarke nur für den ersten Satz.** Die Marke kostet etwas Natürlichkeit (UTMOS 3,89 statt 4,04). Spätere
   Sätze entstehen, während der vorige noch läuft; ihre Startzeit hört man nicht. Darum spricht nur der erste Satz einer
   Antwort mit Marke, alle weiteren ohne (mit drei Rahmen Vorlauf, wie trainiert).
4. **Temperatur 0,75** (gemessen gegen 0,6: UTMOS 4,04 gegen 3,97, CER 0,4 % gegen 4,1 %).
5. **Stille vorn und hinten.** Was vor dem ersten Laut an Stille entsteht, fällt weg; die Stille nach dem letzten Wort
   auch (bei Phonon rund 0,64 s je Satz). Die Pausen zwischen Sätzen (0,22 s) und Halbsätzen (0,08 s) setzt die
   Engine selbst; Pausen innerhalb eines Satzes bleiben.
6. **Gleicher Pegel.** Beide Stimmen werden beim Start auf denselben Sprachpegel eingemessen (−21 dBFS über die
   gesprochenen Abschnitte), damit Deutsch und Englisch gleich laut sind.
7. **Geprüfter Vorrat.** Quittungen, häufige Kurzsätze („Klar.“, „Gute Frage.“, „Sure.“) und die festen
   Werkzeug-Ansagen („Ich schaue in den Ordner.“, „I'm running the tests.“), zusammen 120 Sätze, rechnet die Einrichtung
   je dreimal (bei Bedarf bis sechsmal), lässt Parakeet prüfen, ob das Gesagte herauskommt (bekannte Verwechsler
   einzelner Wörter ohne Zusammenhang wie „Ja“ → „Yeah“ zählen nicht als Fehler, angehängte Wörter immer), verwirft
   Takes, in denen nach einer Pause von mehr als 0,3 s noch ein Laut folgt, und nimmt unter den einwandfreien den Take
   mit der typischsten Länge. Gibt es keinen einwandfreien, bleibt der Satz aus dem Vorrat und wird live gesprochen. Kurze Sätze
   sind die Schwachstelle autoregressiver Stimmen; aus dem Vorrat kommen sie sofort und sicher. Die Pausenprüfung kam
   spät dazu: Die Hörproben ganzer Antworten (`bench/pruefe_hoerproben.py`) zeigten vor „Was kann ich für dich tun?“
   einen Fantasielaut, den die Wortprüfung durchgelassen hatte. Er steckte im gespeicherten „Ich höre.“ (nach einer
   halben Sekunde Stille ein „espier“), nicht in der Stimme selbst: allein gerechnet 0 von 40 Takes mit solchen Lauten.
8. **Früher Stopp.** ZONOS3 rechnet nach dem letzten Wort oft noch ein bis zwei Sekunden Stille, bevor es selbst
   aufhört. Die Stille fiel beim Abspielen zwar weg, die Rechenzeit aber nicht: In einer Werkzeugrunde wartete Claudes
   erster Satz deshalb 0,6–1,7 s in der Warteschlange (Zeitprotokoll je Satz, `ARGUS_VOICE_TIMING_LOG`). Jetzt endet die
   Erzeugung, sobald der Satz im Wesentlichen gesprochen ist und 0,45 s Stille folgen, bei kurzen Sätzen (unter
   1,5 s erwartet) schon nach 0,22 s, denn dort kommt das Angehängte oft nach 0,25–0,4 s Pause („Ich höre. … alle“,
   „Gern. … as“). Im Vergleich über 28 Sätze (Startmarke): Rechenzeit −7 %, Wortfehler 6,5 % → 2,4 %. Bei
   Kurzsätzen hilft die kürzere Schwelle deutlich: „Ich höre.“ vorher in 5 von 5 Takes mit Anhängsel, danach in 0 von 8.
9. **Startmarke, wenn der Puffer leer läuft.** Nach einer Werkzeugpause hört man die Startzeit des nächsten Satzes
   wieder; steht weniger als 0,7 s Ton im Puffer, spricht auch ein späterer Satz mit Marke.
10. **Erster Halbsatz ohne Komma.** Der Satz-Zerleger gibt bei Claudes Antworten den ersten Halbsatz schon am Komma ab
    (mindestens vier Wörter), damit der erste Ton früher kommt. Mit Komma am Ende hängt ZONOS3 öfter etwas an (2 von 16
    Halbsätzen: „Wenn du Git meinst in“, ein Satz doppelt), ohne Komma nie; die Melodie am Ende ändert sich kaum
    (Median −0,8 gegen −0,3 Halbtöne, `bench/halbsatz.py`). Darum ohne Komma, aber mit kurzer Atempause (0,08 s statt
    0,22 s) zum Rest des Satzes.

Eine Falle außerhalb der Stimme: Der Puffer-Cache von MLX gilt für den ganzen Prozess. Parakeet setzte ihn auf 256 MB,
und damit rechnete ZONOS3 mit Echtzeitfaktor 0,87 statt 0,61 (gemessen: 256 MB 0,87; 512 MB 0,61; 1 GB 0,60). Bei
0,87 läuft der Puffer zwischen langen Sätzen fast leer. Jetzt 512 MB.

Zyphras eigene Laufzeit hätte zusätzlich einen Ausrichtungs-Wächter (LACI), verlangt aber ein eigenes PyTorch und
weitere schwere Abhängigkeiten; auf dieser Platte und neben der VM nicht vertretbar.

## Eigene Stimmen

Versucht: ZONOS3 mit Stimmen aus freien deutschen Aufnahmen (HUI-Korpus: Eva K, Hokuspokus, Julia, Ramona; Thorsten
Müller; alle CC0), jeweils aus 15–27 s sauber geschnittener, auf gleichen Pegel gebrachter Sprache als
Sprecher-Einbettung. Alle sind verständlich und klar deutsch (CER 0,3–1,9 %), klingen aber weniger natürlich als die
mitgelieferte Liesel (UTMOS 3,61–3,83 gegen 4,04): Die Vorlagen sind Hörbuch-Lesungen, und ZONOS3 übernimmt deren
Vorlese-Tonfall. Ein Nachtraining (Feinabstimmung auf einen Sprecher) habe ich nicht gemacht: Auf einem M1 Pro mit
16 GB, den sich die Engine mit einer VM teilt, und mit wenigen GB freier Platte ist das nicht machbar, und das Ziel
(muttersprachlich, natürlich) erreicht die mitgelieferte Stimme schon.

## Was nicht erreicht ist

- **ElevenLabs v3/v4** erreicht kein offenes Modell, das auf diesem Mac live läuft. Erreicht ist: Englisch auf dem
  Niveau, das unabhängige Hörtests für Phonon 31M messen (gleichauf mit ElevenLabs Multilingual v2 und GPT-Realtime-2),
  Deutsch muttersprachlich und in den Messungen gleichauf mit Voxtral (unabhängig gleichauf mit ElevenLabs Flash v2.5).
- **Der erste Satz** einer deutschen Antwort klingt mit Startmarke etwas weniger natürlich als die folgenden.
- **Phonon 40M Deutsch** (Gradium) ist zugangsbeschränkt (Hugging-Face-Anmeldung, nicht-kommerzielle Lizenz) und
  deshalb nicht gemessen. Die Engine kann es nutzen (`backend: phonon`), sobald es geladen ist.
- **Ein seltener Ein-Wort-Satz** außerhalb des Vorrats kann bei ZONOS3 noch eine Silbe nachziehen.
