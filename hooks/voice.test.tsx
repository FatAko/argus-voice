import { expect, test } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'

const VIEW = {
  status: 'listening',
  heard: 'Kannst du die Tests laufen lassen',
  last: '',
  lang: 'de',
  latencyMs: 1840,
  firstSoundMs: 190,
  level: 0.5,
  message: '',
  engine: 'Parakeet · Qwen3-TTS 0.6B (butler)',
}

const BAND = {
  plugin: 'argus-voice',
  component: 'AbovePrompt',
  requestId: 'band',
  props: {
    hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 6, bodyColumns: 100,
    scroll: { offset: 0, bodyRows: 6 }, view: {},
  },
} as const

function stored(view: Record<string, unknown>) {
  return { value: { value: { shape: 'view-1', value: view }, version: 1 } }
}

test('the status line shows state, language, transcript and latency', async ($, on) => {
  on('state.get', () => stored(VIEW))
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...BAND, surface })
    expect((await ui.find({ type: 'Text', text: /listening/ }))?.text).toContain('listening')
    expect((await ui.find({ type: 'Text', text: /DE/ }))?.text).toContain('DE')
    expect((await ui.find({ type: 'Text', text: /Tests laufen/ }))?.text).toContain('Kannst du die Tests laufen lassen')
    expect((await ui.find({ type: 'Text', text: /1\.8 s/ }))?.text).toContain('1.8 s')
    await ui.unmount()
  }
})

test('when off, the mod draws nothing of its own', async ($, on) => {
  on('state.get', () => stored({ ...VIEW, status: 'off', heard: '', last: '', latencyMs: null }))
  on('ui.render', ($, e) => {
    const { Text } = $.ui.resolve(e)
    return <Text>engine</Text>
  })
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /engine/ }))?.text).toBe('engine')
  expect(await ui.find({ type: 'Text', text: /listening|ready/ })).toBeUndefined()
  await ui.unmount()
})

test('without setup, /argus-voice says what to do (environment outside the plugin)', async ($, on) => {
  const looked: string[] = []
  on('command.register', () => ({ value: { command: 'argus-voice' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('env.get', (_, e) => ({ value: e.name === 'HOME' ? '/Users/test' : undefined }))
  on('fs.stat', (_, e) => {
    looked.push(String((e as { path?: unknown }).path ?? e))
    throw new Error('ENOENT')
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  const out = await $.command.run({ command: 'argus-voice', args: '' } as Parameters<typeof $.command.run>[0])
  expect(out.text ?? '').toContain('/argus-voice setup')
  expect(looked).toContain('/Users/test/.claude/argus-voice/venv/bin/python')
})

test('when off, choice dialogs stay allowed', async ($, on) => {
  on('tool.call', () => ({ result: { ok: true } }))
  const ran = await $.tool.call({ tool: 'AskUserQuestion', questions: [] } as never)
  expect('deny' in (ran as object)).toBe(false)
})

/** Starts voice mode with a fake engine; `lines` are its JSON lines on stdout. */
async function startEngine($: Parameters<TestBody>[0], on: Parameters<TestBody>[1], lines: () => AsyncGenerator<string>,
  env: Record<string, string> = {}) {
  const spawned: string[][] = []
  const posted: { path: string; body: Record<string, unknown> }[] = []
  on('command.register', () => ({ value: { command: 'argus-voice' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.append', () => ({ value: {} }) as never)
  on('env.get', (_, e) => ({ value: e.name === 'HOME' ? '/Users/test' : env[e.name] }))
  on('fs.stat', () => ({ value: { kind: 'file' as const, size: 1, mtimeMs: 0, isLink: false } }))
  on('process.spawn', async function* (_, e) {
    spawned.push([...e.argv])
    if (e.argv.includes('serve')) {
      for await (const line of lines()) yield { stream: 'stdout', text: line + '\n' } as never
    }
    return { value: { code: 0, signal: null } }
  })
  on('http.fetch', (_, e) => {
    const url = String((e as { url?: unknown }).url ?? '')
    const init = (e as { init?: { body?: string } }).init
    posted.push({ path: url.replace('http://engine', ''), body: init?.body ? JSON.parse(init.body) : {} })
    return { value: { status: 200, ok: true, headers: {}, text: '{}' } }
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run({ command: 'argus-voice', args: '' } as Parameters<typeof $.command.run>[0])
  const serve = () => spawned.find(a => a.includes('serve')) ?? []
  return { arg: (flag: string) => serve()[serve().indexOf(flag) + 1], serve, posted }
}

async function* none() {
  // no events
}

test('a German system greets in German', async ($, on) => {
  const { arg } = await startEngine($, on, none, { LANG: 'de_DE.UTF-8' })
  expect(arg('--lang')).toBe('de')
})

test('any other system greets in English', async ($, on) => {
  const { arg } = await startEngine($, on, none, { LANG: 'en_US.UTF-8' })
  expect(arg('--lang')).toBe('en')
})

test('there is nothing to choose: no voice, backend or device reaches the engine', async ($, on) => {
  const { serve } = await startEngine($, on, none, { LANG: 'de_DE.UTF-8' })
  for (const flag of ['--voice-de', '--voice-en', '--backend', '--input', '--output', '--effect', '--no-ack']) {
    expect(serve()).not.toContain(flag)
  }
})

test('measurement run (ARGUS_VOICE_INJECT=1): injected audio, silent output', async ($, on) => {
  const { serve } = await startEngine($, on, none, { ARGUS_VOICE_INJECT: '1' })
  expect(serve()).toContain('--inject')
  expect(serve()).toContain('--mute-output')
})
