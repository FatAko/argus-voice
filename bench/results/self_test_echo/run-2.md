# Self test of the speech engine

Run: 2026-12-02 20:49, voice: Qwen3-TTS 0.6B (butler). Audio is injected instead of recorded (test utterances: Pocket TTS, voice "michael", as for the predecessor); echo, typing and coughing are synthetic, Claude's replies are simulated (text stream).

| Check | Expected | Result | Passed |
|---|---|---|---|
| echo with echo cancellation: the agent hears itself (-6 dB, 50 ms) | 0 self-interruptions, reply complete | 0 pauses, complete: yes | yes |
| interrupting (despite loudspeaker echo): first sound to silence | <= 300 ms, "Stopp"/"Stop" recognized | 318 ms, 248 ms, 321 ms, 308 ms, 318 ms, 248 ms, 158 ms; stop recognized 5/7 | **no** |

**1 of 2 checks passed.**

- barge_echo: median 308 ms, min 158, max 321 (n=7)
