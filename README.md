# argus-voice

Talk with Claude Code, in German or English, and it answers with a calm butler's voice. Listening and speaking run
locally on your Mac; thinking and acting stay with the Claude model you chose, in your session, with all its tools.

```
/argus-voice        voice mode on or off
```

You speak. A moment after you stop, a short "Okay." or "Moment." tells you it heard you. Claude works quietly - no
"I'm reading the file now" - and then tells you what came of it, in a sentence or two. You can interrupt at any time.

## Install

Requirements: macOS on Apple silicon, a recent Claude Code (tested with 2.1.334), [uv](https://docs.astral.sh/uv/),
about 5 GB of disk space, and microphone permission for your terminal.

```bash
claude plugin marketplace add FatAko/argus-voice
claude plugin install argus-voice@argus-voice
```

Then, once, inside Claude Code:

```
/argus-voice setup
```

This creates a Python environment under `~/.claude/argus-voice` (outside the plugin, because Claude Code copies plugins
into its cache), downloads the two models (NVIDIA Parakeet, 2.5 GB, and Qwen3-TTS, 1.7 GB) and prepares a small cache
of checked short phrases, in a few minutes. After that, `/argus-voice` switches voice mode on in a few seconds.

## Using it

Just start talking, in German or English. A status line above the prompt shows what is happening:

```
listening DE  "Kannst du die Tests laufen lassen"                1.6 s   mute   off
```

| What | How |
|---|---|
| voice mode on / off | `/argus-voice`, or the `off` button in the status line |
| switch languages | just keep talking in the other language |
| interrupt Claude | talk over it; "Stopp", "Warte mal", "Das reicht", "Stop", "Wait", "Hold on" or "Never mind" stop it without a new request |
| end a long answer | `/argus-voice quiet` or the `quiet` button; Esc aborts the turn as usual |
| mute the microphone | `/argus-voice mute` / `unmute`, or the button |
| say something while Claude works | just say it: Claude gets it at its next step |
| state and timings | `/argus-voice status` |

There are no settings. There is one voice, the butler, for both languages; both languages are recognized without being
told; microphone and loudspeaker follow macOS; the greeting follows the system language.

## How it talks

A coding agent that is read aloud easily turns into a running commentary: every command announced, every file named,
long summaries. When voice mode starts, argus-voice asks Claude to talk the way people talk in a conversation:

- short, natural sentences, the answer first, usually one to three sentences;
- the language you last spoke;
- no narration of its work, no tools, commands, file names or paths - it works quietly and then tells you the outcome;
- tools only when your request needs them; questions, ideas and small talk are just answered;
- before anything risky it asks you briefly, out loud.

The engine itself never announces tool calls. While Claude thinks, an instant acknowledgement bridges the silence, and
the status line says `thinking`. If a tool needs your approval in the terminal, the voice says so once per turn,
without naming the tool. Everything Claude does still shows in the terminal as usual.

## How it works

```
microphone ─► echo cancellation ─► Silero VAD ─► Parakeet + Smart Turn ─► utterance ─► Claude (/model)
                                                       │                                  │ text as it is written
                               acknowledgement ◄───────┘                                  ▼
loudspeaker ◄─ butler voice (Qwen3-TTS) ◄─ language per sentence ◄─ speakable text ◄─ sentence splitter
```

- **Listening.** Silero VAD finds speech in 32 ms frames. From the first silent frame on, NVIDIA Parakeet TDT 0.6B v3
  recognizes the utterance, German or English without being told. Smart Turn v3.2 listens to the melody to judge
  whether you are done; word rules for both languages help ("ähm", "and", a trailing comma mean: wait).
- **Patience without waiting.** An utterance that sounds finished goes to Claude at once, *provisionally*: Claude
  starts thinking, but no tool runs and nothing is said until a second of silence confirms it. If you go on talking,
  the turn is replaced by your whole utterance. So waiting for you costs no response time.
- **Speaking.** Claude's reply is spoken while it is being written: code blocks dropped, markdown removed, file names
  made speakable, numbers, dates and units spelled out, each sentence in its own language. The first clause already
  goes to the voice at its first comma.
- **Interrupting.** Talk over the voice and it stops at once; if it was only a noise or its own echo from the
  loudspeaker, it carries on.

More in [docs/architecture.md](docs/architecture.md) and [docs/protocol.md](docs/protocol.md), and in the
[technical report](paper/argus-voice.pdf) (German).

## The voice

The butler is a **synthetic** voice: a seven-second voice prompt that was designed with Qwen3-TTS VoiceDesign from a
written description of a calm, deep, polite butler, originally for the author's assistant Argus, which gave this
plugin its name. It is not a recording of a real person and does not imitate anyone. The plugin speaks with
Qwen3-TTS 0.6B (Apache-2.0) in the 4-bit MLX conversion and uses only the speaker embedding of that prompt, computed
once at start. The same voice speaks German and English, so an English term in a German answer sounds like the same
person. Listen: [samples/](samples).

## Measured

On a MacBook Pro M1 Pro with 16 GB, with injected audio instead of a microphone. Method, raw data and more numbers:
[bench/](bench/README.md) and the report.

**A round of conversation** - real Claude Code sessions (`claude -p`, Claude Opus 5.5), 24 spoken requests per
language in a small test project: small talk, knowledge questions, arithmetic, memory within the conversation and tool
work. Medians, compared with the same run on 2026-11-17, before the conversation rules and with the voices of the time:

| | German | English | German, Nov. | English, Nov. |
|---|---|---|---|---|
| end of speech to the first sound (acknowledgement or Claude) | 228 ms | 216 ms | 212 ms | 206 ms |
| end of speech to Claude's first words, direct answers | 1,583 ms | 1,621 ms | 1,982 ms | 1,826 ms |
| ... rounds with tools | 3,166 ms | 3,466 ms | 3,976 ms | 4,195 ms |
| end of speech to the decision "finished" | 201 ms | 188 ms | 183 ms | 178 ms |
| spoken words per reply | 13 | 16 | 22 | 26 |
| replies that start with a tool announcement | 0 of 24 | 0 of 24 | 11 of 24 | 11 of 24 |

Most of the time until Claude's first words is the model thinking; the engine bridges it with the acknowledgement and
hides its own patience in it. The butler needs about 0.3 s from a finished sentence to sound (the November voices
0.25 s in German, 0.05 s in English).

**Self test of the engine** (no Claude, simulated replies): 18 of 19 checks pass. Noise, typing and coughing trigger
nothing; thinking pauses of up to 1.3 s and speaking on after a pause end in one utterance; with headphones, talking over
the voice silences it in 138-158 ms. Over loudspeakers, with simulated echo, it takes 158-321 ms (median 248 ms over
three runs, 7 of 21 attempts above the 300 ms target), and 16 of 21 "Stop" commands were recognized as such - the deep
butler voice makes its own echo harder to tell from a person than the brighter voices before.

**The voice** - 24 test sentences per language, means with 95 % confidence intervals:

| | UTMOS (naturalness) | language ID | accent distance | CER |
|---|---|---|---|---|
| butler, German | **4.12** [4.05-4.19] | **22.5** | 0.157 | 1.3 % |
| predecessor (Pocket TTS alba), German | 3.89 [3.77-4.00] | 14.6 | 0.188 | 0.8 % |
| best German candidate of November (ZONOS3 Liesel) | 4.04 [3.92-4.15] | 18.3 | **0.153** | 0.4 % |
| butler, English | 4.28 [4.17-4.36] | 8.0 | - | 0.1 % |
| best English candidate of November (Phonon Hadley) | **4.45** [4.39-4.49] | **16.7** | - | 0.1 % |

In German, the butler has the highest naturalness score (the intervals overlap with the best others) and the most
clearly German language ID of all voices measured; in English it is behind Phonon Hadley, at the level of the
predecessor's voice, with a slight colouring. First audio chunk 222 ms, real-time factor 0.46-0.47 on the M1 Pro.

**Resources:** the engine uses 3.3 GB of memory in operation (4.0 GB peak at start) and is ready 4.1 s after
`/argus-voice`; models 4.2 GB, Python environment 0.8 GB.

## Privacy

Audio never leaves the Mac; Claude receives only the recognized text, as if you had typed it. For its timing
statistics the engine keeps a local log of every round, including what you said and the start of the reply, in
`~/.claude/argus-voice/state/rounds.jsonl`; delete it whenever you like.

## Limits

- The time until Claude's first own word is mostly the model's thinking time; the engine can bridge it, not shorten it.
- Parakeet recognizes everyday language very well, technical terms and spoken file names less so ("READMI").
  Claude is told to ask before it changes anything whose name sounds misheard.
- English terms inside German sentences sound German-coloured.
- Claude follows the conversation rules most of the time, not always; after long tool chains a summary may run long.
- Approvals are given in the terminal; the voice only tells you.
- macOS on Apple silicon only.

## Repository

| Path | Content |
|---|---|
| `.claude-plugin/` | plugin manifest and marketplace |
| `hooks/voice.tsx`, `hooks/voice.test.tsx` | the mod inside Claude Code and its tests |
| `engine/argus_voice/` | the speech engine (Python): listening, end of turn, speaking, the control socket |
| `engine/models/` | bundled models: Silero VAD, Smart Turn v3.2, the butler's voice prompt |
| `engine/tests/` | engine tests (`pytest`) |
| `bench/` | measurement tools, inputs and results |
| `docs/` | architecture and protocol |
| `paper/` | technical report (German), generated numbers |
| `samples/` | listening samples of the butler voice |

## Development

```bash
claude plugin test .                                                     # tests of the mod
cd engine && ~/.claude/argus-voice/venv/bin/python -m pytest -q          # tests of the engine
cd paper && ~/.claude/argus-voice/venv/bin/python make_numbers.py && tectonic argus-voice.tex
```

## Credits and licenses

argus-voice is MIT-licensed ([LICENSE](LICENSE)). It builds on the work of others:

| Component | Use | Author | License |
|---|---|---|---|
| [Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) ([MLX conversion](https://huggingface.co/mlx-community/parakeet-tdt-0.6b-v3)) | speech recognition, downloaded at setup | NVIDIA | CC-BY-4.0 |
| [Qwen3-TTS 0.6B Base](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-Base) ([4-bit MLX conversion](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-0.6B-Base-4bit)) | the voice, downloaded at setup | Qwen team, Alibaba | Apache-2.0 |
| [Qwen3-TTS VoiceDesign](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign) | designed the butler's voice prompt (once, not shipped) | Qwen team, Alibaba | Apache-2.0 |
| [Silero VAD](https://github.com/snakers4/silero-vad) | voice activity detection, bundled | Silero Team | MIT |
| [Smart Turn v3.2](https://github.com/pipecat-ai/smart-turn) | end-of-turn detection, bundled | Daily | BSD-2-Clause |
| WebRTC audio processing via [LiveKit](https://github.com/livekit/python-sdks) | echo cancellation (AEC3) | WebRTC authors, LiveKit | BSD-3-Clause, Apache-2.0 |
| [MLX](https://github.com/ml-explore/mlx), [mlx-audio](https://github.com/Blaizzy/mlx-audio), [parakeet-mlx](https://github.com/senstella/parakeet-mlx) | running the models on the Apple GPU | MLX contributors (Apple); Prince Canuma; senstella | MIT, MIT, Apache-2.0 |
| onnxruntime, numpy, sounddevice, soundfile, python-soxr, num2words, huggingface_hub | runtime libraries, installed at setup | their authors | MIT, BSD-3, MIT, BSD-3, LGPL-2.1+, LGPL-2.1, Apache-2.0 |

Used only by the measurement tools: the UTMOS22 port of [SpeechMOS](https://github.com/tarepan/SpeechMOS) (MIT,
vendored), [DNSMOS](https://github.com/microsoft/DNS-Challenge) (Microsoft, CC-BY-4.0), SpeechBrain's
[VoxLingua107](https://huggingface.co/speechbrain/lang-id-voxlingua107-ecapa) and
[ECAPA](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb) models (Apache-2.0), and 40 recordings of
[Thorsten-Voice](https://huggingface.co/datasets/Thorsten-Voice/TV-44kHz-Full) (Thorsten Müller, CC0). The notices
that come with the bundled files are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

argus-voice is an independent project and not affiliated with Anthropic, NVIDIA, Alibaba or any of the authors above.
