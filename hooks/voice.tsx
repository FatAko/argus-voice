/**
 * agent-voice-2: Sprachmodus für Claude Code, zweisprachig (Deutsch und Englisch).
 *
 *   Mikrofon ─► Engine (Silero VAD, Smart Turn, Parakeet) ─► Äußerung ─► $.prompt.submit ─► Claude (/model)
 *   Lautsprecher ◄─ Engine (Stimme) ◄─ Text-Deltas ◄─ turn.step (die Antwort, während sie entsteht)
 *
 * Engine → Mod: JSON-Zeilen auf stdout ($.process.spawn). Mod → Engine: HTTP über einen Unix-Socket.
 *
 * Spekulatives Einreichen: Klingt eine Äußerung fertig, kann aber noch eine Denkpause sein, meldet die Engine sie
 * *vorläufig*. Der Mod reicht sie sofort ein (Claude denkt schon), hält aber jeden Werkzeugaufruf fest, bis die
 * Engine sie bestätigt (genug Stille). Spricht der Nutzer vorher weiter, bricht der Mod den Turn ab und reicht die
 * ganze Äußerung neu ein. Claudes Ton hält die Engine bis zur Bestätigung zurück. So kostet Geduld keine Antwortzeit.
 */
import { atom, read, update } from 'claude-code'
import type { EngineInterface, PluginOptions, Register } from 'claude-code'

import type { VoiceStatus, VoiceView } from '../types'

type Dollar = EngineInterface
type EngineEvent = { type: string; [key: string]: unknown }
type Outgoing = { path: string; body: Record<string, unknown> }
type Lang = 'de' | 'en'

const COMMAND = 'agent-voice-2'
const VIEW0: VoiceView = {
  status: 'off', heard: '', last: '', lang: '', latencyMs: null, firstSoundMs: null, level: 0, message: '', engine: '',
}
const view = atom({ plugin: 'agent-voice-2', key: 'view' } as const, VIEW0, { shape: 'view-1' })

// ------------------------------------------------------------------------------ Texte für Claude und die Stimme
const RULES = [
  'Sprachmodus ist an (voice mode is on). Ich spreche mit dir; meine Nachrichten sind automatisch erkannte Sprache',
  '(kleine Erkennungsfehler sind möglich: deute, was gemeint ist). Alles, was du als Text schreibst, wird sofort',
  'vorgelesen. Bis ich den Sprachmodus beende, gilt:',
  '- Antworte in der Sprache, in der ich zuletzt gesprochen habe (Deutsch oder Englisch). Answer in the language I',
  '  last spoke (German or English).',
  '- Antworte wie im Gespräch: kurze, vollständige Sätze, ohne Markdown, Listen, Tabellen, Überschriften oder Emojis.',
  '- Beginne mit einem kurzen ersten Satz, damit sofort etwas zu hören ist. Wiederhole nicht die Frage.',
  '- Bevor du länger arbeitest, sag in einem Satz, was du tust. Während der Arbeit schweigst du, außer es passiert',
  '  etwas Wichtiges.',
  '- Am Ende fasse das Ergebnis in ein bis drei Sätzen zusammen. Code, Pfade, Befehle und lange Ausgaben liest du',
  '  nicht vor: Sag nur, was du getan hast und wo es steht.',
  '- Vor riskanten oder unumkehrbaren Aktionen fragst du kurz mündlich nach (Ja oder Nein), nicht mit einem',
  '  Auswahldialog. Klingt ein Datei- oder Befehlsname falsch erkannt, frag nach, bevor du etwas veränderst.',
  '- Unterbreche ich dich, gehst du direkt auf das Neue ein, ohne dich zu entschuldigen.',
].join('\n')
const OFF = 'Sprachmodus ist aus. Ab jetzt antwortest du wieder wie gewohnt im Terminal, mit Formatierung.'
const GREETING: Record<Lang, string> = { de: 'Ich höre.', en: "I'm listening." }

const HINT: Record<Lang, (h: string) => string> = {
  de: h => `Hinweis der Sprachausgabe zur nächsten Nachricht: ${h}`,
  en: h => `Voice output note for the next message: ${h}`,
}
const INTERRUPTED: Record<Lang, (s: string) => string> = {
  de: s => `Du wurdest beim Sprechen unterbrochen; gehört hat der Nutzer bis hier: „${s}“.`,
  en: s => `You were interrupted while speaking; the user heard up to here: "${s}".`,
}
const ACKED: Record<Lang, (s: string) => string> = {
  de: s => `Die Stimme hat schon kurz „${s}“ gesagt; fang direkt mit dem Inhalt an.`,
  en: s => `The voice already said "${s}"; start directly with the content.`,
}
const CONTINUED: Record<Lang, string> = {
  de: 'Die vorige Nachricht war unvollständig (der Nutzer hat nur eine Sprechpause gemacht und dann weitergesprochen). Hier die ganze Äußerung; beantworte nur diese.',
  en: 'The previous message was incomplete (the user only paused and then continued speaking). Here is the full utterance; answer only this one.',
}
const FOLD_IN: Record<Lang, (t: string) => string> = {
  de: t => `[Sprachnachricht, während du arbeitest] ${t}`,
  en: t => `[Voice message while you work] ${t}`,
}
const UNSEEN: Record<Lang, string> = {
  de: 'Das hat der Nutzer gesagt, während du gearbeitet hast; du hast es noch nicht beachtet.',
  en: 'The user said this while you were working; you have not addressed it yet.',
}
const ASK_DENY = 'Sprachmodus ist an: Stell die Frage mündlich in einem kurzen Satz (Möglichkeiten aufzählen) statt mit einem Dialog. / Voice mode is on: ask out loud in one short sentence instead of a dialog.'
const RETRACTED_DENY = 'Der Nutzer spricht noch weiter; dieser Turn wird gleich ersetzt. / The user is still speaking; this turn is being replaced.'
const APPROVAL: Record<Lang, (t: string) => string> = {
  de: t => `Ich brauche deine Freigabe im Terminal, für ${t}.`,
  en: t => `I need your approval in the terminal, for ${t}.`,
}
const TOOL_NAMES: Record<Lang, Record<string, string>> = {
  de: { Bash: 'einen Shell-Befehl', Edit: 'eine Änderung an einer Datei', Write: 'das Schreiben einer Datei', WebFetch: 'einen Webabruf', WebSearch: 'eine Websuche', NotebookEdit: 'eine Notebook-Änderung' },
  en: { Bash: 'a shell command', Edit: 'a file edit', Write: 'writing a file', WebFetch: 'a web request', WebSearch: 'a web search', NotebookEdit: 'a notebook edit' },
}

// ------------------------------------------------------------------------------ Laufzeitzustand
// Modulzustand: Ein Neuladen des Mods beendet auch die Engine; beides beginnt dann von vorn. Was die Statuszeile
// zeigt, liegt in $.state (überlebt das Neuladen).
type Pending = { resolve: (ok: boolean) => void }
const S = {
  opts: {} as PluginOptions,
  active: false,
  ready: false,
  sock: '',
  child: null as AsyncGenerator<unknown, unknown> | null,
  lang: 'de' as Lang,
  mainTurn: null as string | null,
  turnUtt: null as number | null, // Äußerung, auf die der laufende Turn antwortet
  submitted: [] as { text: string; uid: number | null }[], // eingereicht, Turn beginnt gleich (Zuordnung über den Text)
  heldFolds: new Map<number, string>(), // vorläufige Nachträge während Claude arbeitet: erst nach Bestätigung
  provisional: new Set<number>(), // vorläufig eingereicht, noch nicht bestätigt
  retracted: new Set<number>(),
  waiters: new Map<number, Pending[]>(), // Werkzeugaufrufe, die auf Bestätigung warten
  voiceTurn: false,
  foldIns: [] as { text: string; at: number }[],
  lastStepAt: 0,
  toldRules: false,
  lastLevel: 0,
  outbox: [] as Outgoing[],
  pumping: false,
}

function opt(name: string, fallback: string): string {
  const v = S.opts[name]
  return v === undefined || v === '' ? fallback : String(v)
}

function setView($: Dollar, patch: Partial<VoiceView>) {
  return update($, view, v => ({ ...v, ...patch }))
}

// ------------------------------------------------------------------------------ Engine: Kommandos
async function post($: Dollar, path: string, body: Record<string, unknown> = {}): Promise<Record<string, unknown>> {
  if (!S.sock) return {}
  try {
    const r = await $.http.fetch(`http://engine${path}`, {
      method: 'POST', body: JSON.stringify(body), headers: { 'content-type': 'application/json' }, socketPath: S.sock,
    })
    return r.text ? (JSON.parse(r.text) as Record<string, unknown>) : {}
  } catch {
    return {}
  }
}

/** Reiht ein Kommando ein; Textstücke desselben Turns werden zusammengelegt, die Reihenfolge bleibt. */
function send($: Dollar, path: string, body: Record<string, unknown>) {
  if (!S.active || !S.sock) return
  const last = S.outbox[S.outbox.length - 1]
  if (path === '/text' && last && last.path === '/text' && last.body.turn === body.turn) {
    last.body.text = String(last.body.text) + String(body.text)
  } else {
    S.outbox.push({ path, body })
  }
  if (!S.pumping) void pump($)
}

async function pump($: Dollar) {
  S.pumping = true
  try {
    while (S.outbox.length) {
      const m = S.outbox.shift()!
      await post($, m.path, m.body)
    }
  } finally {
    S.pumping = false
  }
}

// ------------------------------------------------------------------------------ Engine: Start/Stopp
function engineDir($: Dollar) {
  return `${$.plugin.root}/engine`
}

/** Die Python-Umgebung liegt außerhalb des Plugins (Claude Code kopiert Plugins ohne symbolische Links in seinen Cache). */
async function homeDir($: Dollar) {
  const home = (await $.env.get('HOME')) ?? ''
  const own = await $.env.get('AGENT_VOICE2_HOME')
  return own ? own.replace(/^~(?=\/|$)/, home) : `${home}/.claude/agent-voice-v2`
}

async function exists($: Dollar, path: string) {
  try {
    await $.fs.stat(path)
    return true
  } catch {
    return false
  }
}

async function start($: Dollar): Promise<string> {
  if (S.active) return 'Der Sprachmodus läuft schon.'
  const py = `${await homeDir($)}/venv/bin/python`
  if (!(await exists($, py))) {
    await setView($, { status: 'setup', message: 'Einrichtung fehlt: /agent-voice-2 setup' })
    return 'Die Sprach-Engine ist noch nicht eingerichtet. Einmalig `/agent-voice-2 setup` ausführen.'
  }
  S.active = true
  S.ready = false
  S.outbox.length = 0
  S.lang = opt('language', 'de') === 'en' ? 'en' : 'de'
  S.sock = `/tmp/agent-voice-2-${Math.random().toString(36).slice(2, 10)}/engine.sock`
  await setView($, { ...VIEW0, status: 'loading', message: 'Modelle werden geladen …' })
  const argv = [py, '-m', 'agent_voice2', 'serve', '--socket', S.sock, '--lang', S.lang]
  for (const [key, flag] of [['voice_de', '--voice-de'], ['voice_en', '--voice-en'], ['input', '--input'], ['output', '--output']] as const) {
    if (opt(key, '')) argv.push(flag, opt(key, ''))
  }
  if (S.opts.acknowledge === false) argv.push('--no-ack')
  if (opt('backend', '')) argv.push('--backend', opt('backend', ''))
  if (Number(opt('effect', '0')) > 0) argv.push('--effect', String(opt('effect', '0')))
  // Projektordner: Dateinamen darin erkennt Parakeet bevorzugt
  const project = await $.session.root().catch(() => '')
  if (project) argv.push('--project', project)
  // Messläufe (bench/bench_claude.py): Audio einspeisen statt Mikrofon, Lautsprecher stumm
  if ((await $.env.get('AGENT_VOICE2_INJECT')) === '1') argv.push('--inject', '--mute-output')
  void runEngine($, argv).catch(() => {})
  return 'Sprachmodus startet …'
}

async function runEngine($: Dollar, argv: string[]) {
  const stream = $.process.spawn({ argv, cwd: engineDir($), env: { PYTHONUNBUFFERED: '1', PYTHONPATH: engineDir($) } })
  S.child = stream
  let buf = ''
  try {
    for await (const { stream: pipe, text } of stream) {
      if (pipe !== 'stdout') continue
      buf += text
      let nl = buf.indexOf('\n')
      while (nl >= 0) {
        const line = buf.slice(0, nl).trim()
        buf = buf.slice(nl + 1)
        nl = buf.indexOf('\n')
        if (line) await handleLine($, line)
      }
    }
  } catch (err) {
    await setView($, { status: 'error', message: `Engine: ${String(err).slice(0, 200)}` })
  } finally {
    const unexpected = S.active
    S.active = false
    S.ready = false
    S.child = null
    S.mainTurn = null
    S.outbox.length = 0
    releaseAll(false)
    if (unexpected) {
      const v = await read($, view)
      if (v.status !== 'error') {
        await setView($, { status: 'error', level: 0, heard: '', message: 'Die Sprach-Engine wurde beendet. /agent-voice-2 startet sie neu.' })
      }
    }
  }
}

async function handleLine($: Dollar, line: string) {
  let ev: EngineEvent
  try {
    ev = JSON.parse(line) as EngineEvent
  } catch {
    return
  }
  try {
    await onEvent($, ev)
  } catch (err) {
    $.ui.log(`agent-voice-2: Ereignis ${ev.type}: ${String(err)}`, { to: 'debug' })
  }
}

async function stop($: Dollar, why = 'Sprachmodus aus.'): Promise<string> {
  if (!S.active) {
    await setView($, { status: 'off', message: '' })
    return 'Der Sprachmodus ist nicht an.'
  }
  await post($, '/shutdown')
  S.active = false
  S.ready = false
  releaseAll(false)
  const child = S.child
  S.child = null
  if (child) {
    try {
      await child.return(undefined)
    } catch {
      // schon weg
    }
  }
  if (S.toldRules) {
    S.toldRules = false
    await $.session.append({ message: { type: 'user', content: [{ type: 'text', text: OFF }] } }).catch(() => {})
  }
  await setView($, { status: 'off', level: 0, heard: '', message: '' })
  return why
}

// ------------------------------------------------------------------------------ Bestätigung abwarten
function release(uid: number, ok: boolean) {
  S.provisional.delete(uid)
  const ws = S.waiters.get(uid)
  S.waiters.delete(uid)
  for (const w of ws ?? []) w.resolve(ok)
}

function releaseAll(ok: boolean) {
  for (const uid of [...S.waiters.keys()]) release(uid, ok)
  S.provisional.clear()
  S.heldFolds.clear()
}

/** Wartet, bis die vorläufige Äußerung bestätigt (true) oder zurückgezogen (false) ist. */
function confirmed(uid: number): Promise<boolean> {
  if (S.retracted.has(uid)) return Promise.resolve(false)
  if (!S.provisional.has(uid)) return Promise.resolve(true)
  return new Promise(resolve => {
    const list = S.waiters.get(uid) ?? []
    list.push({ resolve })
    S.waiters.set(uid, list)
  })
}

// ------------------------------------------------------------------------------ Engine: Ereignisse
async function onEvent($: Dollar, ev: EngineEvent) {
  switch (ev.type) {
    case 'ready': {
      S.ready = true
      await setView($, { status: 'idle', message: '', engine: `Parakeet · ${String(ev.voice ?? '')}` })
      if (!S.toldRules) {
        S.toldRules = true
        await $.session.append({ message: { type: 'user', content: [{ type: 'text', text: RULES }] } }).catch(() => {})
      }
      if (S.opts.greeting !== false) send($, '/say', { text: GREETING[S.lang], lang: S.lang })
      $.ui.toast('Sprachmodus an: einfach lossprechen (Deutsch oder Englisch).')
      return
    }
    case 'state': {
      const s = String(ev.state)
      if (s === 'loading' || s === 'stopped') return
      await setView($, { status: s as VoiceStatus, ...(s === 'idle' ? { heard: '' } : {}) })
      return
    }
    case 'level': {
      const level = Number(ev.in ?? 0)
      if (Math.abs(level - S.lastLevel) >= 0.08) {
        S.lastLevel = level
        await setView($, { level })
      }
      return
    }
    case 'hearing':
      await setView($, { heard: String(ev.text ?? '') })
      return
    case 'utterance':
      await onUtterance($, ev)
      return
    case 'utterance_confirmed': {
      const uid = Number(ev.id)
      release(uid, true)
      const fold = S.heldFolds.get(uid)
      if (fold !== undefined) {  // vorläufiger Nachtrag ist bestätigt: jetzt nachreichen
        S.heldFolds.delete(uid)
        await foldIn($, fold)
      }
      return
    }
    case 'utterance_retracted': {
      const uid = Number(ev.id)
      S.retracted.add(uid)
      release(uid, false)
      S.heldFolds.delete(uid)
      if (S.mainTurn && S.turnUtt === uid) {
        await $.turn.abort({ turnId: S.mainTurn }).catch(() => {})
      }
      return
    }
    case 'reply_audio_start': {
      const ms = typeof ev.latency_ms === 'number' ? ev.latency_ms : null
      if (ms === null) return
      if (ev.kind === 'turn') await setView($, { latencyMs: ms })
      if (ev.kind === 'ack' || ev.kind === 'turn') {
        await update($, view, v => ({ ...v, firstSoundMs: v.firstSoundMs === null || ev.kind === 'ack' ? ms : Math.min(ms, v.firstSoundMs) }))
      }
      return
    }
    case 'metrics':
      $.ui.log(`agent-voice-2: ${JSON.stringify(ev)}`, { to: 'debug' })
      return
    case 'error': {
      const text = String(ev.text ?? 'Fehler')
      if (ev.fatal) {
        await setView($, { status: 'error', message: text })
        $.ui.toast(`Sprachmodus: ${text}`)
      } else {
        $.ui.log(`agent-voice-2: ${text}`, { to: 'debug' })
      }
      return
    }
    case 'notice': {
      const text = String(ev.text ?? '')
      await setView($, { message: text })
      $.ui.toast(`Sprachmodus: ${text}`)
      return
    }
    default:
      return
  }
}

/**
 * Reicht eine Äußerung als Nutzerprompt ein. Hinweise (Quittung schon gesagt, unterbrochen, Fortsetzung) stehen in
 * einer unsichtbaren Zeile davor: Die prompt.submit-Hooks eines Plugins sehen dessen eigene Einreichung nicht.
 */
async function submitSpoken($: Dollar, text: string, hints: string[], uid: number | null) {
  if (hints.length) {
    await $.session.append({ message: { type: 'user', content: [{ type: 'text', text: HINT[S.lang](hints.join(' ')) }] } }).catch(() => {})
  }
  S.submitted.push({ text, uid })
  if (S.submitted.length > 8) S.submitted.shift()
  await $.prompt.submit({ text, asUser: true })
}

/** Ein Nachtrag, während Claude arbeitet: in den laufenden Turn, Claude sieht ihn beim nächsten Schritt. */
async function foldIn($: Dollar, text: string) {
  S.foldIns.push({ text, at: Date.now() })
  await $.session.append({ message: { type: 'user', content: [{ type: 'text', text: FOLD_IN[S.lang](text) }] } }).catch(() => {})
}

/** Welche Äußerung hat diesen Turn ausgelöst? Zugeordnet über den eingereichten Text (null: getippt o. Ä.). */
function takeSubmitted(text: string): number | null {
  const i = S.submitted.findIndex(x => x.text === text)
  if (i < 0) return null
  const [hit] = S.submitted.splice(i, 1)
  return hit?.uid ?? null
}

async function onUtterance($: Dollar, ev: EngineEvent) {
  const text = String(ev.text ?? '').trim()
  if (!text) return
  const uid = typeof ev.id === 'number' ? ev.id : null
  S.lang = ev.lang === 'en' ? 'en' : 'de'
  await setView($, { last: text, heard: '', lang: S.lang })
  const interrupted = ev.interrupted as { spoken?: string } | null
  if (ev.stop) {
    if (S.mainTurn) await $.turn.abort({ turnId: S.mainTurn }).catch(() => {})
    send($, '/stop', {})
    return
  }
  if (uid !== null && ev.status === 'provisional') S.provisional.add(uid)
  const hints: string[] = []
  if (typeof ev.replaces === 'number') hints.push(CONTINUED[S.lang])
  if (interrupted?.spoken) hints.push(INTERRUPTED[S.lang](interrupted.spoken.slice(-400)))
  if (typeof ev.ack === 'string' && ev.ack) hints.push(ACKED[S.lang](ev.ack))
  const replacing = typeof ev.replaces === 'number' && S.turnUtt === ev.replaces
  if (S.mainTurn && !interrupted && !replacing) {
    // Claude arbeitet gerade (ohne zu sprechen): nachreichen statt abbrechen. Vorläufiges erst nach Bestätigung,
    // damit ein zurückgezogener Anfang nicht doppelt bei Claude ankommt.
    if (uid !== null && ev.status === 'provisional') {
      S.heldFolds.set(uid, text)
      return
    }
    await foldIn($, text)
    return
  }
  if (S.mainTurn) {
    await $.turn.abort({ turnId: S.mainTurn }).catch(() => {})
    S.mainTurn = null
  }
  await submitSpoken($, text, hints, uid)
}

// ------------------------------------------------------------------------------ setup / status
async function setup($: Dollar): Promise<string> {
  const dir = engineDir($)
  const home = await homeDir($)
  await setView($, { status: 'setup', message: 'Python-Umgebung wird eingerichtet (uv sync) …' })
  let sync = { exitCode: 127, stdout: '', stderr: 'uv nicht gefunden' }
  try {
    sync = await $.process.run(['uv', 'sync', '--frozen', '--no-dev', '--no-install-project', '--inexact', '--project', dir],
      { cwd: dir, timeoutMs: 600_000, env: { UV_PROJECT_ENVIRONMENT: `${home}/venv` } })
  } catch (err) {
    sync = { exitCode: 127, stdout: '', stderr: String(err) }
  }
  if (sync.exitCode !== 0) {
    await setView($, { status: 'error', message: 'uv sync fehlgeschlagen' })
    return `Einrichtung fehlgeschlagen: \`uv sync\` (${sync.stderr.slice(-400)}).`
  }
  await setView($, { message: 'Modelle werden geladen …' })
  let last = ''
  const argv = [`${home}/venv/bin/python`, '-m', 'agent_voice2', 'setup']
  for (const [key, flag] of [['voice_de', '--voice-de'], ['voice_en', '--voice-en'], ['backend', '--backend']] as const) {
    if (opt(key, '')) argv.push(flag, opt(key, ''))
  }
  const run = $.process.spawn({ argv, cwd: dir, env: { PYTHONPATH: dir } })
  for await (const { stream, text } of run) {
    if (stream !== 'stdout') continue
    for (const line of text.split('\n')) {
      try {
        const msg = (JSON.parse(line) as { text?: string }).text ?? ''
        if (msg) {
          last = msg
          await setView($, { message: msg })
        }
      } catch {
        // keine JSON-Zeile
      }
    }
  }
  let code: number | null = 1
  try {
    code = (await run.result).code
  } catch {
    code = 1
  }
  await setView($, { status: code === 0 ? 'off' : 'error', message: code === 0 ? '' : 'Modelle konnten nicht geladen werden' })
  return code === 0 ? 'Einrichtung fertig. Mit `/agent-voice-2` den Sprachmodus einschalten.' : `Einrichtung fehlgeschlagen. Letzte Meldung: ${last}`
}

async function status($: Dollar): Promise<string> {
  const v = await read($, view)
  const lines = [`Sprachmodus: ${S.active ? STATUS_LABEL[v.status] ?? v.status : 'aus'}`]
  if (v.engine) lines.push(`Erkennung · Stimme: ${v.engine}`)
  if (v.latencyMs !== null) lines.push(`Letzte Antwort: erster Ton ${v.latencyMs} ms nach Sprechende`)
  if (v.firstSoundMs !== null) lines.push(`Erster Laut überhaupt (auch Quittung): ${v.firstSoundMs} ms`)
  if (S.active) {
    const s = await post($, '/status')
    if (s.state) lines.push(`Engine: ${JSON.stringify(s)}`)
  }
  return lines.join('\n')
}

// ------------------------------------------------------------------------------ Statuszeile
type RenderInput = Parameters<Dollar['ui']['resolve']>[0]

function band($: Dollar, e: RenderInput, v: VoiceView) {
  const { Box, Text, Button } = $.ui.resolve(e)
  const props = (e as unknown as { props?: { bodyColumns?: number } }).props
  const width = Math.max(30, props?.bodyColumns ?? 80)
  const label = STATUS_LABEL[v.status] ?? v.status
  const color = STATUS_COLOR[v.status] ?? 'gray'
  const bars = v.status === 'listening' || v.status === 'idle' ? meter(v.level) : ''
  const said = v.status === 'listening' && v.heard ? v.heard : v.last
  const lat = v.latencyMs !== null ? `${(v.latencyMs / 1000).toFixed(1)} s` : ''
  const lang = v.lang ? ` ${v.lang.toUpperCase()}` : ''
  const room = Math.max(10, width - label.length - lat.length - 34)
  const shown = said ? `„${said.length > room ? '…' + said.slice(-room + 1) : said}“` : ''
  return (
    <Box flexDirection="row">
      <Text color={color} bold>{`🎙 ${label}`}</Text>
      {lang ? <Text dimColor>{lang}</Text> : null}
      {bars ? <Text color="green">{` ${bars}`}</Text> : null}
      {shown ? <Text dimColor>{`  ${shown}`}</Text> : null}
      {v.message ? <Text color={v.status === 'error' ? 'red' : 'yellow'}>{`  ${v.message}`}</Text> : null}
      {lat ? <Text dimColor>{`  ${lat}`}</Text> : null}
      {S.active ? <Text>{'  '}</Text> : null}
      {S.active ? <Button key="mute" plain label={v.status === 'muted' ? 'laut' : 'stumm'} onPress={() => send($, '/mute', { muted: v.status !== 'muted' })} /> : null}
      {S.active ? <Text>{' '}</Text> : null}
      {S.active && v.status === 'speaking' ? <Button key="quiet" plain label="still" onPress={() => send($, '/stop', {})} /> : null}
      {S.active && v.status === 'speaking' ? <Text>{' '}</Text> : null}
      {S.active ? <Button key="off" plain label="aus" onPress={() => void stop($)} /> : null}
    </Box>
  )
}

// ------------------------------------------------------------------------------ Hooks
export const register: Register = (on, options) => {
  S.opts = options

  on('session.start', async ($, e, next) => {
    const started = await next(e)
    await $.command.register({
      name: COMMAND,
      description: 'Sprachmodus: mit dem Agenten sprechen, Deutsch und Englisch (an/aus, setup, status)',
      argumentHint: '[an|aus|setup|status|stumm|laut|still]',
      immediate: true,
    })
    await setView($, VIEW0)
    return started
  })

  on('session.end', async ($, e, next) => {
    if (S.active) await stop($).catch(() => '')
    return next(e)
  })

  on('command.run', { command: COMMAND }, async ($, e) => {
    const arg = e.args.trim().toLowerCase()
    if (arg === 'setup') return { text: await setup($) }
    if (arg === 'status') return { text: await status($) }
    if (arg === 'stumm' || arg === 'mute') {
      send($, '/mute', { muted: true })
      return { text: 'Mikrofon stumm. Mit `/agent-voice-2 laut` wieder an.' }
    }
    if (arg === 'laut' || arg === 'unmute') {
      send($, '/mute', { muted: false })
      return { text: 'Mikrofon wieder an.' }
    }
    if (arg === 'still' || arg === 'quiet') {
      send($, '/stop', {})
      return { text: 'Still.' }
    }
    if (['aus', 'off', 'stop', 'stopp'].includes(arg) || (arg === '' && S.active)) return { text: await stop($) }
    if (['an', 'on', 'start', 'ein'].includes(arg) || arg === '') return { text: await start($) }
    return { text: 'Unbekannt. Möglich: `/agent-voice-2` (an/aus), `setup`, `status`, `stumm`, `laut`, `still`.' }
  })

  // Nach einer Kompaktierung stehen die Regeln vielleicht nicht mehr im Verlauf: neu einfügen
  on('session.compact', async ($, e, next) => {
    const done = await next(e)
    if (S.active && S.toldRules && e.agentId === undefined) {
      await $.session.append({ message: { type: 'user', content: [{ type: 'text', text: RULES }] } }).catch(() => {})
    }
    return done
  })

  on('turn.start', async ($, e, next) => {
    // Buchführung vor dem Weiterreichen: Ereignisse der Engine (bestätigt, zurückgezogen) können sonst dazwischenkommen
    if (S.active && S.ready && e.agentId === undefined) {
      const uid = takeSubmitted(e.text)
      S.mainTurn = e.turnId
      S.turnUtt = uid
      S.voiceTurn = uid !== null
      S.foldIns = []
      send($, '/turn/start', { turn: e.turnId, utterance: uid })
    }
    const started = await next(e)
    if (S.active && e.agentId === undefined && S.turnUtt !== null && S.retracted.has(S.turnUtt) && S.mainTurn === e.turnId) {
      await $.turn.abort({ turnId: e.turnId }).catch(() => {})  // schon zurückgezogen, bevor der Turn lief
    }
    return started
  })

  on('turn.step', async function* ($, e, next) {
    if (!S.active || !S.ready || e.agentId !== undefined) {
      return yield* next(e)
    }
    S.lastStepAt = Date.now()
    const effort = opt('effort', 'fast')
    let step = e
    if (effort === 'low' || effort === 'medium') step = { ...e, effort }
    else if (effort === 'fast' && S.voiceTurn && e.index === 0) step = { ...e, effort: 'low' }
    for await (const chunk of next(step)) {
      if (chunk.kind === 'text') send($, '/text', { turn: e.turnId, text: chunk.text })
      else if (chunk.kind === 'tool') send($, '/flush', { turn: e.turnId, tool: chunk.name })
      yield chunk
    }
  })

  on('turn.complete', async ($, e, next) => {
    const done = await next(e)
    if (S.active && e.agentId === undefined && S.mainTurn === e.turnId) {
      send($, '/turn/end', { turn: e.turnId, reason: e.reason })
      S.mainTurn = null
      S.turnUtt = null
      S.voiceTurn = false
      const unseen = S.foldIns.filter(f => f.at > S.lastStepAt)
      S.foldIns = []
      if (unseen.length && e.reason === 'answer') {
        void submitSpoken($, unseen.map(f => f.text).join(' '), [UNSEEN[S.lang]], null)
      }
    }
    return done
  })

  // Vorläufige Äußerung: Werkzeuge erst laufen lassen, wenn sie bestätigt ist (keine Nebenwirkungen auf Verdacht)
  on('tool.call', async ($, e, next) => {
    if (S.active && S.ready && e.agentId === undefined && S.mainTurn) {
      const uid = S.turnUtt
      if (uid !== null && (S.provisional.has(uid) || S.retracted.has(uid))) {
        const ok = await confirmed(uid)
        if (!ok) return { deny: RETRACTED_DENY }
      }
      const raw = e as unknown as Record<string, unknown>
      const args: Record<string, string> = {}
      for (const key of ['file_path', 'notebook_path', 'path', 'command', 'pattern', 'query', 'url']) {
        if (typeof raw[key] === 'string') args[key] = String(raw[key]).slice(0, 300)
      }
      send($, '/tool', { turn: S.mainTurn, tool: String(e.tool), args })
    }
    return next(e)
  })

  on('tool.call', { tool: 'AskUserQuestion' }, ($, e, next) =>
    S.active && S.ready && e.agentId === undefined ? { deny: ASK_DENY } : next(e))

  on('tool.check', async ($, e, next) => {
    const verdict = await next(e)
    if (S.active && S.ready && verdict.decision === 'ask' && e.approver === 'person' && e.agentId === undefined && e.tool_use_id) {
      const name = TOOL_NAMES[S.lang][e.tool] ?? (S.lang === 'de' ? `das Werkzeug ${e.tool}` : `the tool ${e.tool}`)
      send($, '/say', { text: APPROVAL[S.lang](name), kind: 'notice', lang: S.lang })
    }
    return verdict
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const v = await read($, view)
    if (v.status === 'off' && !v.message) return next(e)
    return band($, e, v)
  })
}

// ------------------------------------------------------------------------------ kleine Helfer
const STATUS_LABEL: Record<string, string> = {
  off: 'aus', setup: 'Einrichtung', loading: 'startet', idle: 'bereit', listening: 'hört zu', thinking: 'denkt',
  speaking: 'spricht', muted: 'stumm', error: 'Fehler',
}
const STATUS_COLOR: Record<string, string> = {
  setup: 'yellow', loading: 'yellow', idle: 'green', listening: 'cyan', thinking: 'magenta', speaking: 'blue',
  muted: 'gray', error: 'red',
}

function meter(level: number): string {
  const blocks = ' ▁▂▃▄▅▆▇█'
  return blocks[Math.max(0, Math.min(8, Math.round(level * 8)))] ?? ''
}
