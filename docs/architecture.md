# Architecture

argus-voice is a voice mode for Claude Code. Listening and speaking run locally on an Apple silicon Mac; thinking and
acting stay with the model chosen with `/model`, in the running session, with all its tools and permissions.

## Building blocks

```
microphone ─► AEC3 (livekit) ─► Silero VAD ─► Parakeet TDT v3 (speculative from the first silent frame) + Smart Turn v3.2
                                                                                       │ done / likely / wait
                          acknowledgement (cache of checked phrases) ◄─────────────────┤
                                                                                       ▼
                          mod: $.prompt.submit ─► turn of the /model model (tools only after confirmation)
                                                                                       │ turn.step deltas, tool calls
                                                                                       ▼
 code blocks out ─► sentence splitter ─► speakable ─► language per sentence ─► normalization ─► cache or voice ─► speaker
                                                                                      (Qwen3-TTS, the butler)
```

| Module | Task |
|---|---|
| `audio_io` | microphone and loudspeaker (48 kHz), WebRTC AEC3, 32 ms frames at 16 kHz to the listener; playback buffer with session tokens, pause/resume/flush; follows the macOS default output; injection of WAV files and simulated echo for measurement runs |
| `vad` | Silero VAD v5 and Smart Turn v3.2 (ONNX, CPU); Whisper log-mel features in numpy, without `transformers` |
| `asr` | Parakeet in exactly one MLX worker thread; outdated jobs are dropped; optional beam search with word boosting (`vocab`), off by default |
| `turn`, `langid` | end of turn by sound and wording in both languages; stop commands; language per utterance and per sentence |
| `listen` | state machine of an utterance: start, end of turn, thinking pause, provisional/confirmed/retracted, barge-in, echo |
| `speech` | replies and audio sessions, sentence queue, held replies, pauses, cancellation, measurement points |
| `chunker`, `speakable`, `normalize_de`, `normalize_en` | sentence boundaries in the stream, making text speakable, spelling out numbers, dates, units |
| `voice` | Qwen3-TTS 0.6B over MLX with the butler's speaker embedding, silence gate at the start and the end, level calibration |
| `ack` | instant acknowledgements and the cache of checked short phrases (three takes each, heard again by Parakeet) |
| `engine` | connects everything; events as JSON lines on stdout, commands over HTTP on a Unix socket ([protocol.md](protocol.md)) |
| `hooks/voice.tsx` | the mod in Claude Code: command, starting the engine, submitting utterances, holding tools until confirmation, passing reply deltas on, aborting, status line, the conversation rules for Claude |

## Concurrency

- Audio callback → queue → listener thread (VAD, state machine); end-of-turn checks in a small pool.
- One MLX thread for Parakeet, one speech thread for the voice. The buffer cache of MLX is process-wide and set to
  512 MB; smaller limits measurably slowed the voice model.
- Locks in one direction only: `Engine.lock` before `Speaker.lock`, never the other way round.

## Conversation behaviour

The mod adds a short set of rules to the session when voice mode starts (and again after a compaction): talk like a
person in a conversation, keep it short, answer in the language last spoken, do not narrate the work or name tools,
commands, files or paths, use tools only when a request needs them, and report the outcome in a sentence or two. The
engine itself never announces tool calls; when a tool needs approval in the terminal, the voice says so once per turn
without naming the tool.

## Measuring

See [bench/README.md](../bench/README.md): self test without Claude, end-to-end runs with `claude -p` and injected
audio, the voice bench with learned quality measures, and the accent measure. `ARGUS_VOICE_TIMING_LOG=<file>` makes the
speech output log, per sentence, the queueing time, the first audio chunk and the buffer level.
