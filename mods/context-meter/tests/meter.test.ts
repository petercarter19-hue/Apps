import { expect, mock, test } from 'claude-code/testing'

// Context Meter 1.0: the five-part row, the cache with no prompts, the band
// that shows only when needed, the panel, the reports.

const NOW = Date.parse('2026-10-22T17:50:00Z') // 2h 10m before the 5-hour window resets
const MIN = 60000

const REPLY = {
  input_tokens: 1200,
  output_tokens: 800,
  cache_read_input_tokens: 40000,
  cache_creation_input_tokens: 3000,
  model: 'claude-test',
}

const PANE = {
  plugin: 'context-meter',
  component: 'Pane',
  requestId: 'context-meter',
  props: { title: 'Context meter', isFocused: false, bodyColumns: 40, placement: 'dock', scroll: { offset: 0, bodyRows: 60 }, view: {} },
} as const

const BAND = { plugin: 'context-meter', component: 'AbovePrompt', props: { hasSurvey: false, bodyColumns: 120 } } as any

type Seen = { statuses: string[]; notices: string[]; opens: string[]; asks: string[]; toasts: string[] }

function engineAt(on: any, percent: number, limits: { five?: number; week?: number; surface?: string | null; store?: Record<string, unknown>; usage?: unknown } = {}) {
  const seen: Seen = { statuses: [], notices: [], opens: [], asks: [], toasts: [] }
  const up: any[] = []
  const rateLimits: any[] = []
  if (limits.five !== -1) rateLimits.push({ kind: 'five_hour', percentUsed: limits.five ?? 30, resetsAt: '2026-10-22T20:00:00Z' })
  if (limits.week !== -1) rateLimits.push({ kind: 'seven_day', percentUsed: limits.week ?? 12, resetsAt: '2026-10-26T20:00:00Z' })
  on('session.usage', () => ({
    value: limits.usage ?? {
      startedAt: 0,
      context: {
        tokens: percent * 2000,
        window: 200000,
        percent,
        breakdown: {
          categories: [
            { name: 'System prompt', tokens: 3000, color: 'promptBorder', isDeferred: false, kind: 'used' },
            { name: 'Messages', tokens: 90000, color: 'claude', isDeferred: false, kind: 'used' },
            { name: 'Free space', tokens: 60000, color: 'inactive', isDeferred: false, kind: 'free' },
          ],
        },
      },
      rateLimits,
      cost: { usd: 1.5 },
    },
  }))
  const clock = mock.clock(on, { now: NOW })
  mock.store(on, limits.store)
  mock.env(on, { USERPROFILE: 'C:/Users/test' })
  on('session.id', () => ({ value: 'abcdef1234567890' }))
  on('session.cwd', () => ({ value: 'C:/Work' }))
  on('session.model', () => ({ value: 'claude-opus-5-5' }))
  on('session.surfaces', () => ({ value: limits.surface === null ? [] : ['desktop'] }))
  on('session.surface', () => ({ value: limits.surface === null ? null : 'desktop' }))
  on('fs.exists', () => ({ value: false }))
  on('agent.list', () => ({ value: [] }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('ui.toast', (_: any, e: any) => {
    seen.toasts.push(String(e.text))
    return { value: undefined }
  })
  on('ui.status', (_: any, e: any) => {
    seen.statuses.push(String(e.text))
    return { value: undefined }
  })
  on('session.start', (_: any, e: any) => ({ cwd: e.cwd }))
  on('command.register', (_: any, e: any) => ({ value: { command: e.name } }))
  on('ui.open', (_: any, e: any) => {
    seen.opens.push('pane')
    up.push({ id: e.id, title: e.title ?? e.id, isShown: true, isFocused: false, isPlaced: true })
    return { value: { isPlaced: true } }
  })
  on('ui.close', (_: any, e: any) => {
    up.splice(up.findIndex((pane) => pane.id === e.id), 1)
    return { value: undefined }
  })
  on('ui.panes', () => ({ value: [...up] }))
  on('turn.start', (_: any, e: any) => ({ turnId: e.turnId }))
  on('turn.complete', () => ({ text: '' }))
  on('prompt.submit', (_: any, e: any) => ({ text: e.text }))
  on('session.append', (_: any, e: any, next: any) => {
    seen.notices.push(e.message.content.map((block: any) => ('text' in block ? block.text : '')).join(''))
    return next(e)
  })
  return { seen, clock }
}

function start($: any) {
  return $.session.start({ cwd: 'C:/Work', surface: 'desktop', isInteractive: true })
}

function complete($: any, agentId?: string) {
  return $.turn.complete({ answer: 'ok', durationMs: 1000, isAborted: false, turnId: 't', reason: 'answer', usage: REPLY, ...(agentId === undefined ? {} : { agentId }) })
}

function meter($: any, args = '') {
  return $.command.run({ command: 'meter', args, origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 80 } })
}

test('the row always has the same five parts', async ($, on) => {
  const { seen } = engineAt(on, 72)
  await start($)
  expect(seen.statuses.at(-1)).toBe('Context ███████░░░ 72%  ·  Cache ○ none yet  ·  5h 30%, 2h 10m  ·  Week 12%  ·  Session $1.50')
})

test('the row stays full when the plan reports no limits', async ($, on) => {
  const { seen } = engineAt(on, 10, { five: -1, week: -1 })
  await start($)
  expect(seen.statuses.at(-1)).toBe('Context █░░░░░░░░░ 10%  ·  Cache ○ none yet  ·  5h –  ·  Week –  ·  Session $1.50')
})

test('the cache part goes warm, cooling, then cold, and nothing is ever asked', async ($, on) => {
  const { seen, clock } = engineAt(on, 76)
  await start($)
  await complete($)
  expect(seen.statuses.at(-1)).toContain('Cache ● 1h')

  await clock.advance(56 * MIN)
  expect(seen.statuses.at(-1)).toMatch(/Cache ◐ [34]m \d0s/)

  await clock.advance(10 * MIN)
  expect(seen.statuses.at(-1)).toContain('Cache ○ cold, rewrite 152k ($1.22)')

  const sent = await ($ as any).prompt.submit({ text: 'still there?', origin: { kind: 'composer' } })
  expect(sent.drop).toBeUndefined()
  expect(seen.asks).toEqual([])
})

test('while Claude works the cache part says in use', async ($, on) => {
  const { seen } = engineAt(on, 40)
  await start($)
  await complete($)
  await ($ as any).turn.start({ text: 'go', turnId: 't2' })
  expect(seen.statuses.at(-1)).toContain('Cache ● in use')
  await complete($)
  expect(seen.statuses.at(-1)).toContain('Cache ● 1h')
})

test('another chat that is waiting adds a sixth part, and it leaves again', async ($, on) => {
  const other = { id: 'other-chat', label: 'Work · fix the build', state: 'waiting', waitingFor: 'a question', ctx: 40000, window: 200000, ttlMin: 60, lastActivity: NOW - MIN, costUsd: 0.4, updatedAt: NOW }
  const { seen, clock } = engineAt(on, 40, { store: { 'hb:other-chat': other } })
  await start($)
  expect(seen.statuses.at(-1)).toContain('Session $1.50  ·  1 chat waiting on you')
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await pane.find({ type: 'Text', text: /^All chats · 2$/ })).toBeDefined()
  expect(await pane.find({ type: 'Text', text: /needs you: a question/ })).toBeDefined()
  await pane.unmount()
  // an hour of silence from that chat and it is gone from the row
  await clock.advance(61 * MIN)
  expect(seen.statuses.at(-1)).not.toContain('waiting on you')
})

test('a brand-new chat shows the limits another chat just read, and what is already in its window', async ($, on) => {
  const limits = { fiveHour: 61, fiveHourResetsAt: NOW + 90 * MIN, week: 22, weekResetsAt: NOW + 3 * 24 * 60 * MIN, at: NOW - 5000 }
  // before the first reply the engine reports the window and its breakdown, but no fill
  const usage = {
    startedAt: 0,
    context: {
      window: 200000,
      breakdown: {
        categories: [
          { name: 'System tools', tokens: 22000, color: 'inactive', isDeferred: false, kind: 'used' },
          { name: 'Skills', tokens: 10000, color: 'inactive', isDeferred: false, kind: 'used' },
          { name: 'Free space', tokens: 168000, color: 'inactive', isDeferred: false, kind: 'free' },
        ],
      },
    },
    rateLimits: [],
    cost: { usd: 0 },
  }
  const { seen } = engineAt(on, 0, { store: { limits }, usage })
  await start($)
  expect(seen.statuses.at(-1)).toBe('Context ██░░░░░░░░ 16%  ·  Cache ○ none yet  ·  5h 61%, 1h 30m  ·  Week 22%  ·  Session $0')
  expect(seen.notices[0]).toContain('Context ███░░░░░░░░░░░░░░░░░ 16% (32k of 200k)')
})

test('a limit whose window has already reset shows as unknown, not as the old number', async ($, on) => {
  const limits = { fiveHour: 88, fiveHourResetsAt: NOW - MIN, week: 22, weekResetsAt: NOW + 3 * 24 * 60 * MIN, at: NOW - 30 * MIN }
  const { seen } = engineAt(on, 40, { five: -1, week: -1, store: { limits } })
  await start($)
  expect(seen.statuses.at(-1)).toContain('5h –  ·  Week 22%')
})

test('near-limit marks are off by default', async ($, on) => {
  const { seen } = engineAt(on, 40, { five: 95, week: 97 })
  await start($)
  expect(seen.statuses.at(-1)).toContain('5h 95%, 2h 10m')
  expect(seen.statuses.at(-1)).toContain('Week 97%  ·')
  const { text } = await meter($, 'debug')
  expect(text).toContain('Limit marks: off')
})

test('near-limit marks show neutral labels at 94% and 96% when enabled', { options: { limitMarks: true } }, async ($, on) => {
  const { seen } = engineAt(on, 40, { five: 95, week: 97 })
  await start($)
  expect(seen.statuses.at(-1)).toContain('5h 95%, near 5h limit')
  expect(seen.statuses.at(-1)).toContain('Week 97%, near weekly limit')
  const { text } = await meter($, 'debug')
  expect(text).toContain('Limit marks: on')
})

test('near-limit marks stay off when explicitly disabled', { options: { limitMarks: false } }, async ($, on) => {
  const { seen } = engineAt(on, 40, { five: 95, week: 97 })
  await start($)
  expect(seen.statuses.at(-1)).toContain('5h 95%, 2h 10m')
  expect(seen.statuses.at(-1)).toContain('Week 97%  ·')
})

test('the band stays away while nothing needs attention', async ($, on) => {
  engineAt(on, 40)
  await start($)
  await complete($)
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...BAND, surface })
    expect(await ui.find({ key: 'keepwarm' })).toBeUndefined()
    expect(await ui.find({ key: 'handoff' })).toBeUndefined()
    expect(await ui.find({ type: 'Text', text: /Cache|Context|limit/ })).toBeUndefined()
    await ui.unmount()
  }
})

test('a big chat that is cooling gets one row with keep warm, and the button works', async ($, on) => {
  const { seen, clock } = engineAt(on, 76)
  await start($)
  await complete($)
  await clock.advance(56 * MIN)
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...BAND, surface })
    expect(await ui.find({ type: 'Text', text: /Cache cools in/ })).toBeDefined()
    expect((await ui.find({ key: 'keepwarm' }))?.props.label).toBe('keep warm')
    await ui.unmount()
  }
  const ui = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await ui.press({ key: 'keepwarm' })
  await ui.unmount()
  expect(seen.statuses.at(-1)).toContain('Cache ◆ kept to')
  expect(seen.asks).toEqual([])
})

test('a full context puts a note and the handoff button on the band', async ($, on) => {
  engineAt(on, 86)
  await start($)
  await complete($)
  const ui = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /Context 86% full/ })).toBeDefined()
  expect((await ui.find({ key: 'handoff' }))?.props.label).toBe('handoff')
  await ui.unmount()
})

test('the line under a reply shows only when something changed', async ($, on) => {
  engineAt(on, 27)
  await start($)
  const first = await complete($)
  expect(first.text).toBe('Context ███░░░░░░░ 27% (54k of 200k) · this reply: in 44k, out 800, 90% cached, $0.05')
  const second = await complete($)
  expect(second.text).toBe('')
  const agent = await complete($, 'agent-1')
  expect(agent.text).toBe('')
})

test('the line under replies can show every time', { options: { replyLine: 'always' } }, async ($, on) => {
  engineAt(on, 27)
  await start($)
  await complete($)
  const second = await complete($)
  expect(second.text).toContain('this reply: in 44k')
})

test('the line under replies can be turned off', { options: { replyLine: 'off' } }, async ($, on) => {
  engineAt(on, 27)
  await start($)
  const shown = await complete($)
  expect(shown.text).toBe('')
})

test('/meter on its own is a few short lines', async ($, on) => {
  engineAt(on, 27)
  await start($)
  await complete($)
  const { text } = await meter($)
  expect(text).toBe(
    [
      'Context ███░░░░░░░ 27% · 54k of 200k',
      'Cache warm, 1h left',
      '5h limit 30%, 2h 10m left · Week 12%',
      'Messages 90k · System prompt 3k',
      'Tokens: in 1k · out 800 · cache 40k read, 3k write (90% cached)',
      'Session $1.50',
    ].join('\n'),
  )
})

test('/meter full reports the window, the cache, the tokens and the version', async ($, on) => {
  engineAt(on, 50)
  await start($)
  await complete($)
  await complete($, 'agent-1')
  const { text } = await meter($, 'full')
  expect(text).toContain("What's in it:\n  Messages: 90k\n  System prompt: 3k")
  expect(text).not.toContain('Free space')
  expect(text).toContain('Cache:\n  Cache warm, 1h left')
  expect(text).toContain('This session (2 replies):')
  expect(text).toContain('Cache read 80k · Cache write 6k · 90% from cache')
  expect(text).toContain('Today (2 replies):')
  expect(text).toContain('context-meter 1.0.0')
})

test('/meter debug says what the meter sees', async ($, on) => {
  engineAt(on, 27)
  await start($)
  const { text } = await meter($, 'debug')
  expect(text).toContain('Screens attached: desktop')
  expect(text).toContain('Status line set to: Context ███░░░░░░░ 27%')
  expect(text).toContain('Last problem: none')
})

test('the panel shows this chat and every chat, on every surface', async ($, on) => {
  engineAt(on, 50)
  await start($)
  await complete($)
  for (const surface of ['terminal', 'desktop', 'vscode', 'mobile'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    expect([surface, (await ui.find({ type: 'Text', text: /50% full/ }))?.text]).toEqual([surface, '50% full'])
    expect([surface, (await ui.find({ type: 'Text', text: /What's in it/ }))?.text]).toEqual([surface, "What's in it"])
    expect([surface, (await ui.find({ type: 'Text', text: /^Last reply$/ }))?.text]).toEqual([surface, 'Last reply'])
    expect(await ui.find({ type: 'Text', text: /Cache warm, 1h left/ })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: /^All chats · 1$/ })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: /5h limit 30%/ })).toBeDefined()
    await ui.unmount()
  }
})

test('the panel toggles its details and keeps warm from its own button', async ($, on) => {
  const { seen } = engineAt(on, 27)
  await start($)
  await complete($)
  for (const surface of ['terminal', 'desktop'] as const) {
    const pane = await $.ui.mount({ ...PANE, surface })
    await pane.press({ key: 'pane-details' })
    expect((await pane.find({ key: 'pane-details' }))?.props.label).toBe('▾ Hide details')
    await pane.press({ key: 'pane-details' })
    await pane.unmount()
  }
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await pane.press({ key: 'pane-keepwarm' })
  expect((await pane.find({ key: 'pane-keepwarm' }))?.props.label).toBe('stop warm')
  await pane.unmount()
  expect(seen.statuses.at(-1)).toContain('Cache ◆ kept to')
})

test('the panel opens only when asked', async ($, on) => {
  const { seen } = engineAt(on, 27)
  await start($)
  await complete($)
  await meter($)
  await meter($, 'full')
  expect(seen.opens).toEqual([])
  const { text } = await meter($, 'panel')
  expect(seen.opens).toEqual(['pane'])
  expect(text).toContain('panel opened')
})

test('/board is text where there is no screen', async ($, on) => {
  engineAt(on, 27, { surface: null })
  await start($)
  const { text } = await ($ as any).command.run({ command: 'board', args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 80 } })
  expect(text).toContain('Chats on this machine:')
  expect(text).toContain('(this one)')
})

test('/keepwarm shows on the row and turns off again', async ($, on) => {
  const { seen } = engineAt(on, 27)
  await start($)
  await ($ as any).command.run({ command: 'keepwarm', args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 80 } })
  expect(seen.statuses.at(-1)).toContain('Cache ◆ kept to')
  await ($ as any).command.run({ command: 'keepwarm', args: 'off', origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 80 } })
  expect(seen.statuses.at(-1)).toContain('Cache ○ none yet')
})

test("today's totals carry over to the next session", async ($, on) => {
  engineAt(on, 50)
  await start($)
  await complete($)
  await start($)
  await complete($)
  const { text } = await meter($, 'full')
  expect(text).toContain('Today (2 replies):')
})

test('a new session opens with the full report, once', async ($, on) => {
  const { seen } = engineAt(on, 27)
  await start($)
  await start($)
  expect(seen.notices).toHaveLength(1)
  expect(seen.notices[0]).toContain("What's in it:\n  Messages: 90k")
  expect(seen.notices[0]).toContain('Today (0 replies):')
})

test('the report at start can be turned off', { options: { reportAtStart: false } }, async ($, on) => {
  const { seen } = engineAt(on, 27)
  await start($)
  expect(seen.notices).toEqual([])
})
