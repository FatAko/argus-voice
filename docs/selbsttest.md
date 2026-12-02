# Selbsttest der Sprach-Engine

Zeitpunkt: 2026-11-17 22:52, Stimme: de: ZONOS3-Mini (de: liesel) + en: Phonon (en: phonon-31m-en / Hadley). Audio wird eingespeist statt aufgenommen (Testsätze: Pocket TTS, Stimme „michael“, wie beim Vorgänger); Echo, Tippen und Husten sind synthetisch, Antworten von Claude simuliert (Textstrom).

| Prüfung | Erwartung | Ergebnis | bestanden |
|---|---|---|---|
| Kein Text aus: Stille (4 s) | 0 Äußerungen | 0 | ja |
| Kein Text aus: Rauschen (4 s) | 0 Äußerungen | 0 | ja |
| Kein Text aus: Tippen (5 s, synthetische Klicks) | 0 Äußerungen | 0 | ja |
| Kein Text aus: Husten (3 Stöße, synthetisch) | 0 Äußerungen | 0 | ja |
| Gegenprobe (de): echte Sprache wird erkannt | 1 Äußerung, richtige Sprache | 'Wie spät ist es gerade in Tokio?' (de) | ja |
| Gegenprobe (en): echte Sprache wird erkannt | 1 Äußerung, richtige Sprache | 'What time is it in Tokyo right now?' (en) | ja |
| Denkpausen 0.9 s und 0.8 s (de): „Ich hätte gern … ähm … eine Übersicht …“ | 1 Äußerung mit dem ganzen Satz | 1: 'Ich hätte gern. Ähm. Eine Übersicht über meine Termine am Montag.' | ja |
| Denkpausen 1.3 s und 1.2 s (de): „Ich hätte gern … ähm … eine Übersicht …“ | 1 Äußerung mit dem ganzen Satz | 1: 'Ich hätte gern. Ähm. Eine Übersicht über meine Termine am Montag.' | ja |
| Denkpausen 0.9 s und 0.8 s (en): „I would like … um … an overview …“ | 1 Äußerung mit dem ganzen Satz | 1: 'I would like. Um an overview of my appointments on Monday.' | ja |
| Denkpausen 1.3 s und 1.2 s (en): „I would like … um … an overview …“ | 1 Äußerung mit dem ganzen Satz | 1: 'I would like. Um, an overview of my appointments on Monday.' | ja |
| Weitersprechen nach 0,6 s Pause (de) | am Ende 1 Äußerung mit beiden Sätzen | 2 gemeldet, 1 zurückgezogen, bei Claude: 'Lösch bitte die Datei notizen.st. Was ist eigentlich der Unterschied zwischen Git und GitHub?' | ja |
| Weitersprechen nach 0,6 s Pause (en) | am Ende 1 Äußerung mit beiden Sätzen | 2 gemeldet, 1 zurückgezogen, bei Claude: 'Please delete the file notes.txt. What is actually the difference between Git and GitHub?' | ja |
| Sprechende bis Entscheidung, fertige Äußerungen (12) | Median ≤ 267 ms (Vorgänger) | Median 187 ms, max 197 ms | ja |
| Sprechende bis erster Laut (Quittung) | Median ≤ 298 ms (Vorgänger) | Median 214 ms (8 Quittungen) | ja |
| Unterbrechen (Kopfhörer, kein Echo): erster Laut bis Verstummen | ≤ 300 ms, „Stopp“/„Stop“ erkannt | 158 ms, 147 ms, 128 ms, 138 ms, 120 ms, 118 ms; Stopp erkannt 6/6 | ja |
| Tippen, während die Stimme spricht | Antwort läuft zu Ende, kein Text | 0 kurze Pausen, 0 Äußerungen, vollständig: ja | ja |
| Husten, während die Stimme spricht | Antwort läuft zu Ende, kein Text | 0 kurze Pausen, 0 Äußerungen, vollständig: ja | ja |
| Echo mit Echounterdrückung: Agent hört sich selbst (−6 dB, 50 ms) | 0 Selbstunterbrechungen, Antwort vollständig | 0 Pausen, vollständig: ja | ja |
| Unterbrechen (trotz Lautsprecher-Echo): erster Laut bis Verstummen | ≤ 300 ms, „Stopp“/„Stop“ erkannt | 218 ms, 278 ms, 258 ms, 188 ms, 278 ms, 190 ms, 159 ms; Stopp erkannt 7/7 | ja |

**19 von 19 Prüfungen bestanden.**

- decision: Median 187 ms, min 165, max 197 (n=12)
- first: Median 214 ms, min 193, max 222 (n=8)
- confirm: Median 1016 ms, min 1009, max 1055 (n=4)
- barge_headphones: Median 133 ms, min 118, max 158 (n=6)
- barge_echo: Median 218 ms, min 159, max 278 (n=7)
