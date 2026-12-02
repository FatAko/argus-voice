# Self test of the speech engine

Run: 2026-12-02 20:48, voice: Qwen3-TTS 0.6B (butler). Audio is injected instead of recorded (test utterances: Pocket TTS, voice "michael", as for the predecessor); echo, typing and coughing are synthetic, Claude's replies are simulated (text stream).

| Check | Expected | Result | Passed |
|---|---|---|---|
| no text from: silence (4 s) | 0 utterances | 0 | yes |
| no text from: noise (4 s) | 0 utterances | 0 | yes |
| no text from: typing (5 s, synthetic clicks) | 0 utterances | 0 | yes |
| no text from: coughing (3 bursts, synthetic) | 0 utterances | 0 | yes |
| counter-check (de): real speech is recognized | 1 utterance, right language | 'Wie spät ist es gerade in Tokio?' (de) | yes |
| counter-check (en): real speech is recognized | 1 utterance, right language | 'What time is it in Tokyo right now?' (en) | yes |
| thinking pauses of 0.9 s and 0.8 s (de): "Ich hätte gern ... ähm ... eine Übersicht ..." | 1 utterance with the whole sentence | 1: 'Ich hätte gern. Ähm. Eine Übersicht über meine Termine am Montag.' | yes |
| thinking pauses of 1.3 s and 1.2 s (de): "Ich hätte gern ... ähm ... eine Übersicht ..." | 1 utterance with the whole sentence | 1: 'Ich hätte gern. Ähm. Eine Übersicht über meine Termine am Montag.' | yes |
| thinking pauses of 0.9 s and 0.8 s (en): "I would like ... um ... an overview ..." | 1 utterance with the whole sentence | 1: 'I would like. Um an overview of my appointments on Monday.' | yes |
| thinking pauses of 1.3 s and 1.2 s (en): "I would like ... um ... an overview ..." | 1 utterance with the whole sentence | 1: 'I would like. Um, an overview of my appointments on Monday.' | yes |
| speaking on after a 0.6 s pause (de) | in the end 1 utterance with both sentences | 2 reported, 1 retracted, reaching Claude: 'Lösch bitte die Datei notizen.st. Was ist eigentlich der Unterschied zwischen Git und GitHub?' | yes |
| speaking on after a 0.6 s pause (en) | in the end 1 utterance with both sentences | 2 reported, 1 retracted, reaching Claude: 'Please delete the file notes.txt. What is actually the difference between Git and GitHub?' | yes |
| end of speech to decision, finished utterances (12) | median <= 267 ms (predecessor) | median 202 ms, max 269 ms | yes |
| end of speech to first sound (acknowledgement) | median <= 298 ms (predecessor) | median 228 ms (6 acknowledgements) | yes |
| interrupting (headphones, no echo): first sound to silence | <= 300 ms, "Stopp"/"Stop" recognized | 148 ms, 149 ms, 148 ms, 148 ms, 158 ms, 138 ms; stop recognized 6/6 | yes |
| typing while the voice speaks | the reply plays to the end, no text | 0 short pauses, 0 utterances, complete: yes | yes |
| coughing while the voice speaks | the reply plays to the end, no text | 0 short pauses, 0 utterances, complete: yes | yes |
| echo with echo cancellation: the agent hears itself (-6 dB, 50 ms) | 0 self-interruptions, reply complete | 0 pauses, complete: yes | yes |
| interrupting (despite loudspeaker echo): first sound to silence | <= 300 ms, "Stopp"/"Stop" recognized | 209 ms, 228 ms, 258 ms, 321 ms, 318 ms, 178 ms, 158 ms; stop recognized 6/7 | **no** |

**18 of 19 checks passed.**

- decision: median 202 ms, min 179, max 269 (n=12)
- first_sound: median 228 ms, min 216, max 296 (n=6)
- confirm: median 1016 ms, min 1009, max 1019 (n=4)
- barge_headphones: median 148 ms, min 138, max 158 (n=6)
- barge_echo: median 228 ms, min 158, max 321 (n=7)
