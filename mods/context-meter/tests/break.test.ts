import { expect, mock, test } from 'claude-code/testing'

// Independent checker's tests for Context Meter 1.0 (review 2026-11-28).
// Each test tries to break the mod the way its owner would use it.

const NOW = Date.parse('2026-10-22T17:50:00Z')
const MIN = 60000
const REPLY = { input_tokens: 1200, output_tokens: 800, cache_read_input_tokens: 40000, cache_creation_input_tokens: 3000, model: 'claude-test' }
const BAND = { plugin: 'context-meter', component: 'AbovePrompt', props: { hasSurvey: false, bodyColumns: 120 } } as any
const PANE = { plugin: 'context-meter', component: 'Pane', requestId: 'context-meter', props: { title: 'Context meter', isFocused: false, bodyColumns: 40, placement: 'dock', scroll: { offset: 0, bodyRows: 60 }, view: {} } } as any
const CMD = { origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 80 } }

function engineAt(on: any, percent: number, o: any = {}) {
  const seen: any = { statuses: [] as string[], toasts: [] as string[], asks: [] as string[], submits: [] as any[], runs: [] as string[], writes: [] as string[] }
  const usageValue: any = o.usage ?? {
    startedAt: 0,
    context: { tokens: percent * 2000, window: 200000, percent, breakdown: { categories: [{ name: 'Messages', tokens: 90000, color: 'claude', isDeferred: false, kind: 'used' }] } },
    rateLimits: [
      { kind: 'five_hour', percentUsed: o.five ?? 30, resetsAt: '2026-10-22T20:00:00Z' },
      { kind: 'seven_day', percentUsed: o.week ?? 12, resetsAt: '2026-10-26T20:00:00Z' },
    ],
    cost: { usd: o.cost ?? 1.5 },
  }
  if (o.noLimits) usageValue.rateLimits = []
  on('session.usage', () => ({ value: usageValue }))
  const clock = mock.clock(on, { now: NOW })
  if (o.storeThrows) {
    for (const n of ['store.get', 'store.set', 'store.keys', 'store.delete']) on(n, () => { throw new Error('store down') })
  } else mock.store(on, o.store)
  mock.env(on, { USERPROFILE: 'C:/Users/test' })
  on('session.id', () => ({ value: 'abcdef1234567890' }))
  on('session.cwd', () => ({ value: 'C:/Work' }))
  on('session.model', () => ({ value: 'claude-opus-5-5' }))
  on('session.surfaces', () => ({ value: ['desktop'] }))
  on('session.surface', () => ({ value: 'desktop' }))
  on('fs.exists', () => ({ value: false }))
  on('fs.write', (_: any, e: any) => { seen.writes.push(e.path); return { value: undefined } })
  on('agent.list', () => ({ value: [] }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('ui.toast', (_: any, e: any) => { seen.toasts.push(String(e.text)); return { value: undefined } })
  on('ui.status', (_: any, e: any) => { seen.statuses.push(String(e.text)); return { value: undefined } })
  on('session.start', (_: any, e: any) => ({ cwd: e.cwd }))
  on('session.end', (_: any, e: any) => ({ sessionId: e.sessionId }))
  on('command.register', (_: any, e: any) => ({ value: { command: e.name } }))
  on('command.list', () => ({ value: [{ name: 'session-handoff' }] }))
  on('command.run', (_: any, e: any) => { seen.runs.push(e.command); return { text: '' } })
  on('prompt.fill', () => ({ value: { isFilled: true } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('turn.start', (_: any, e: any) => ({ turnId: e.turnId }))
  on('turn.complete', () => ({ text: '' }))
  on('prompt.submit', (_: any, e: any) => { seen.submits.push(e); return { text: e.text } })
  on('session.append', (_: any, e: any, next: any) => next(e))
  if (o.fork) on('model.fork', () => ({ value: o.fork() }))
  return { seen, clock, usageValue }
}
const start = ($: any) => $.session.start({ cwd: 'C:/Work', surface: 'desktop', isInteractive: true })
const complete = ($: any, extra: any = {}) => $.turn.complete({ answer: 'ok', durationMs: 1000, isAborted: false, turnId: 't', reason: 'answer', usage: REPLY, ...extra })
const cmd = ($: any, command: string, args = '') => $.command.run({ command, args, ...CMD })
const PARTS = [/^Context [█░]{10} \d+%$/, /^Cache /, /^5h /, /^Week /, /^Session \$/]
function five(row: string, label: string) {
  const parts = row.split('  ·  ')
  expect([label, parts.length >= 5]).toEqual([label, true])
  PARTS.forEach((re, i) => expect([label, i, re.test(parts[i])]).toEqual([label, i, true]))
  return parts
}

test('B1 the row keeps five parts in every state', async ($, on) => {
  const { seen, clock } = engineAt(on, 76, { cost: 0 })
  await start($)
  expect(five(seen.statuses.at(-1), 'before any reply')[4]).toBe('Session $0')
  await complete($)
  five(seen.statuses.at(-1), 'after reply')
  await ($ as any).turn.start({ text: 'go', turnId: 't2' })
  expect(five(seen.statuses.at(-1), 'working')[1]).toBe('Cache ● in use')
  await complete($, { turnId: 't2' })
  await cmd($, 'keepwarm')
  expect(five(seen.statuses.at(-1), 'kept')[1]).toMatch(/^Cache ◆ kept to /)
  await cmd($, 'keepwarm', 'off')
  expect(five(seen.statuses.at(-1), 'after off')[1]).toMatch(/^Cache ● /)
  await clock.advance(70 * MIN)
  expect(five(seen.statuses.at(-1), 'cold')[1]).toMatch(/^Cache ○ cold, rewrite 152k \(\$1\.22\)$/)
  await ($ as any).session.end({ reason: 'clear', sessionId: 'abcdef1234567890', resume: {} })
  await clock.advance(31000)
  expect(five(seen.statuses.at(-1), 'after clear')[1]).toBe('Cache ○ none yet')
})

test('B2 no limits and a reply with no usage still give five parts', async ($, on) => {
  const { seen } = engineAt(on, 20, { noLimits: true })
  await start($)
  await $.turn.complete({ answer: 'ok', durationMs: 1, isAborted: false, turnId: 't', reason: 'answer' })
  const parts = five(seen.statuses.at(-1), 'no usage')
  expect(parts[2]).toBe('5h –')
  expect(parts[3]).toBe('Week –')
})

test('B3 nothing ever asks and a cold send passes through untouched', async ($, on) => {
  const { seen, clock } = engineAt(on, 76)
  await start($)
  await complete($)
  await clock.advance(70 * MIN)
  const sent = await ($ as any).prompt.submit({ text: 'still there?', origin: { kind: 'composer' } })
  expect(Object.keys(sent)).toEqual(['text'])
  expect(sent.text).toBe('still there?')
  expect(seen.asks).toEqual([])
})

test('B4 the band: context 70 to 79 with nothing else wrong draws no band', async ($, on) => {
  engineAt(on, 75)
  await start($)
  await complete($)
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  const buttons = await ui.findAll({ type: 'Button' })
  expect(buttons.length).toBe(0)
  await ui.unmount()
})

test('B5 band buttons come and go on the right conditions', async ($, on) => {
  const { clock } = engineAt(on, 76)
  await start($)
  const has = async (key: string) => {
    const ui = await $.ui.mount({ ...BAND, surface: 'desktop' })
    const f = await ui.find({ key })
    await ui.unmount()
    return f?.props.label
  }
  await complete($)
  expect(await has('keepwarm')).toBeUndefined()
  await clock.advance(56 * MIN)
  expect(await has('keepwarm')).toBe('keep warm')
  expect(await has('handoff')).toBe('handoff')
  expect(await has('continue')).toBeUndefined()
  await clock.advance(10 * MIN)
  expect(await has('keepwarm')).toBeUndefined()
  expect(await has('handoff')).toBe('handoff')
  await cmd($, 'keepwarm')
  expect(await has('keepwarm')).toBe('stop warm')
})

test('B6 band: no handoff button for a small chat, even cold', async ($, on) => {
  const { clock } = engineAt(on, 20)
  await start($)
  await complete($)
  await clock.advance(70 * MIN)
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await ui.find({ key: 'handoff' })).toBeUndefined()
  await ui.unmount()
})

test('B7 the band is one row of its own', async ($, on) => {
  const { clock } = engineAt(on, 90, { five: 95, week: 97 })
  await start($)
  await complete($)
  await clock.advance(70 * MIN)
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...BAND, surface })
    const json = JSON.stringify(await ui.drawn())
    expect((json.match(/space-between/g) || []).length).toBe(1)
    await ui.unmount()
  }
})

test('B8 handoff: button runs it, capture shows continue, continue clears and sends', async ($, on) => {
  const { seen } = engineAt(on, 86)
  await start($)
  await complete($)
  let ui = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await ui.press({ key: 'handoff' })
  await ui.unmount()
  expect(seen.runs).toContain('session-handoff')
  await complete($, { answer: 'Sure.\n# Session Handoff\n' + 'x'.repeat(300) })
  expect(seen.writes.length).toBe(1)
  ui = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect((await ui.find({ key: 'continue' }))?.props.label).toBe('clear and continue')
  await ui.press({ key: 'continue' })
  await ui.unmount()
  expect(seen.runs).toContain('clear')
  expect(seen.submits.length).toBe(1)
  expect(seen.submits[0].text.startsWith('Handoff from my previous session')).toBe(true)
  expect(seen.submits[0].text).toContain('# Session Handoff')
  expect(seen.submits[0].text).not.toContain('Sure.')
  ui = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await ui.find({ key: 'continue' })).toBeUndefined()
  await ui.unmount()
})

test('B9 the rewrite cost is the same in the row, the band and /meter', async ($, on) => {
  const { seen, clock } = engineAt(on, 76)
  await start($)
  await complete($)
  await clock.advance(56 * MIN)
  const ui = await $.ui.mount({ ...BAND, surface: 'desktop' })
  const cooling = (await ui.find({ type: 'Text', text: /Cache cools in/ }))?.text
  await ui.unmount()
  await clock.advance(10 * MIN)
  const ui2 = await $.ui.mount({ ...BAND, surface: 'desktop' })
  const cold = (await ui2.find({ type: 'Text', text: /Cache cold/ }))?.text
  await ui2.unmount()
  const row = seen.statuses.at(-1)
  const { text } = await cmd($, 'meter')
  for (const s of [row, cooling, cold, text]) expect(String(s)).toContain('152k ($1.22)')
})

// As approved: the line under a reply carries that reply's own cost, and the cold
// text carries what the rewrite would cost. The session total lives on the row,
// /meter, the panel and the board, and is not repeated in the other two.
test('B10 costs show where they were approved: reply cost, rewrite cost, session cost', async ($, on) => {
  const { seen, clock } = engineAt(on, 76, { cost: 4.2 })
  await start($)
  const first = await complete($)
  expect(['under-reply has the reply cost', /cached, \$0\.05$/.test(String(first.text))]).toEqual(['under-reply has the reply cost', true])
  expect(['under-reply repeats the session total', String(first.text).includes('$4.20')]).toEqual(['under-reply repeats the session total', false])
  expect(['row', String(seen.statuses.at(-1)).includes('Session $4.20')]).toEqual(['row', true])
  await clock.advance(70 * MIN)
  const ui = await $.ui.mount({ ...BAND, surface: 'desktop' })
  const cold = (await ui.find({ type: 'Text', text: /Cache cold/ }))?.text
  await ui.unmount()
  expect(['band cold text has the rewrite cost', String(cold).includes('152k ($1.22)')]).toEqual(['band cold text has the rewrite cost', true])
  expect(['band cold text repeats the session total', String(cold).includes('$4.20')]).toEqual(['band cold text repeats the session total', false])
  const meterText = (await cmd($, 'meter')).text
  expect(['/meter', meterText.includes('$4.20')]).toEqual(['/meter', true])
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await pane.find({ type: 'Text', text: /\$4\.20/ })).toBeDefined()
  await pane.unmount()
  const board = (await cmd($, 'board')).text ?? ''
  const pane2 = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(String(board) + JSON.stringify(await pane2.drawn())).toContain('$4.20')
  await pane2.unmount()
})

test('B11 odd usage: no percent, no cost, no context, empty limits', async ($, on) => {
  const u1: any = { startedAt: 0, context: { tokens: 50000, window: 200000 }, rateLimits: [] }
  const { seen } = engineAt(on, 0, { usage: u1 })
  await start($)
  expect(five(seen.statuses.at(-1), 'no percent')[0]).toContain('25%')
  Object.keys(u1).forEach((k) => delete u1[k])
  await complete($)
  five(seen.statuses.at(-1), 'no context at all')
  const { text } = await cmd($, 'meter', 'full')
  expect(text).not.toContain('NaN')
  expect(text).not.toContain('undefined')
})

test('B12 a store that throws does not break the row, replies or commands', async ($, on) => {
  const { seen } = engineAt(on, 40, { storeThrows: true })
  await start($)
  await complete($)
  five(seen.statuses.at(-1), 'store down')
  await cmd($, 'keepwarm')
  await cmd($, 'meter', 'ttl 5')
  const { text } = await cmd($, 'board')
  expect(String(text ?? '')).toBeDefined()
})

test('B13 aborted turn and subagent turn', async ($, on) => {
  const { seen } = engineAt(on, 27)
  await start($)
  const aborted = await complete($, { isAborted: true, reason: 'aborted' })
  expect(aborted.text).toBe('')
  const agent = await complete($, { agentId: 'a1' })
  expect(agent.text).toBe('')
  five(seen.statuses.at(-1), 'after agent')
})

test('B14 a tally saved by 0.8.1 (no usd) does not poison the totals', async ($, on) => {
  const old = { input: 100, output: 50, cacheRead: 10, cacheWrite: 5, replies: 3 }
  engineAt(on, 27, { store: { 'day:2026-10-22': old } })
  await start($)
  await complete($)
  const { text } = await cmd($, 'meter', 'full')
  expect(text).toContain('Today (4 replies)')
  expect(text).not.toContain('NaN')
})

test('B15 malformed and stale heartbeats, long labels, narrow panel', async ($, on) => {
  const long = 'L'.repeat(400)
  const store: any = {
    'hb:a': null,
    'hb:b': 'text',
    'hb:c': {},
    'hb:d': { id: 'd', label: undefined, state: 123, ctx: 'abc', window: 'x', updatedAt: NOW, lastActivity: 'zz', ttlMin: 'q', costUsd: 'n' },
    'hb:e': { id: 'e', label: long, state: 'waiting', waitingFor: long, ctx: 200000, window: 200000, ttlMin: 60, lastActivity: NOW - 61 * MIN, updatedAt: NOW, costUsd: 3 },
    'hb:f': { id: 'f', label: 'old', state: 'waiting', updatedAt: NOW - 2 * 60 * MIN },
  }
  const { seen } = engineAt(on, 50, { store })
  await start($)
  await complete($)
  five(seen.statuses.at(-1), 'odd heartbeats')
  for (const surface of ['terminal', 'desktop', 'vscode', 'mobile'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface, props: { ...PANE.props, bodyColumns: 24 } })
    const all = await ui.findAll({ type: 'Text' })
    expect(all.length).toBeGreaterThan(5)
    const widest = Math.max(...all.map((t: any) => String(t.text ?? '').length))
    expect([surface, widest, all.filter((t: any) => String(t.text ?? '').length > 80).map((t: any) => String(t.text).slice(0, 50))]).toEqual([surface, widest, []])
    await ui.unmount()
  }
  const { text } = await cmd($, 'board')
  expect(String(text ?? 'ok')).not.toContain('NaN')
})

test('B16 keep warm: a failed ping (api error) does not count as warm', async ($, on) => {
  const { seen, clock } = engineAt(on, 76, {
    fork: () => ({ isAnswered: false, reason: 'api-error', status: 500, usage: { input_tokens: 0, output_tokens: 0, cache_read_input_tokens: 0, cache_creation_input_tokens: 0 } }),
  })
  await start($)
  await complete($)
  await cmd($, 'keepwarm')
  await clock.advance(55 * MIN)
  expect(seen.toasts.join('\n')).toMatch(/Keep warm off/)
})

test('B17 keep warm: a ping that reads the cache keeps it warm and is counted', async ($, on) => {
  const { seen, clock } = engineAt(on, 76, {
    fork: () => ({ isAnswered: true, text: 'ok', usage: { input_tokens: 10, output_tokens: 2, cache_read_input_tokens: 150000, cache_creation_input_tokens: 0 } }),
  })
  await start($)
  await complete($)
  await cmd($, 'keepwarm')
  await clock.advance(55 * MIN)
  expect(seen.statuses.at(-1)).toMatch(/Cache ◆ kept to/)
  const { text } = await cmd($, 'meter', 'full')
  expect(text).toMatch(/1 ping/)
})

test('B18 /keepwarm with bad or huge hours stays sane', async ($, on) => {
  const { seen } = engineAt(on, 27)
  await start($)
  await cmd($, 'keepwarm', 'abc')
  expect(seen.toasts.at(-1)).toContain('Keeping this cache warm')
  await cmd($, 'keepwarm', '9999')
  expect(seen.toasts.at(-1)).toContain('Keeping this cache warm')
})

test('B19 wording: no Cache Keeper, /cache, or private leftovers in what the user sees', async ($, on) => {
  const { seen } = engineAt(on, 86, { five: 95, week: 97 })
  await start($)
  await complete($)
  const texts = [(await cmd($, 'meter')).text, (await cmd($, 'meter', 'full')).text, (await cmd($, 'meter', 'debug')).text, (await cmd($, 'board')).text, (await cmd($, 'keepwarm')).text, (await cmd($, 'handoff')).text, ...seen.toasts, ...seen.statuses]
  for (const t of texts) expect(String(t ?? '')).not.toMatch(/Cache Keeper|\/cache\b|colour|favour|helpers pause|all work stops/i)
})

test('B20 after /clear the row refreshes within 2 seconds and the one-shot timer does not repeat', async ($, on) => {
  const { seen, clock } = engineAt(on, 76)
  await start($)
  await complete($)
  await ($ as any).session.end({ reason: 'clear', sessionId: 'abcdef1234567890', resume: {} })
  await clock.advance(2000)
  expect(five(seen.statuses.at(-1), 'after clear, 2s')[1]).toBe('Cache ○ none yet')
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await pane.find({ type: 'Text', text: /5h limit/ })).toBeDefined()
  await pane.unmount()
})

test('B21 a new chat that reports 0% with no tokens still gets the estimate from what is in its window', async ($, on) => {
  const usage = { startedAt: 0, context: { tokens: 0, window: 200000, percent: 0, breakdown: { categories: [{ name: 'System tools', tokens: 40000, color: 'inactive', isDeferred: false, kind: 'used' }, { name: 'Free space', tokens: 160000, color: 'inactive', isDeferred: false, kind: 'free' }] } }, rateLimits: [], cost: { usd: 0 } }
  const { seen, usageValue, clock } = engineAt(on, 0, { usage })
  await start($)
  expect(five(seen.statuses.at(-1), 'estimate')[0]).toBe('Context ██░░░░░░░░ 20%')
  // a real reading replaces the estimate on the next look
  usageValue.context = { tokens: 100000, window: 200000, percent: 50 }
  await clock.advance(31000)
  expect(five(seen.statuses.at(-1), 'real reading')[0]).toBe('Context █████░░░░░ 50%')
})

test('B22 limits: a stamp from the future cannot outrank a live reading, and a wrong-shaped record cannot break the row', async ($, on) => {
  const bad = { fiveHour: 99, fiveHourResetsAt: NOW + 60 * MIN, week: 'x', weekResetsAt: 'y', at: NOW + 10 * 24 * 60 * MIN }
  const { seen, clock } = engineAt(on, 40, { five: 30, week: 12, store: { limits: bad } })
  await start($)
  await clock.advance(31000)
  expect(five(seen.statuses.at(-1), 'future stamp')[2]).toMatch(/^5h 30%/)
})

test('B23 a limits record of the wrong type does not break the row', async ($, on) => {
  const { seen } = engineAt(on, 40, { noLimits: true, store: { limits: 'junk' } })
  await start($)
  const parts = five(seen.statuses.at(-1), 'junk record')
  expect(parts[2]).toBe('5h –')
})
