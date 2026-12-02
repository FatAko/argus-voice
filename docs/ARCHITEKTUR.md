# Architektur

Sprachmodus für Claude Code, Nachfolger von `agent-voice`. Hören und Sprechen lokal auf dem M1 Pro, gedacht und
gehandelt wird vom per `/model` gewählten Modell in der laufenden Sitzung. Messwerte: README, „Gemessene Werte“.

## Bausteine

```
Mikrofon ─► AEC3 (livekit) ─► Silero VAD ─► Parakeet TDT v3 (spekulativ ab dem ersten stillen Rahmen) + Smart Turn v3.2
                                                                                        │ done / likely / wait
                          Quittung (geprüfter Vorrat, Stimme der Sprache) ◄─────────────┤
                                                                                        ▼
                       Mod: $.prompt.submit ─► Turn des /model-Modells (Werkzeuge erst nach Bestätigung)
                                                                                        │ turn.step-Deltas, Werkzeugaufrufe
                                                                                        ▼
   Codeblöcke weg ─► Satz-Zerleger ─► sprechbar ─► Sprache je Satz ─► Normalisierung ─► Vorrat oder Stimme ─► Lautsprecher
                                                                                    (de: ZONOS3, en: Phonon)
```

| Modul | Aufgabe |
|---|---|
| `audio_io` | Mikrofon und Lautsprecher (48 kHz), AEC3, 32-ms-Rahmen bei 16 kHz an das Zuhören; Wiedergabepuffer mit Sitzungsmarken, Pause/Weiter/Verwerfen; Einspeisen von WAV-Dateien und simuliertes Echo für Messläufe |
| `vad` | Silero VAD v5 und Smart Turn v3.2 (ONNX, CPU), Merkmale ohne `transformers` |
| `asr` | Parakeet in genau einem MLX-Arbeitsthread; überholte Aufträge entfallen; optional Beam-Suche mit Wortverstärkung (`vocab`) |
| `turn`, `langid` | Satzende nach Klang und Wortlaut in beiden Sprachen; Stopp-Befehle; Sprache je Äußerung und Satz |
| `listen` | Zustandsautomat einer Äußerung: Beginn, Satzende, Denkpause, vorläufig/bestätigt/zurückgezogen, Reinreden, Echo |
| `speech` | Antworten und Tonsitzungen, Satz-Warteschlange, Startmarke bei leerem Puffer, Pausen, Abbruch, Messpunkte (eigene Worte getrennt von Ansagen) |
| `chunker`, `speakable`, `normalize_de`, `normalize_en` | Satzgrenzen im Strom, Text sprechbar machen, Zahlen, Daten, Einheiten ausschreiben |
| `voice`, `zonos_voice` | Phonon (Rust-Laufzeit `ptts`, Metal) und ZONOS3 (MLX) mit Startmarke, Stopp-Verstärkung, frühem Stopp nach der Satz-Stille, Stille-Gate vorn und hinten, Pegel; Weiche je Sprache |
| `ack`, `narrate` | Vorrat geprüfter Sätze (Quittungen, Kurzsätze, Werkzeug-Ansagen; je drei Takes, von Parakeet nachgehört), Werkzeug-Ansage |
| `engine` | verbindet alles; Ereignisse als JSON-Zeilen auf stdout, Kommandos über HTTP auf einem Unix-Socket ([PROTOKOLL.md](PROTOKOLL.md)) |
| `hooks/voice.tsx` | der Mod in Claude Code: Befehl, Engine starten, Äußerung einreichen, Werkzeuge bis zur Bestätigung halten, Antwort-Deltas weiterreichen, abbrechen, Statuszeile |

## Nebenläufigkeit

- Audio-Rückruf → Warteschlange → Zuhör-Thread (VAD, Zustandsautomat); Satzende-Prüfungen in einem kleinen Pool.
- Ein MLX-Thread für Parakeet, ein Sprach-Thread für die Stimme (ZONOS3 hält zusätzlich eine Sperre). Der Puffer-Cache
  von MLX gilt für den ganzen Prozess; unter 512 MB bremst er ZONOS3 deutlich (gemessen: Echtzeitfaktor 0,87 statt 0,61).
- Sperren nur in einer Richtung: `Engine.lock` vor `Speaker.lock`, nie umgekehrt.

## Messen

- `bench/pruefstand.py`, `metriken.py`, `akzent.py`, `bericht.py`: Stimmqualität je Satz, Akzentabstand, Übersicht mit
  Konfidenzintervallen ([STIMME.md](STIMME.md), [pruefstand.md](pruefstand.md)).
- `bench/selbsttest.py`: Geräusche, Denkpausen, Weitersprechen, Satzende-Latenz, Reinreden, Echo ([selbsttest.md](selbsttest.md)).
- `bench/bench_claude.py`: Ende zu Ende mit `claude -p` und eingespeistem Audio, dieselben 24 Anfragen wie beim
  Vorgänger; `ARGUS_VOICE_TIMING_LOG` schreibt je Satz Wartezeit, erstes Audiostück und Pufferstand mit.
- `bench/asr_boost.py`, `halbsatz.py`, `nachstellen_werkzeug.py`, `gespraech.py`: Einzelversuche (Wortverstärkung,
  Halbsätze, Werkzeugrunde, Hörproben ganzer Antworten).
