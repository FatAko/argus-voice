/**
 * argus-voice: a voice mode for Claude Code, in German and English.
 *
 *   microphone ─► engine (Silero VAD, Smart Turn, Parakeet) ─► utterance ─► $.prompt.submit ─► Claude (/model)
 *   loudspeaker ◄─ engine (voice) ◄─ text deltas ◄─ turn.step (the reply, while it is being written)
 *
 * Engine → mod: JSON lines on stdout ($.process.spawn). Mod → engine: HTTP over a Unix socket.
 *
 * Speculative submit: when an utterance sounds finished but may still be a thinking pause, the engine reports it as
 * *provisional*. The mod submits it at once (Claude starts thinking) but holds every tool call until the engine
 * confirms it (enough silence). If the user goes on speaking first, the mod aborts the turn and submits the whole
 * utterance again. The engine holds Claude's audio back until the confirmation. Patience thus costs no response time.
 */
import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { VoiceStatus, VoiceView } from '../types'

type Dollar = EngineInterface
type EngineEvent = { type: string; [key: string]: unknown }
type Outgoing = { path: string; body: Record<string, unknown> }
type Lang = 'de' | 'en'

const COMMAND = 'argus-voice'
const VIEW0: VoiceView = {
  status: 'off', heard: '', last: '', lang: '', latencyMs: null, firstSoundMs: null, level: 0, message: '', engine: '',
}
const view = atom({ plugin: 'argus-voice', key: 'view' } as const, VIEW0, { shape: 'view-1' })

// ------------------------------------------------------------------------------ texts for Claude and for the voice
const RULES = [
  'Voice mode is on: we are talking out loud. My messages are transcribed speech, so expect small recognition errors',
  'and go by what I mean. Everything you write is read aloud as you write it. Until I switch voice mode off:',
  '- Talk the way people talk in a conversation: short, natural sentences, usually one to three. Say less rather than',
  '  more; I will ask when I want more.',
  '- Answer in the language I last spoke (German or English).',
  '- Lead with the answer itself, in a short first sentence. Do not repeat my question.',
  '- Do not narrate your work. Never announce or describe what you are doing or about to do ("Let me check...",',
  '  "I\'ll run the tests...", "Reading the file now..."), and do not mention tools, commands, file names, paths or',
  '  intermediate steps. Work quietly, then tell me in a sentence or two what came of it, the way a colleague would.',
  '- Only use tools when what I ask for needs them. Questions, ideas, opinions and small talk are conversation: just',
  '  answer.',
  '- No markdown, lists, tables, headings, code or emojis: none of it can be spoken.',
  '- Before anything risky or irreversible, ask me briefly out loud (yes or no), not with a dialog. If a file or',
  '  command name sounds misheard, ask before you change anything.',
  '- If I interrupt you, respond to what I just said, without apologizing.',
].join('\n')
const OFF = 'Voice mode is off. From now on, answer in the terminal as usual, with formatting.'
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
const ASK_DENY = 'Voice mode is on: ask the question out loud in one short sentence (name the options) instead of with a dialog.'
const RETRACTED_DENY = 'The user is still speaking; this turn is about to be replaced.'
// Said at most once per turn, and without naming the tool: the conversation should not turn into a list of commands.
const APPROVAL: Record<Lang, string> = {
  de: 'Ich brauche kurz deine Freigabe im Terminal.',
  en: 'I need your okay in the terminal.',
}

// ------------------------------------------------------------------------------ runtime state
// Module state: reloading the mod also ends the engine; both start over. What the status line shows lives in $.state
// (it survives the reload).
type Pending = { resolve: (ok: boolean) => void }
const S = {
  active: false,
  ready: false,
  sock: '',
  child: null as AsyncGenerator<unknown, unknown> | null,
  lang: 'de' as Lang,
  mainTurn: null as string | null,
  turnUtt: null as number | null, // the utterance the running turn answers
  submitted: [] as { text: string; uid: number | null }[], // submitted, the turn starts soon (matched by the text)
  heldFolds: new Map<number, string>(), // provisional additions while Claude works: only once confirmed
  provisional: new Set<number>(), // submitted provisionally, not confirmed yet
  retracted: new Set<number>(),
  waiters: new Map<number, Pending[]>(), // tool calls waiting for the confirmation
  voiceTurn: false,
  foldIns: [] as { text: string; at: number }[],
  lastStepAt: 0,
  toldRules: false,
  approvalTurn: null as string | null, // the turn in which the voice last asked for an approval
  lastLevel: 0,
  outbox: [] as Outgoing[],
  pumping: false,
}

function setView($: Dollar, patch: Partial<VoiceView>) {
  return update($, view, v => ({ ...v, ...patch }))
}

// ------------------------------------------------------------------------------ engine: commands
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

/** Queues a command; text pieces of the same turn are merged, the order is kept. */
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

// ------------------------------------------------------------------------------ engine: start/stop
function engineDir($: Dollar) {
  return `${$.plugin.root}/engine`
}

/** The Python environment lives outside the plugin (Claude Code copies plugins into its cache without symlinks). */
async function homeDir($: Dollar) {
  const home = (await $.env.get('HOME')) ?? ''
  const own = await $.env.get('ARGUS_VOICE_HOME')
  return own ? own.replace(/^~(?=\/|$)/, home) : `${home}/.claude/argus-voice`
}

/** Language of the greeting until the user speaks: German on a German system, English otherwise. */
async function startLanguage($: Dollar): Promise<Lang> {
  const locale = (await $.env.get('LC_ALL')) || (await $.env.get('LC_MESSAGES')) || (await $.env.get('LANG')) || ''
  return /^de([_.@-]|$)/i.test(locale) ? 'de' : 'en'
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
  if (S.active) return 'Voice mode is already on.'
  const py = `${await homeDir($)}/venv/bin/python`
  if (!(await exists($, py))) {
    await setView($, { status: 'setup', message: 'not set up: /argus-voice setup' })
    return 'The speech engine is not set up yet. Run `/argus-voice setup` once.'
  }
  S.active = true
  S.ready = false
  S.outbox.length = 0
  S.lang = await startLanguage($)
  S.sock = `/tmp/argus-voice-${Math.random().toString(36).slice(2, 10)}/engine.sock`
  await setView($, { ...VIEW0, status: 'loading', message: 'loading the models …' })
  const argv = [py, '-m', 'argus_voice', 'serve', '--socket', S.sock, '--lang', S.lang]
  // project folder: Parakeet can prefer the file names in it
  const project = await $.session.root().catch(() => '')
  if (project) argv.push('--project', project)
  // measurement runs (bench/end_to_end.py): injected audio instead of the microphone, silent output
  if ((await $.env.get('ARGUS_VOICE_INJECT')) === '1') argv.push('--inject', '--mute-output')
  void runEngine($, argv).catch(() => {})
  return 'Voice mode is starting …'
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
        await setView($, { status: 'error', level: 0, heard: '', message: 'The speech engine stopped. /argus-voice starts it again.' })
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
    $.ui.log(`argus-voice: event ${ev.type}: ${String(err)}`, { to: 'debug' })
  }
}

async function stop($: Dollar, why = 'Voice mode off.'): Promise<string> {
  if (!S.active) {
    await setView($, { status: 'off', message: '' })
    return 'Voice mode is not on.'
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
      // already gone
    }
  }
  if (S.toldRules) {
    S.toldRules = false
    await $.session.append({ message: { type: 'user', content: [{ type: 'text', text: OFF }] } }).catch(() => {})
  }
  await setView($, { status: 'off', level: 0, heard: '', message: '' })
  return why
}

// ------------------------------------------------------------------------------ waiting for the confirmation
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

/** Waits until the provisional utterance is confirmed (true) or retracted (false). */
function confirmed(uid: number): Promise<boolean> {
  if (S.retracted.has(uid)) return Promise.resolve(false)
  if (!S.provisional.has(uid)) return Promise.resolve(true)
  return new Promise(resolve => {
    const list = S.waiters.get(uid) ?? []
    list.push({ resolve })
    S.waiters.set(uid, list)
  })
}

// ------------------------------------------------------------------------------ engine: events
async function onEvent($: Dollar, ev: EngineEvent) {
  switch (ev.type) {
    case 'ready': {
      S.ready = true
      await setView($, { status: 'idle', message: '', engine: `Parakeet · ${String(ev.voice ?? '')}` })
      if (!S.toldRules) {
        S.toldRules = true
        await $.session.append({ message: { type: 'user', content: [{ type: 'text', text: RULES }] } }).catch(() => {})
      }
      send($, '/say', { text: GREETING[S.lang], lang: S.lang })
      $.ui.toast('Voice mode on: just start talking, in German or English.')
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
      if (fold !== undefined) {  // a provisional addition is confirmed: pass it on now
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
      $.ui.log(`argus-voice: ${JSON.stringify(ev)}`, { to: 'debug' })
      return
    case 'error': {
      const text = String(ev.text ?? 'error')
      if (ev.fatal) {
        await setView($, { status: 'error', message: text })
        $.ui.toast(`Voice mode: ${text}`)
      } else {
        $.ui.log(`argus-voice: ${text}`, { to: 'debug' })
      }
      return
    }
    case 'notice': {
      const text = String(ev.text ?? '')
      await setView($, { message: text })
      $.ui.toast(`Voice mode: ${text}`)
      return
    }
    default:
      return
  }
}

/**
 * Submits an utterance as the user's prompt. Notes (acknowledgement already said, interrupted, continuation) go into
 * an invisible line before it: a plugin's prompt.submit hooks do not see its own submission.
 */
async function submitSpoken($: Dollar, text: string, hints: string[], uid: number | null) {
  if (hints.length) {
    await $.session.append({ message: { type: 'user', content: [{ type: 'text', text: HINT[S.lang](hints.join(' ')) }] } }).catch(() => {})
  }
  S.submitted.push({ text, uid })
  if (S.submitted.length > 8) S.submitted.shift()
  await $.prompt.submit({ text, asUser: true })
}

/** Something said while Claude works: into the running turn; Claude sees it at its next step. */
async function foldIn($: Dollar, text: string) {
  S.foldIns.push({ text, at: Date.now() })
  await $.session.append({ message: { type: 'user', content: [{ type: 'text', text: FOLD_IN[S.lang](text) }] } }).catch(() => {})
}

/** Which utterance started this turn? Matched by the submitted text (null: typed or the like). */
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
    // Claude is working (without speaking): pass it on instead of aborting. Provisional text only once confirmed, so
    // that a retracted beginning does not reach Claude twice.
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
  await setView($, { status: 'setup', message: 'setting up the Python environment (uv sync) …' })
  let sync = { exitCode: 127, stdout: '', stderr: 'uv not found' }
  try {
    sync = await $.process.run(['uv', 'sync', '--frozen', '--no-dev', '--no-install-project', '--inexact', '--project', dir],
      { cwd: dir, timeoutMs: 600_000, env: { UV_PROJECT_ENVIRONMENT: `${home}/venv` } })
  } catch (err) {
    sync = { exitCode: 127, stdout: '', stderr: String(err) }
  }
  if (sync.exitCode !== 0) {
    await setView($, { status: 'error', message: 'uv sync failed' })
    return `Setup failed: \`uv sync\` (${sync.stderr.slice(-400)}).`
  }
  await setView($, { message: 'downloading the models …' })
  let last = ''
  const argv = [`${home}/venv/bin/python`, '-m', 'argus_voice', 'setup']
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
        // not a JSON line
      }
    }
  }
  let code: number | null = 1
  try {
    code = (await run.result).code
  } catch {
    code = 1
  }
  await setView($, { status: code === 0 ? 'off' : 'error', message: code === 0 ? '' : 'the models could not be set up' })
  return code === 0 ? 'Setup done. `/argus-voice` turns voice mode on.' : `Setup failed. Last message: ${last}`
}

async function status($: Dollar): Promise<string> {
  const v = await read($, view)
  const lines = [`Voice mode: ${S.active ? STATUS_LABEL[v.status] ?? v.status : 'off'}`]
  if (v.engine) lines.push(`Recognition · voice: ${v.engine}`)
  if (v.latencyMs !== null) lines.push(`Last reply: first sound ${v.latencyMs} ms after you stopped speaking`)
  if (v.firstSoundMs !== null) lines.push(`First sound of any kind (acknowledgement included): ${v.firstSoundMs} ms`)
  if (S.active) {
    const s = await post($, '/status')
    if (s.state) lines.push(`Engine: ${JSON.stringify(s)}`)
  }
  return lines.join('\n')
}

// ------------------------------------------------------------------------------ status line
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
  const shown = said ? `"${said.length > room ? '…' + said.slice(-room + 1) : said}"` : ''
  return (
    <Box flexDirection="row">
      <Text color={color} bold>{`🎙 ${label}`}</Text>
      {lang ? <Text dimColor>{lang}</Text> : null}
      {bars ? <Text color="green">{` ${bars}`}</Text> : null}
      {shown ? <Text dimColor>{`  ${shown}`}</Text> : null}
      {v.message ? <Text color={v.status === 'error' ? 'red' : 'yellow'}>{`  ${v.message}`}</Text> : null}
      {lat ? <Text dimColor>{`  ${lat}`}</Text> : null}
      {S.active ? <Text>{'  '}</Text> : null}
      {S.active ? <Button key="mute" plain label={v.status === 'muted' ? 'unmute' : 'mute'} onPress={() => send($, '/mute', { muted: v.status !== 'muted' })} /> : null}
      {S.active ? <Text>{' '}</Text> : null}
      {S.active && v.status === 'speaking' ? <Button key="quiet" plain label="quiet" onPress={() => send($, '/stop', {})} /> : null}
      {S.active && v.status === 'speaking' ? <Text>{' '}</Text> : null}
      {S.active ? <Button key="off" plain label="off" onPress={() => void stop($)} /> : null}
    </Box>
  )
}

// ------------------------------------------------------------------------------ Hooks
export const register: Register = on => {

  on('session.start', async ($, e, next) => {
    const started = await next(e)
    await $.command.register({
      name: COMMAND,
      description: 'Voice mode: talk with Claude in German or English (on/off, setup, status)',
      argumentHint: '[on|off|setup|status|mute|unmute|quiet]',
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
      return { text: 'Microphone muted. `/argus-voice unmute` turns it back on.' }
    }
    if (arg === 'laut' || arg === 'unmute') {
      send($, '/mute', { muted: false })
      return { text: 'Microphone on again.' }
    }
    if (arg === 'still' || arg === 'quiet') {
      send($, '/stop', {})
      return { text: 'Quiet.' }
    }
    if (['aus', 'off', 'stop', 'stopp'].includes(arg) || (arg === '' && S.active)) return { text: await stop($) }
    if (['an', 'on', 'start', 'ein'].includes(arg) || arg === '') return { text: await start($) }
    return { text: 'Unknown argument. Possible: `/argus-voice` (on/off), `setup`, `status`, `mute`, `unmute`, `quiet`.' }
  })

  // after a compaction the rules may no longer be in the history: add them again
  on('session.compact', async ($, e, next) => {
    const done = await next(e)
    if (S.active && S.toldRules && e.agentId === undefined) {
      await $.session.append({ message: { type: 'user', content: [{ type: 'text', text: RULES }] } }).catch(() => {})
    }
    return done
  })

  on('turn.start', async ($, e, next) => {
    // bookkeeping before passing on: otherwise engine events (confirmed, retracted) can come in between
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
      await $.turn.abort({ turnId: e.turnId }).catch(() => {})  // retracted before the turn ran
    }
    return started
  })

  on('turn.step', async function* ($, e, next) {
    if (!S.active || !S.ready || e.agentId !== undefined) {
      return yield* next(e)
    }
    S.lastStepAt = Date.now()
    // The first step of a spoken request thinks briefly, so the answer starts sooner; later steps (after tools) think
    // with the session's effort.
    const step = S.voiceTurn && e.index === 0 ? { ...e, effort: 'low' as const } : e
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

  // provisional utterance: tools run only once it is confirmed (no side effects on a guess)
  on('tool.call', async ($, e, next) => {
    if (S.active && S.ready && e.agentId === undefined && S.mainTurn) {
      const uid = S.turnUtt
      if (uid !== null && (S.provisional.has(uid) || S.retracted.has(uid))) {
        const ok = await confirmed(uid)
        if (!ok) return { deny: RETRACTED_DENY }
      }
    }
    return next(e)
  })

  on('tool.call', { tool: 'AskUserQuestion' }, ($, e, next) =>
    S.active && S.ready && e.agentId === undefined ? { deny: ASK_DENY } : next(e))

  on('tool.check', async ($, e, next) => {
    const verdict = await next(e)
    if (S.active && S.ready && verdict.decision === 'ask' && e.approver === 'person' && e.agentId === undefined && e.tool_use_id) {
      const turn = S.mainTurn ?? ''
      if (S.approvalTurn !== turn) {
        S.approvalTurn = turn
        send($, '/say', { text: APPROVAL[S.lang], kind: 'notice', lang: S.lang })
      }
    }
    return verdict
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const v = await read($, view)
    if (v.status === 'off' && !v.message) return next(e)
    return band($, e, v)
  })
}

// ------------------------------------------------------------------------------ small helpers
const STATUS_LABEL: Record<string, string> = {
  off: 'off', setup: 'setup', loading: 'starting', idle: 'ready', listening: 'listening', thinking: 'thinking',
  speaking: 'speaking', muted: 'muted', error: 'error',
}
const STATUS_COLOR: Record<string, string> = {
  setup: 'yellow', loading: 'yellow', idle: 'green', listening: 'cyan', thinking: 'magenta', speaking: 'blue',
  muted: 'gray', error: 'red',
}

function meter(level: number): string {
  const blocks = ' ▁▂▃▄▅▆▇█'
  return blocks[Math.max(0, Math.min(8, Math.round(level * 8)))] ?? ''
}
