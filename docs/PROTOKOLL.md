# Protokoll zwischen Mod und Sprach-Engine (Version 2)

Der Mod (`hooks/voice.tsx`, läuft in Claude Code) startet die Engine (`engine/`, Python) als Kindprozess:

```
~/.claude/agent-voice-v2/venv/bin/python -m agent_voice2 serve --socket /tmp/agent-voice-2-<id>/engine.sock
    [--lang de|en] [--backend mixed|zonos|phonon] [--voice-de NAME] [--voice-en NAME] [--input NAME] [--output NAME]
    [--project ORDNER] [--aec auto|on|off] [--no-ack] [--no-greeting] [--inject] [--mute-output] [--echo-sim GAIN DELAY]
    [--asr-beam N] [--asr-boost GEWICHT] [--tts-device metal|cpu]
```

- Arbeitsordner und `PYTHONPATH`: `<plugin>/engine`. Die Umgebung (`~/.claude/agent-voice-v2/venv`, mit
  `AGENT_VOICE2_HOME` verlegbar) liegt außerhalb des Plugins, weil Claude Code Plugins ohne symbolische Links in
  seinen Cache kopiert.
- `--project`: der Projektordner der Sitzung (vom Mod). Seine Dateinamen bevorzugt die Erkennung, wenn die
  Wortverstärkung an ist (`--asr-beam 4 --asr-boost 2`; Standard aus, siehe README).
- `--lang` ist nur die Startsprache (Begrüßung). Danach folgt alles der Sprache der letzten Äußerung: Parakeet erkennt
  Deutsch und Englisch ohne Vorgabe, die Engine bestimmt die Sprache aus dem Text, die Stimme spricht jeden Satz der
  Antwort in seiner eigenen Sprache.
- **stdout:** nur Ereignisse, eine JSON-Zeile je Ereignis. **stderr:** Menschenlesbares. **Unix-Socket** (HTTP POST,
  JSON): Kommandos, strikt der Reihe nach. Der Socket liegt in einem eigenen Ordner (0700, Socket 0600).
- Die Engine beendet sich, wenn Claude Code verschwindet, auf `/shutdown`, SIGTERM oder SIGINT.

## Ereignisse (Engine → Mod)

| `type` | Felder | Bedeutung |
|---|---|---|
| `state` | `state` | `loading`, `idle`, `listening`, `thinking`, `speaking`, `muted`, `stopped` |
| `ready` | `protocol`, `asr`, `voice`, `languages`, `input`, `output`, `aec`, `headphones`, `load_s`, `phases` | Modelle geladen, Audio läuft |
| `level` | `in`, `out` | Pegel (0 bis 1), fünfmal je Sekunde |
| `hearing` | `text` | Teil-Abschrift, solange der Nutzer spricht |
| `partial` | `text`, `p`, `wait_s` | klingt unfertig („… ähm“), die Engine wartet auf mehr |
| `utterance` | `id`, `text`, `lang`, `status`, `replaces`, `stop`, `interrupted`, `ack`, `busy_turn`, `t_start`, `t_end`, `t_commit`, `decision_ms`, `stt_ms`, `turn_ms`, `p`, `why` | eine Äußerung. `status: "final"` endgültig; `"provisional"` vorläufig (klingt fertig, kann aber eine Denkpause sein). `replaces`: Id einer zurückgezogenen vorläufigen Äußerung, die diese fortsetzt. `stop`: ein Stopp-Befehl. `interrupted: {spoken}`: die Stimme wurde unterbrochen, `spoken` ist, was bis dahin zu hören war |
| `utterance_confirmed` | `id`, `confirm_ms` | die vorläufige Äußerung ist bestätigt (genug Stille) |
| `utterance_retracted` | `id` | der Nutzer hat weitergesprochen: die vorläufige Äußerung gilt nicht, eine vollständige folgt (`replaces`) |
| `barge_pause` | `stop_ms`, `since_inject_ms`? | jemand redet dazwischen: die Stimme ist sofort verstummt (pausiert) |
| `barge_resume` | `text`, `echo` | nur Geräusch oder das eigene Echo: die Stimme spricht weiter |
| `noise` | `text` | Sprache ohne Wörter (Husten, Rascheln): verworfen |
| `reply_audio_start` | `reply`, `kind`, `t_audio`, `latency_ms` | erster Ton einer Antwort. `kind`: `turn`, `ack`, `narration`, `say`, `notice` |
| `reply_done` | `reply`, `kind`, `interrupted`, `spoken` | eine Antwort ist zu Ende (oder abgebrochen) |
| `metrics` | siehe `runden.jsonl` | Messwerte einer Gesprächsrunde |
| `error` | `text`, `fatal`? | Fehler |
| `notice`, `log` | `text` | Hinweise |

## Kommandos (Mod → Engine)

| Pfad | Körper | Wirkung |
|---|---|---|
| `/turn/start` | `turn`, `utterance`? | ein Turn beginnt; antwortet er auf eine *vorläufige* Äußerung, hält die Engine seinen Ton bis zur Bestätigung zurück (Antwort `held: true`) |
| `/text` | `turn`, `text` | ein Stück Antworttext (aus `turn.step`) |
| `/flush` | `turn`, `tool`? | ein Textblock ist zu Ende (Werkzeug folgt): Angefangenes jetzt sprechen |
| `/tool` | `turn`, `tool`, `args` | Claude startet ein Werkzeug; eventuell kurze Ansage |
| `/turn/end` | `turn`, `reason` | Turn zu Ende; `reason: aborted`: sofort verstummen |
| `/say` | `text`, `kind`?, `lang`? | festen Text sprechen (Begrüßung, Hinweis) |
| `/stop` | | sofort verstummen, alles verwerfen |
| `/mute` | `muted` | Mikrofon stumm oder wieder an |
| `/status` | | Zustand der Engine |
| `/shutdown` | | beenden |

Nur im Messmodus (`--inject`): `/inject {path}` speist eine WAV-Datei ein, als käme sie vom Mikrofon; `/idle`
meldet, ob gerade niemand spricht, nichts gespielt wird und kein Turn läuft.

## Ablauf einer Runde

```
Engine: hearing … → utterance {id, status: provisional, ack?}
Mod:    $.prompt.submit (Claude beginnt zu denken) → turn.start → /turn/start {turn, utterance: id} (Ton gehalten)
Mod:    turn.step → /text …; tool.call → wartet, bis die Äußerung bestätigt ist, dann /tool und das Werkzeug läuft
Engine: utterance_confirmed {id} → gehaltener Ton wird hörbar; Mod lässt wartende Werkzeuge laufen
   oder utterance_retracted {id} → Engine verwirft den Ton; Mod bricht den Turn ab ($.turn.abort, Werkzeuge
        abgelehnt) → später utterance {replaces: id, text: ganze Äußerung} → Mod reicht neu ein, mit Hinweis
Mod:    turn.complete → /turn/end
Engine: reply_audio_start → reply_done → metrics
```

Endgültige Äußerungen (`status: final`: Kurzantworten, ganze Fragen, nach abgelaufener Wartezeit) laufen ohne Halten.
Redet der Nutzer, während Claude spricht: `barge_pause`, dann `utterance` mit `interrupted`; der Mod bricht ab und reicht
neu ein, mit dem Hinweis, bis wohin Claude zu hören war. Redet er, während Claude still arbeitet, wird die Äußerung in
den laufenden Turn nachgereicht (`$.session.append`) und, falls Claude sie nicht mehr gesehen hat, danach als neue
Anfrage gestellt.
