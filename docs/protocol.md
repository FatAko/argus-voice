# Protocol between the mod and the speech engine (version 2)

The mod (`hooks/voice.tsx`, running inside Claude Code) starts the engine (`engine/`, Python) as a child process:

```
~/.claude/argus-voice/venv/bin/python -m argus_voice serve --socket /tmp/argus-voice-<id>/engine.sock
    [--lang de|en] [--project FOLDER] [--aec auto|on|off] [--no-ack] [--no-greeting]
    [--inject] [--mute-output] [--echo-sim GAIN DELAY] [--asr-beam N] [--asr-boost WEIGHT]
```

- Working directory and `PYTHONPATH`: `<plugin>/engine`. The environment (`~/.claude/argus-voice/venv`, movable with
  `ARGUS_VOICE_HOME`) lives outside the plugin, because Claude Code copies plugins into its cache without symlinks.
- The mod passes only `--socket`, `--lang` (the start language: German on a German system, English otherwise),
  `--project` (the session's folder) and, for measurement runs (`ARGUS_VOICE_INJECT=1`), `--inject --mute-output`.
  The other flags exist for the measurement tools; the plugin has no settings.
- `--lang` is only the language of the greeting. After that, everything follows the language of the last utterance:
  Parakeet recognizes German and English without being told, the engine determines the language from the text, and
  the voice speaks every sentence of a reply in its own language.
- **stdout:** events only, one JSON line per event. **stderr:** human-readable logs. **Unix socket** (HTTP POST,
  JSON): commands, strictly in order. The socket lives in a folder of its own (0700, socket 0600).
- The engine ends when Claude Code goes away, on `/shutdown`, SIGTERM or SIGINT.

## Events (engine → mod)

| `type` | Fields | Meaning |
|---|---|---|
| `state` | `state` | `loading`, `idle`, `listening`, `thinking`, `speaking`, `muted`, `stopped` |
| `ready` | `protocol`, `asr`, `voice`, `languages`, `input`, `output`, `aec`, `headphones`, `load_s`, `phases` | models loaded, audio running |
| `level` | `in`, `out` | levels (0 to 1), five times a second |
| `hearing` | `text` | partial transcript while the user speaks |
| `partial` | `text`, `p`, `wait_s` | sounds unfinished ("... ähm"), the engine waits for more |
| `utterance` | `id`, `text`, `lang`, `status`, `replaces`, `stop`, `interrupted`, `ack`, `busy_turn`, `t_start`, `t_end`, `t_commit`, `decision_ms`, `stt_ms`, `turn_ms`, `p`, `why` | an utterance. `status: "final"` is final; `"provisional"` sounds finished but may be a thinking pause. `replaces`: id of a retracted provisional utterance that this one continues. `stop`: a stop command. `interrupted: {spoken}`: the voice was interrupted, `spoken` is what had been heard by then |
| `utterance_confirmed` | `id`, `confirm_ms` | the provisional utterance is confirmed (enough silence) |
| `utterance_retracted` | `id` | the user went on speaking: the provisional utterance is void, a complete one follows (`replaces`) |
| `barge_pause` | `stop_ms`, `since_inject_ms`? | someone talks over the voice: it went silent at once (paused) |
| `barge_resume` | `text`, `echo` | only noise or the voice's own echo: the voice goes on |
| `noise` | `text` | speech without words (coughing, rustling): dropped |
| `reply_audio_start` | `reply`, `kind`, `t_audio`, `latency_ms` | first sound of a reply. `kind`: `turn`, `ack`, `say`, `notice` |
| `reply_done` | `reply`, `kind`, `interrupted`, `spoken` | a reply has ended (or was cancelled) |
| `metrics` | see `state/rounds.jsonl` | measurements of one round: `latency_ms`, `first_sound_ms`, `ack_ms`, `end_to_decision_ms`, `decision_to_turn_ms`, `turn_to_first_text_ms`, `first_text_to_sentence_ms`, `sentence_to_sound_ms`, `stt_ms`, `tools` |
| `error` | `text`, `fatal`? | error |
| `notice`, `log` | `text` | notes |

## Commands (mod → engine)

| Path | Body | Effect |
|---|---|---|
| `/turn/start` | `turn`, `utterance`? | a turn begins; if it answers a *provisional* utterance, the engine holds its audio back until the confirmation (answer `held: true`) |
| `/text` | `turn`, `text` | a piece of reply text (from `turn.step`) |
| `/flush` | `turn`, `tool`? | a text block has ended (a tool call follows): speak what has begun; with `tool`, the round counts a tool call |
| `/turn/end` | `turn`, `reason` | the turn has ended; `reason: aborted`: go silent at once |
| `/say` | `text`, `kind`?, `lang`? | speak a fixed text (greeting, approval reminder) |
| `/stop` | | go silent at once, drop everything |
| `/mute` | `muted` | mute the microphone or unmute it |
| `/status` | | the engine's state |
| `/shutdown` | | end |

Only in measurement mode (`--inject`): `/inject {path}` plays a WAV file in as if it came from the microphone;
`/idle` reports whether nobody is speaking, nothing is playing and no turn is running.

## One round

```
engine: hearing ... → utterance {id, status: provisional, ack?}
mod:    $.prompt.submit (Claude starts thinking) → turn.start → /turn/start {turn, utterance: id} (audio held)
mod:    turn.step → /text ...; tool.call → waits until the utterance is confirmed, then the tool runs
engine: utterance_confirmed {id} → the held audio becomes audible; the mod lets waiting tools run
   or   utterance_retracted {id} → the engine drops the audio; the mod aborts the turn ($.turn.abort, tools
        denied) → later utterance {replaces: id, text: the whole utterance} → the mod submits it again, with a note
mod:    turn.complete → /turn/end
engine: reply_audio_start → reply_done → metrics
```

Final utterances (`status: final`: short answers, whole questions, after the waiting time) run without holding.
If the user speaks while Claude speaks: `barge_pause`, then `utterance` with `interrupted`; the mod aborts and submits
again, noting how far Claude had been heard. If the user speaks while Claude works silently, the utterance is folded
into the running turn (`$.session.append`) and, if Claude has not seen it any more, asked afterwards as a new request.
