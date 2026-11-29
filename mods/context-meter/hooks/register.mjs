// Context Meter 1.0: one mod for the context window, the prompt cache, the plan
// limits and what the chat has cost.
//
// It joins two mods. From Context Meter: the fill bar, what fills the window,
// tokens by kind, the line under replies, the side panel. From Cache Keeper by
// Nate Herk (MIT): the cache's state and countdown, what a rewrite would cost,
// keep warm, the all-chats board and the handoff.
//
// It only shows. It never asks before a send and never holds a message back.

import { atom, read, update } from 'claude-code'

import { rewriteCost, requestCost, totalInput, cachedShare, priceFor } from './pricing.mjs'
import { usd, clock, clip, basename, pad } from './fmt.mjs'
import { makeMasker } from './privacy.mjs'

const VERSION = '1.0.0'
const MIN = 60000
const TICK = 30000
const FAST_TICK = 10000
const PANE = 'context-meter'
const WARN_AT = 60
const DANGER_AT = 80
// Optional near-limit marks: shown on the row when "limitMarks" is turned on.
const FIVE_HOUR_MARK = 94
const WEEK_MARK = 96
const EMPTY = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, replies: 0, usd: 0 }

// A counter the band and the panel read while drawing: each change to what
// they show bumps it, and the engine redraws exactly those two.
const rev = atom({ plugin: 'context-meter', key: 'rev' }, 0)

// This session
const S = {
  id: '',
  cwd: '',
  label: '',
  model: '',
  // context
  hasReading: false,
  percent: 0,
  ctx: 0,
  window: 0,
  categories: [],
  // limits and cost
  fiveHour: null,
  fiveHourResetsAt: 0,
  week: null,
  weekResetsAt: 0,
  limitsAt: 0, // when the limits above were read, by this chat or another
  costUsd: 0,
  // tokens by kind
  session: { ...EMPTY },
  last: null,
  today: { ...EMPTY },
  // cache
  lastActivity: 0, // last main-loop request or keep-warm ping that touched the cache
  lastRequestCtx: 0, // input tokens of the last main-loop request
  ttlMin: 60,
  ttlSource: 'default',
  coldRestarts: [],
  turnRewrote: 0, // tokens this turn wrote because the cache was cold
  keepWarm: false,
  keepWarmUntil: 0,
  pings: 0,
  pingUsd: 0,
  // activity
  working: false,
  turnId: '',
  waitingSince: 0,
  waitingFor: '',
  tool: '',
  lastTurnEnd: 0,
  agentsRunning: 0,
  // drawing
  shownPercent: -100, // the fill when the line under a reply last showed
  reported: false,
  detailsOpen: false,
  lastError: null,
  statusText: null,
}

const settings = { bigTokens: 150000, ttlMin: 0, alerts: true, keepWarmHours: 4 }
const names = { meter: 'meter', keepwarm: 'keepwarm', board: 'board', handoff: 'handoff' }
const opts = { replyLine: 'changes', reportAtStart: true, limitMarks: false, handoffFolder: '' }

let now = 0
let home = ''
let lastHeartbeat = 0
let rec = { on: false, strict: false }
let mask = (s) => s
let fleet = [] // heartbeats of every session, this one included
const alerted = new Map()
let justCompacted = false
let handoffPending = false

// The handoff flow. When /session-handoff runs (the band's button, /handoff, a
// typed command, or Claude calling the skill), the answer of the turn it starts
// is captured and saved to a file. "clear and continue" then runs /clear and
// sends the handoff as the fresh chat's first prompt. Nothing here asks.
const HANDOFF_SKILL = /(^|:)session-handoff$/
const H = { armed: false, notTurn: '', text: '', path: '', continuing: false }

// ---------- small helpers ----------

function bar(percent, width) {
  const filled = Math.round((Math.max(0, Math.min(Number(percent) || 0, 100)) / 100) * width)
  return '█'.repeat(filled) + '░'.repeat(width - filled)
}

function level(percent) {
  if (percent >= DANGER_AT) return 'error'
  if (percent >= WARN_AT) return 'warning'
  return 'success'
}

function kilo(n) {
  const v = Number(n) || 0
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`
  return v >= 1000 ? `${Math.round(v / 1000)}k` : String(Math.round(v))
}

// "42m", "2h 10m"; with fine, the last five minutes count in ten-second steps
function span(ms, fine) {
  const seconds = Math.max(0, Math.round((Number(ms) || 0) / 1000))
  if (fine && seconds < 300) {
    const s = Math.round(seconds / 10) * 10
    const m = Math.floor(s / 60)
    return m ? `${m}m ${String(s % 60).padStart(2, '0')}s` : `${s}s`
  }
  const m = Math.round(seconds / 60)
  if (m < 60) return `${m}m`
  return m % 60 === 0 ? `${m / 60}h` : `${Math.floor(m / 60)}h ${m % 60}m`
}

function money(v) {
  return rec.strict ? '$•••' : usd(v)
}

function plural(n, word) {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

function fromUsage(u, cost) {
  return {
    input: u.input_tokens || 0,
    output: u.output_tokens || 0,
    cacheRead: u.cache_read_input_tokens || 0,
    cacheWrite: u.cache_creation_input_tokens || 0,
    replies: 1,
    usd: cost || 0,
  }
}

function add(a, b) {
  return {
    input: a.input + b.input,
    output: a.output + b.output,
    cacheRead: a.cacheRead + b.cacheRead,
    cacheWrite: a.cacheWrite + b.cacheWrite,
    replies: a.replies + b.replies,
    usd: (a.usd || 0) + (b.usd || 0),
  }
}

// The share of input tokens the prompt cache served
function cacheHit(t) {
  const read = t.input + t.cacheRead + t.cacheWrite
  return read === 0 ? 0 : Math.round((t.cacheRead / read) * 100)
}

function tallyLines(t) {
  return [
    `Input ${kilo(t.input)} · Output ${kilo(t.output)} · ${money(t.usd)}`,
    `Cache read ${kilo(t.cacheRead)} · Cache write ${kilo(t.cacheWrite)} · ${cacheHit(t)}% from cache`,
  ]
}

function dayKey(ms) {
  const d = new Date(ms)
  return `day:${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function ttlMin() {
  return settings.ttlMin || S.ttlMin
}

function msLeft(lastActivity, ttl) {
  if (!lastActivity) return null
  return ttl * MIN - (now - lastActivity)
}

function cacheState(hb) {
  const left = msLeft(hb.lastActivity, hb.ttlMin)
  if (left === null) return { kind: 'unknown', left: 0 }
  if (hb.keepWarm) return { kind: 'kept', left }
  if (left <= 0) return { kind: 'cold', left }
  if (left <= 5 * MIN) return { kind: 'cooling', left }
  return { kind: 'warm', left }
}

function isBig() {
  return S.ctx >= settings.bigTokens
}

function rewriteText() {
  return `${kilo(S.ctx)} (${money(rewriteCost(S.ctx, S.model, ttlMin()))})`
}

// ---------- reading the session ----------

function applyUsage(u) {
  if (!u) return
  const c = u.context
  if (c) {
    if (c.tokens) S.ctx = c.tokens
    if (c.window) S.window = c.window
    // 0% with no tokens is a chat that has not had its first request, not a reading
    if (typeof c.percent === 'number' && (c.percent > 0 || c.tokens)) {
      S.percent = Math.round(c.percent)
      S.hasReading = true
    } else if (c.tokens && c.window) {
      S.percent = Math.round((100 * c.tokens) / c.window)
      S.hasReading = true
    }
  }
  if (u.cost && typeof u.cost.usd === 'number') S.costUsd = u.cost.usd
  if (Array.isArray(u.rateLimits) && u.rateLimits.length) {
    const five = u.rateLimits.find((l) => l.kind === 'five_hour')
    const week = u.rateLimits.find((l) => l.kind === 'seven_day')
    if (five) {
      S.fiveHour = Math.round(five.percentUsed || 0)
      S.fiveHourResetsAt = Date.parse(five.resetsAt || '') || 0
    }
    if (week) {
      S.week = Math.round(week.percentUsed || 0)
      S.weekResetsAt = Date.parse(week.resetsAt || '') || 0
    }
    if (five || week) S.limitsAt = now
  }
}

// The plan limits belong to the account, not to one chat. Each chat saves its
// latest reading and takes a newer one from another chat, so a brand-new chat
// shows them before its own first reply.
async function shareLimits($) {
  try {
    const saved = await $.store.get('limits')
    const savedAt = saved && typeof saved === 'object' ? Number(saved.at) || 0 : 0
    // a stamp from the future is a bad record: never let it outrank a live reading
    if (savedAt > S.limitsAt && savedAt <= now + MIN) {
      if (typeof saved.fiveHour === 'number') {
        S.fiveHour = saved.fiveHour
        S.fiveHourResetsAt = Number(saved.fiveHourResetsAt) || 0
      }
      if (typeof saved.week === 'number') {
        S.week = saved.week
        S.weekResetsAt = Number(saved.weekResetsAt) || 0
      }
      S.limitsAt = savedAt
    } else if (S.limitsAt > savedAt) {
      await $.store.set('limits', { fiveHour: S.fiveHour, fiveHourResetsAt: S.fiveHourResetsAt, week: S.week, weekResetsAt: S.weekResetsAt, at: S.limitsAt })
    }
  } catch {
    // store unavailable: this chat shows its own readings only
  }
}

// A reading whose window has already reset says nothing about the new window
function fiveHourNow() {
  return S.fiveHour !== null && S.fiveHourResetsAt && S.fiveHourResetsAt <= now ? null : S.fiveHour
}

function weekNow() {
  return S.week !== null && S.weekResetsAt && S.weekResetsAt <= now ? null : S.week
}

// The usage with the window broken down; without the breakdown where that fails
async function refresh($, breakdown) {
  let usage = null
  if (breakdown) {
    try {
      usage = await $.session.usage({ breakdown: 'summary' })
      S.lastError = null
    } catch (err) {
      S.lastError = `breakdown: ${String(err)}`
    }
  }
  if (!usage) usage = await $.session.usage()
  applyUsage(usage)
  const rows = usage && usage.context && usage.context.breakdown && usage.context.breakdown.categories
  if (rows) {
    S.categories = rows
      .filter((row) => row.kind === 'used' && row.tokens > 0)
      .map((row) => ({ name: row.name, tokens: row.tokens }))
      .sort((a, b) => b.tokens - a.tokens)
  }
  // Before a chat's first reply the engine reports no fill yet. What is already
  // in the window (system prompt, tools, skills, memory) is known, so show that.
  if (!S.hasReading && S.categories.length > 0 && S.window) {
    const used = S.categories.reduce((sum, row) => sum + row.tokens, 0)
    S.ctx = used
    S.percent = Math.round((100 * used) / S.window)
    S.hasReading = true
  }
}

async function tryRefresh($, breakdown) {
  try {
    await refresh($, breakdown)
  } catch (err) {
    S.lastError = `refresh: ${String(err)}`
  }
}

// ---------- the row under the prompt: always the same five parts ----------

function cachePart() {
  const st = cacheState(myHeartbeat())
  if (S.keepWarm) return `Cache ◆ kept to ${clock(S.keepWarmUntil)}`
  // while Claude works every request resets the countdown, so it means nothing
  if (S.working) return 'Cache ● in use'
  if (st.kind === 'warm') return `Cache ● ${span(st.left)}`
  if (st.kind === 'cooling') return `Cache ◐ ${span(st.left, true)}`
  if (st.kind === 'cold') return S.ctx ? `Cache ○ cold, rewrite ${rewriteText()}` : 'Cache ○ cold'
  return 'Cache ○ none yet'
}

function fivePart(long) {
  const name = long ? '5h limit' : '5h'
  const five = fiveHourNow()
  if (five === null) return `${name} –`
  if (opts.limitMarks && five >= FIVE_HOUR_MARK) return `${name} ${five}%, near 5h limit`
  const left = S.fiveHourResetsAt ? Math.max(0, S.fiveHourResetsAt - now) : null
  if (left === null) return `${name} ${five}%`
  return `${name} ${five}%, ${span(left)}${long ? ' left' : ''}`
}

function weekPart() {
  const week = weekNow()
  if (week === null) return 'Week –'
  if (opts.limitMarks && week >= WEEK_MARK) return `Week ${week}%, near weekly limit`
  return `Week ${week}%`
}

// A sixth part, only while another chat needs attention
function othersPart() {
  const others = fleet.filter((hb) => !hb.self && !hb.stale)
  const waiting = others.filter((hb) => hb.state === 'waiting').length
  if (waiting) return `${plural(waiting, 'chat')} waiting on you`
  const cooling = others.filter((hb) => !hb.keepWarm && (hb.ctx || 0) >= settings.bigTokens && cacheState(hb).kind === 'cooling').length
  if (cooling) return `${plural(cooling, 'chat')} cooling`
  return ''
}

function statusRow() {
  const parts = [`Context ${bar(S.percent, 10)} ${S.percent}%`, cachePart(), fivePart(false), weekPart(), `Session ${money(S.costUsd)}`]
  const others = othersPart()
  if (others) parts.push(others)
  return parts.join('  ·  ')
}

function refreshUi($) {
  S.statusText = statusRow()
  try {
    Promise.resolve(update($, rev, (n) => (n ?? 0) + 1)).catch(() => {})
  } catch {
    // no state on this host
  }
  try {
    $.ui.invalidate('ui.render')
  } catch {
    // nothing drawn yet
  }
  try {
    $.ui.status(S.statusText)
  } catch {
    // no status line on this surface
  }
}

// ---------- every chat on this machine ----------

function myHeartbeat() {
  const coldUsd = S.coldRestarts.reduce((a, c) => a + c.usd, 0)
  let state = 'idle'
  if (S.waitingSince && now - S.waitingSince > 5000) state = 'waiting'
  else if (S.working) state = 'working'
  return {
    id: S.id,
    label: S.label,
    cwd: S.cwd,
    model: S.model,
    state,
    waitingFor: S.waitingFor,
    tool: S.tool,
    ctx: S.ctx,
    window: S.window,
    ttlMin: ttlMin(),
    lastActivity: S.lastActivity,
    keepWarm: S.keepWarm,
    keepWarmUntil: S.keepWarmUntil,
    pings: S.pings,
    pingUsd: S.pingUsd,
    costUsd: S.costUsd,
    coldCount: S.coldRestarts.length,
    coldUsd,
    agentsRunning: S.agentsRunning,
    lastTurnEnd: S.lastTurnEnd,
    updatedAt: now,
  }
}

async function heartbeat($, force) {
  if (!S.id) return
  if (!force && now - lastHeartbeat < 5000) return
  lastHeartbeat = now
  try {
    const agents = await $.agent.list()
    S.agentsRunning = agents.filter((a) => a.status === 'running').length
  } catch {
    // agent list unavailable: keep the last count
  }
  try {
    await $.store.set('hb:' + S.id, myHeartbeat())
  } catch {
    // store unavailable: the board shows this chat alone
  }
}

async function readFleet($) {
  const list = []
  try {
    const keys = (await $.store.keys()).filter((k) => k.startsWith('hb:'))
    for (const k of keys) {
      const hb = await $.store.get(k)
      if (!hb || typeof hb !== 'object') continue
      if (hb.id === S.id) continue
      // a session that stopped heartbeating an hour ago has ended or crashed
      if (now - (hb.updatedAt || 0) > 60 * MIN) {
        await $.store.delete(k)
        continue
      }
      list.push({ ...hb, stale: now - (hb.updatedAt || 0) > 3 * MIN })
    }
  } catch {
    // store unavailable
  }
  list.push({ ...myHeartbeat(), self: true })
  fleet = list
}

// Commands another session's board sent this one, through the shared store
async function applyRemoteCommands($) {
  if (!S.id) return
  try {
    const c = await $.store.get('cmd:' + S.id)
    if (!c) return
    await $.store.delete('cmd:' + S.id)
    if (c.keepWarm === true) startKeepWarm($, settings.keepWarmHours)
    if (c.keepWarm === false) stopKeepWarm($, 'stopped from the board')
  } catch {
    // store unavailable
  }
}

function startKeepWarm($, hours) {
  S.keepWarm = true
  S.keepWarmUntil = now + hours * 60 * MIN
  $.ui.toast(`Keeping this cache warm until ${clock(S.keepWarmUntil)}. A small ping reads the cache before it expires.`)
}

function stopKeepWarm($, why) {
  if (!S.keepWarm) return
  S.keepWarm = false
  $.ui.toast(`Keep warm off (${why}). ${plural(S.pings, 'ping')}, ${money(S.pingUsd)}.`, { timeoutMs: 8000 })
}

async function keepWarmStep($) {
  if (!S.keepWarm) return
  if (now >= S.keepWarmUntil) return stopKeepWarm($, 'time limit reached')
  if (S.working || !S.lastActivity) return
  const ttl = ttlMin()
  const margin = ttl >= 60 ? 8 * MIN : 90000
  if (now - S.lastActivity < ttl * MIN - margin) return
  let reply = null
  try {
    reply = await $.model.fork({ prompt: 'context-meter keep-alive ping. Reply with only: ok' })
  } catch {
    reply = null
  }
  // A ping the API refused or cut off carries usage too, but it touched nothing
  if (!reply || !reply.usage || (reply.isAnswered === false && reply.reason !== 'empty-reply')) {
    return stopKeepWarm($, 'the ping got no answer, so the cache may already be cold')
  }
  const u = reply.usage
  S.pings += 1
  S.pingUsd += requestCost(u, S.model, ttl)
  // A ping that writes instead of reading did not hit the cache: stop paying for it
  if ((u.cache_creation_input_tokens || 0) > 0.1 * Math.max(1, u.cache_read_input_tokens || 0)) {
    return stopKeepWarm($, `the ping wrote ${kilo(u.cache_creation_input_tokens)} tokens instead of reading the cache`)
  }
  S.lastActivity = now
}

// Notices about other chats. This chat's own state is on the row and the band.
function warnStep($) {
  if (!settings.alerts) return
  for (const hb of fleet) {
    if (hb.self || hb.stale) continue
    const prev = alerted.get('state:' + hb.id)
    alerted.set('state:' + hb.id, hb.state)
    if (hb.state === 'waiting' && prev && prev !== 'waiting') {
      $.ui.toast(`"${mask(hb.label)}" is waiting on you${hb.waitingFor ? ': ' + hb.waitingFor : ''}`, { timeoutMs: 10000 })
    }
    if (hb.keepWarm || (hb.ctx || 0) < settings.bigTokens) continue
    const st = cacheState(hb)
    if (st.kind !== 'cooling') continue
    const key = 'cool:' + hb.lastActivity
    if (alerted.get(hb.id) === key) continue
    alerted.set(hb.id, key)
    $.ui.toast(`"${mask(hb.label)}": ${kilo(hb.ctx)}-token cache goes cold in ${span(st.left)}. Open /${names.board} to keep it warm.`, { timeoutMs: 15000 })
  }
}

async function readRecording($) {
  try {
    const path = (home || '.') + '/.claude/mods-data/recording.json'
    if (!(await $.fs.exists(path))) {
      rec = { on: false, strict: false }
    } else {
      const flag = JSON.parse(await $.fs.read(path))
      rec = { on: !!flag.on, strict: !!flag.on && !!flag.strict }
    }
  } catch {
    rec = { on: false, strict: false }
  }
  mask = rec.on ? makeMasker({ strict: rec.strict }) : (s) => s
}

async function tick($) {
  now = await $.clock.now()
  if (!S.id) {
    try {
      S.id = (await $.session.id()) || ''
    } catch {
      // no id yet
    }
  }
  await readRecording($)
  await applyRemoteCommands($)
  await keepWarmStep($)
  // a chat with no fill yet (new, or just cleared) reads what is already in its window
  await tryRefresh($, !S.hasReading)
  await shareLimits($)
  await heartbeat($, true)
  await readFleet($)
  warnStep($)
  refreshUi($)
}

// Between ticks: the last five minutes of a cache count down in ten-second steps
async function fastTick($) {
  if (S.working || S.keepWarm || !S.lastActivity) return
  now = await $.clock.now()
  if (cacheState(myHeartbeat()).kind === 'cooling') refreshUi($)
}

// ---------- handoff ----------

function armHandoff(insideTurn) {
  H.armed = true
  H.notTurn = insideTurn ? '' : S.working ? S.turnId : ''
}

// The handoff without any preamble Claude put before its heading
function handoffBody(answer) {
  const text = String(answer || '').trim()
  const i = text.indexOf('# Session Handoff')
  return i > 0 ? text.slice(i) : text
}

function fileStamp(ms) {
  const d = new Date(ms)
  const two = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}-${two(d.getHours())}${two(d.getMinutes())}`
}

async function saveHandoff($, text) {
  const project = basename(S.cwd).replace(/[^A-Za-z0-9-]+/g, '-') || 'session'
  const folder = String(opts.handoffFolder || '').trim() || `${home || '.'}/.claude/mods-data/context-meter/handoffs`
  const path = `${folder}/${fileStamp(now)}-${project}-${S.id.slice(0, 8)}.md`.replace(/\\/g, '/')
  await $.fs.write(path, text + '\n')
  return path
}

async function captureHandoff($, e) {
  H.armed = false
  H.notTurn = ''
  const body = e.reason === 'answer' ? handoffBody(e.answer) : ''
  if (body.length < 200) {
    $.ui.toast('The handoff turn ended without a handoff, so nothing was saved.', { timeoutMs: 8000 })
    return
  }
  H.text = body
  try {
    H.path = await saveHandoff($, body)
  } catch {
    H.path = ''
  }
  const saved = H.path ? `Handoff saved to ${H.path}.` : 'Handoff captured (the backup file could not be written).'
  $.ui.toast(`${saved} Press c on the band or type /${names.handoff} continue to clear and continue.`, { timeoutMs: 15000 })
}

function continuationPrompt() {
  const where = H.path ? ` (saved at ${H.path})` : ''
  return `Handoff from my previous session${where}:\n\n${H.text}`
}

async function clearAndContinue($) {
  if (H.continuing) return
  if (!H.text) {
    $.ui.toast(`No handoff ready. Press h on the band or type /${names.handoff} first.`, { timeoutMs: 8000 })
    return
  }
  if (S.working) {
    $.ui.toast('Claude is still working. Clear and continue once this turn ends.', { timeoutMs: 8000 })
    return
  }
  const text = continuationPrompt()
  const path = H.path
  H.continuing = true
  refreshUi($)
  try {
    await $.command.run({ command: 'clear', args: '' })
  } catch (err) {
    H.continuing = false
    refreshUi($)
    $.ui.toast('Could not run /clear: ' + clip(String((err && err.message) || err), 100) + (path ? ` The handoff is saved at ${path}.` : ''), { timeoutMs: 10000 })
    return
  }
  H.text = ''
  H.path = ''
  try {
    await $.prompt.submit({ text, asUser: true })
  } catch {
    // Not sent: leave it in the prompt box for one Enter
    let filled = false
    try {
      filled = !!(await $.prompt.fill({ text })).isFilled
    } catch {
      filled = false
    }
    $.ui.toast(filled ? 'Cleared. The handoff is in the prompt box: press Enter to send it.' : `Cleared, but the handoff could not be sent.${path ? ` It's saved at ${path}.` : ''}`, { timeoutMs: 10000 })
  } finally {
    H.continuing = false
    refreshUi($)
  }
}

// Runs the /session-handoff skill as if you typed it. The engine queues it
// until Claude finishes the current turn.
async function runHandoff($) {
  if (handoffPending) {
    $.ui.toast('Session handoff is already queued.')
    return
  }
  try {
    const commands = await $.command.list()
    const cmd = commands.find((c) => c.name === 'session-handoff') || commands.find((c) => HANDOFF_SKILL.test(c.name))
    if (!cmd) {
      $.ui.toast('No /session-handoff skill in this session.', { timeoutMs: 8000 })
      return
    }
    handoffPending = true
    armHandoff(false)
    refreshUi($)
    $.ui.toast(S.working ? 'Session handoff queued: it runs when Claude finishes this turn.' : 'Running /session-handoff.')
    await $.command.run({ command: cmd.name, args: '' })
  } catch (err) {
    H.armed = false
    $.ui.toast('Could not start /session-handoff: ' + clip(String((err && err.message) || err), 100), { timeoutMs: 8000 })
  } finally {
    handoffPending = false
    refreshUi($)
  }
}

// ---------- text reports ----------

function cacheLine() {
  const st = cacheState(myHeartbeat())
  if (S.keepWarm) return `Cache kept warm until ${clock(S.keepWarmUntil)} · ${plural(S.pings, 'ping')}, ${money(S.pingUsd)}`
  if (st.kind === 'warm' || st.kind === 'cooling') return `Cache warm, ${span(st.left, st.kind === 'cooling')} left`
  if (st.kind === 'cold') return `Cache cold for ${span(-st.left)} · the next send rewrites ${rewriteText()}`
  return 'Cache: no request yet this session'
}

function limitsLine() {
  return `${fivePart(true)} · ${weekPart()}`
}

// A few short lines: the fill, the cache, the limits, the top categories, the tokens
function brief() {
  const lines = []
  if (S.hasReading) lines.push(`Context ${bar(S.percent, 10)} ${S.percent}% · ${kilo(S.ctx)} of ${kilo(S.window)}`)
  lines.push(cacheLine())
  lines.push(limitsLine())
  if (S.categories.length > 0) {
    const top = S.categories.slice(0, 3).map((row) => `${row.name} ${kilo(row.tokens)}`)
    const rest = S.categories.slice(3).reduce((sum, row) => sum + row.tokens, 0)
    if (rest > 0) top.push(`other ${kilo(rest)}`)
    lines.push(top.join(' · '))
  }
  const mine = S.session
  if (mine.replies > 0) {
    lines.push(`Tokens: in ${kilo(mine.input)} · out ${kilo(mine.output)} · cache ${kilo(mine.cacheRead)} read, ${kilo(mine.cacheWrite)} write (${cacheHit(mine)}% cached)`)
  }
  lines.push(`Session ${money(S.costUsd)}`)
  return lines.join('\n')
}

function summary() {
  const lines = []
  if (S.hasReading) lines.push(`Context ${bar(S.percent, 20)} ${S.percent}% (${kilo(S.ctx)} of ${kilo(S.window)})`)
  lines.push(limitsLine())
  if (S.categories.length > 0) {
    lines.push('', "What's in it:")
    for (const row of S.categories) lines.push(`  ${row.name}: ${kilo(row.tokens)}`)
  }
  lines.push('', 'Cache:', `  ${cacheLine()}`)
  lines.push(`  Window ${ttlMin()} min (${settings.ttlMin ? 'set by you' : S.ttlSource}) on ${priceFor(S.model).id}`)
  const coldUsd = S.coldRestarts.reduce((a, c) => a + c.usd, 0)
  lines.push(`  Cold restarts this session: ${S.coldRestarts.length} (${money(coldUsd)})`)
  if (S.session.replies > 0) {
    lines.push('', `This session (${S.session.replies} replies):`, ...tallyLines(S.session).map((l) => `  ${l}`))
  }
  lines.push('', `Today (${S.today.replies} replies):`, ...tallyLines(S.today).map((l) => `  ${l}`))
  lines.push('', `Session cost so far: ${money(S.costUsd)} at list prices. On a subscription this counts against your limits; it is not a bill.`)
  lines.push(`Settings: /${names.meter} ttl 5|60|auto · /${names.meter} big ${kilo(settings.bigTokens)} · /${names.meter} alerts ${settings.alerts ? 'on' : 'off'}`)
  lines.push(`Also: /${names.meter} panel · /${names.board} · /${names.keepwarm} [hours|off] · /${names.handoff} [continue]`)
  lines.push('', `context-meter ${VERSION}`)
  return lines.join('\n')
}

// The one line under a reply: the fill and what the reply cost
function underReply(reply, rewrote) {
  const fill = `Context ${bar(S.percent, 10)} ${S.percent}% (${kilo(S.ctx)} of ${kilo(S.window)})`
  if (!reply) return fill
  // The reply's own cost. The session total is on the row, so it is not repeated here.
  let line = `${fill} · this reply: in ${kilo(reply.input + reply.cacheRead + reply.cacheWrite)}, out ${kilo(reply.output)}, ${cacheHit(reply)}% cached, ${money(reply.usd)}`
  if (rewrote) line += ` · cache rewritten, ${kilo(rewrote)}`
  return line
}

function parseTokens(text) {
  const m = String(text || '').trim().toLowerCase().match(/^(\d+(?:\.\d+)?)\s*([km]?)$/)
  if (!m) return null
  return Math.round(Number(m[1]) * (m[2] === 'm' ? 1e6 : m[2] === 'k' ? 1e3 : 1))
}

// ---------- the board ----------

function sortFleet(list) {
  const rank = { waiting: 0, working: 1, idle: 2 }
  return [...list].sort((a, b) => {
    const r = (rank[a.state] ?? 3) - (rank[b.state] ?? 3)
    if (r !== 0) return r
    const la = msLeft(a.lastActivity, a.ttlMin) ?? Infinity
    const lb = msLeft(b.lastActivity, b.ttlMin) ?? Infinity
    return la - lb
  })
}

function cacheCell(hb) {
  const st = cacheState(hb)
  if (st.kind === 'kept') return ['kept warm', 'cyan']
  if (st.kind === 'warm') return ['warm ' + span(st.left), 'green']
  if (st.kind === 'cooling') return ['cools in ' + span(st.left), 'yellow']
  if (st.kind === 'cold') return ['cold ' + span(-st.left), (hb.ctx || 0) >= settings.bigTokens ? 'red' : 'gray']
  return ['–', 'gray']
}

function stateCell(hb) {
  if (hb.stale) return ['? silent', 'gray']
  if (hb.state === 'waiting') return ['⏳ waiting', 'magenta']
  if (hb.state === 'working') return ['● working', 'cyan']
  return ['○ idle', 'gray']
}

// Text props for a color name; 'gray' draws dim, which every theme has
function tone(color, extra = {}) {
  return color === 'gray' ? { ...extra, dimColor: true } : { ...extra, color }
}

function fillOf(hb) {
  return hb.window ? Math.round((100 * (hb.ctx || 0)) / hb.window) : null
}

function boardText() {
  const rows = sortFleet(fleet).map((hb) => {
    const [state] = stateCell(hb)
    const [cache] = cacheCell(hb)
    const fill = fillOf(hb)
    const ctx = kilo(hb.ctx) + (fill === null ? '' : ` ${fill}%`)
    return `${pad(state, 11)} ${pad(clip(mask(hb.label), 40), 41)} ${pad(ctx, 9)} ${pad(cache, 14)} ${money(hb.costUsd)}${hb.agentsRunning ? '  ' + plural(hb.agentsRunning, 'agent') : ''}${hb.self ? '  (this one)' : ''}`
  })
  return ['Chats on this machine:', ...rows].join('\n')
}

// ---------- drawing ----------

function attention() {
  const st = cacheState(myHeartbeat())
  const big = isBig()
  const items = []
  if (S.keepWarm) {
    items.push({ rank: 6, tone: 'cyan', text: `◆ Kept warm until ${clock(S.keepWarmUntil)} · ${plural(S.pings, 'ping')} ${money(S.pingUsd)}` })
  } else if (!S.working && big && st.kind === 'cooling') {
    items.push({ rank: 1, tone: 'yellow', text: `◐ Cache cools in ${span(st.left, true)} · a rewrite would be ${rewriteText()}` })
  } else if (!S.working && big && st.kind === 'cold') {
    const hint = S.percent >= WARN_AT ? ' · a handoff or compact is cheapest now' : ''
    items.push({ rank: 2, tone: 'red', text: `○ Cache cold ${span(-st.left)} · next send rewrites ${rewriteText()}${hint}` })
  }
  if (S.hasReading && S.percent >= DANGER_AT) {
    items.push({ rank: 3, tone: S.percent >= 90 ? 'red' : 'yellow', text: `Context ${S.percent}% full · compact or hand off soon` })
  }
  const five = fiveHourNow()
  const week = weekNow()
  if (five !== null && five >= 80) {
    const marked = opts.limitMarks && five >= FIVE_HOUR_MARK
    items.push({ rank: marked ? 0 : 4, tone: marked ? 'red' : 'yellow', text: fivePart(true) })
  }
  if (week !== null && week >= 80) {
    const marked = opts.limitMarks && week >= WEEK_MARK
    items.push({ rank: marked ? 0 : 5, tone: marked ? 'red' : 'yellow', text: weekPart() })
  }
  if (H.text && !H.continuing) items.push({ rank: 7, tone: 'cyan', text: 'Handoff ready' })
  return { items: items.sort((a, b) => a.rank - b.rank), st, big }
}

// One row above the prompt, only while something needs attention
function drawBand($, e, below) {
  const { items, st, big } = attention()
  const busy = handoffPending || H.armed
  const offerKeep = !S.keepWarm && !S.working && big && st.kind === 'cooling'
  const offerHandoff = busy || (S.hasReading && S.percent >= 70) || (!S.working && big && st.kind === 'cold')
  const offerContinue = !!H.text || H.continuing
  // Nothing to say and no handoff under way: no band (a button alone is not a reason)
  if (items.length === 0 && !busy && !offerContinue) return below
  const { Box, Text, Button } = $.ui.resolve(e)
  const texts = items.map((item, i) => Text(tone(item.tone, { bold: item.tone === 'red', children: [(i ? ' │ ' : '') + item.text] })))
  const buttons = []
  const press = (fn) => async () => {
    now = await $.clock.now()
    fn()
    await heartbeat($, true)
    refreshUi($)
  }
  if (offerKeep) buttons.push(Button({ key: 'keepwarm', label: 'keep warm', hotkey: '1', plain: true, onPress: press(() => startKeepWarm($, settings.keepWarmHours)) }))
  if (S.keepWarm) buttons.push(Button({ key: 'keepwarm', label: 'stop warm', hotkey: '1', plain: true, onPress: press(() => stopKeepWarm($, 'turned off')) }))
  if (offerContinue) buttons.push(Button({ key: 'continue', label: H.continuing ? 'clearing' : 'clear and continue', hotkey: 'c', plain: true, onPress: () => clearAndContinue($) }))
  if (offerHandoff) buttons.push(Button({ key: 'handoff', label: handoffPending ? 'handoff queued' : H.armed ? 'handoff running' : 'handoff', hotkey: 'h', plain: true, dimColor: busy, onPress: () => runHandoff($) }))
  const left = Box({ flexDirection: 'row', children: texts.length ? texts : [Text({ dimColor: true, children: [' '] })] })
  const right = Box({ flexDirection: 'row', columnGap: 2, children: buttons.length ? buttons : [Text({ children: [' '] })] })
  const mine = Box({ flexDirection: 'row', justifyContent: 'space-between', width: '100%', columnGap: 2, children: [left, right] })
  return Box({ flexDirection: 'column', children: below ? [mine, below] : [mine] })
}

// One panel: this chat, then every chat
function drawPane($, e) {
  const { Box, Text, Button } = $.ui.resolve(e)
  if (!S.hasReading) return Text({ dimColor: true, children: ['Waiting for the first reading…'] })
  const width = Math.max(30, (e.props && e.props.bodyColumns) || 40)
  const color = level(S.percent)
  const reveal = S.detailsOpen ? 'flex' : 'none'
  const onHover = S.detailsOpen ? undefined : { display: 'flex' }
  const biggest = (S.categories[0] && S.categories[0].tokens) || 1
  const gap = () => Text({ children: [' '] })
  const dim = (text) => Text({ dimColor: true, children: [text] })
  const rows = []

  rows.push(Text({ color, bold: true, children: [`${S.percent}% full`] }))
  rows.push(Text({ color, children: [bar(S.percent, 20)] }))
  rows.push(dim(`${kilo(S.ctx)} of ${kilo(S.window)} tokens`))
  if (S.percent >= DANGER_AT) rows.push(Text({ color: 'error', children: ['Getting full: /compact soon'] }))
  rows.push(
    Button({
      key: 'pane-details',
      plain: true,
      label: S.detailsOpen ? '▾ Hide details' : '▸ Show details',
      onPress: () => {
        S.detailsOpen = !S.detailsOpen
        refreshUi($)
      },
    }),
  )

  rows.push(gap())
  rows.push(Text({ bold: true, children: ['Cache'] }))
  const st = cacheState(myHeartbeat())
  const cacheColor = S.keepWarm ? 'cyan' : st.kind === 'warm' ? 'green' : st.kind === 'cooling' ? 'yellow' : st.kind === 'cold' && isBig() ? 'red' : 'gray'
  rows.push(Text(tone(cacheColor, { children: [S.working && !S.keepWarm ? 'Cache in use' : cacheLine()] })))
  rows.push(dim(`Window ${ttlMin()} min (${settings.ttlMin ? 'set by you' : S.ttlSource})`))
  if (S.coldRestarts.length) rows.push(dim(`${plural(S.coldRestarts.length, 'cold restart')} ${money(S.coldRestarts.reduce((a, c) => a + c.usd, 0))}`))
  rows.push(
    Button({
      key: 'pane-keepwarm',
      plain: true,
      label: S.keepWarm ? 'stop warm' : 'keep warm',
      onPress: async () => {
        now = await $.clock.now()
        if (S.keepWarm) stopKeepWarm($, 'turned off')
        else startKeepWarm($, settings.keepWarmHours)
        await heartbeat($, true)
        await readFleet($)
        refreshUi($)
      },
    }),
  )

  if (S.categories.length > 0) {
    rows.push(gap())
    rows.push(Text({ bold: true, children: ["What's in it"] }))
    for (const row of S.categories) {
      rows.push(
        Box({
          key: `cat-${row.name}`,
          children: [
            Text({ children: [Text({ color: 'claude', children: [bar((row.tokens / biggest) * 100, 8)] }), ` ${row.name} `, Text({ dimColor: true, children: [kilo(row.tokens)] })] }),
            Box({ display: reveal, hover: onHover, children: [Text({ color: 'suggestion', children: [` · ${S.window ? Math.round((row.tokens / S.window) * 100) : 0}% of the window`] })] }),
          ],
        }),
      )
    }
  }

  rows.push(gap())
  const tokenRows = [Text({ bold: true, children: [`This session · ${S.session.replies} replies · ${money(S.costUsd)}`] }), ...tallyLines(S.session).map(dim)]
  if (S.last) tokenRows.push(Text({ bold: true, children: ['Last reply'] }), ...tallyLines(S.last).map(dim))
  tokenRows.push(Text({ bold: true, children: [`Today · ${S.today.replies} replies`] }), ...tallyLines(S.today).map(dim))
  tokenRows.push(
    Box({
      display: reveal,
      hover: onHover,
      flexDirection: 'column',
      children: [
        'Input: new text Claude read, at full price',
        'Cache read: text reused from earlier replies, about a tenth of the price',
        'Cache write: text saved for reuse later, a one-time premium',
        'Output: what Claude wrote',
        'Dollars are list prices, not a bill',
      ].map((line) => Text({ color: 'suggestion', children: [line] })),
    }),
  )
  rows.push(Box({ key: 'tokens', flexDirection: 'column', children: tokenRows }))

  rows.push(gap())
  rows.push(Text({ bold: true, children: ['Limits'] }))
  rows.push(Text({ children: [fivePart(true)] }))
  rows.push(Text({ children: [weekPart()] }))

  const list = sortFleet(fleet)
  rows.push(gap())
  rows.push(Text({ bold: true, children: [`All chats · ${list.length}`] }))
  for (const hb of list) {
    const [state, stateColor] = stateCell(hb)
    const [cache, cacheTone] = cacheCell(hb)
    const fill = fillOf(hb)
    const label = clip(mask(hb.label || hb.id), Math.max(12, width - 14)) + (hb.self ? ' ◂' : '')
    rows.push(Box({ key: `chat-${hb.id}`, flexDirection: 'row', children: [Text(tone(stateColor, { children: [pad(state, 11)] })), Text({ bold: !!hb.self, children: [label] })] }))
    const second = [
      Text({ dimColor: true, children: [`  ${fill === null ? kilo(hb.ctx) : `${bar(fill, 6)} ${fill}%`} · `] }),
      Text(tone(cacheTone, { children: [cache] })),
      Text({ dimColor: true, children: [` · ${money(hb.costUsd)}${hb.agentsRunning ? ' · ' + plural(hb.agentsRunning, 'agent') : ''}  `] }),
    ]
    if (!hb.self && !hb.stale && (hb.ctx || 0) >= settings.bigTokens) {
      second.push(
        Button({
          key: 'kw-' + hb.id,
          label: hb.keepWarm ? 'stop warm' : 'keep warm',
          plain: true,
          dimColor: !hb.keepWarm && cacheState(hb).kind !== 'cooling',
          onPress: async () => {
            now = await $.clock.now()
            await $.store.set('cmd:' + hb.id, { keepWarm: !hb.keepWarm, at: now })
            $.ui.toast(`Sent to "${mask(hb.label)}". It applies within 30 seconds.`)
            await readFleet($)
            refreshUi($)
          },
        }),
      )
    }
    rows.push(Box({ key: `chat2-${hb.id}`, flexDirection: 'row', children: second }))
    const detail = []
    if (hb.state === 'waiting' && hb.waitingFor) detail.push(`needs you: ${clip(String(hb.waitingFor), 40)}`)
    else if (hb.state === 'working' && hb.tool) detail.push(`running ${hb.tool}`)
    if (hb.coldCount) detail.push(`${plural(hb.coldCount, 'cold restart')} ${money(hb.coldUsd)}`)
    if (hb.keepWarm) detail.push(`warm until ${clock(hb.keepWarmUntil)}, ${plural(hb.pings || 0, 'ping')} ${money(hb.pingUsd)}`)
    if (detail.length) rows.push(dim('  └ ' + detail.join(' · ')))
  }
  const totalCost = list.reduce((a, hb) => a + (hb.costUsd || 0), 0)
  const waiting = list.filter((hb) => hb.state === 'waiting').length
  rows.push(dim(`${money(totalCost)} total · ${waiting} waiting on you`))

  return Box({ flexDirection: 'column', children: rows })
}

// ---------- hooks ----------

async function registerCommand($, name, description, argumentHint, immediate) {
  const spec = immediate ? { name, description, argumentHint, immediate: true } : { name, description, argumentHint }
  try {
    await $.command.register(spec)
    return name
  } catch {
    try {
      await $.command.register({ ...spec, name: 'cm-' + name })
      return 'cm-' + name
    } catch {
      return null
    }
  }
}

async function quiet(fn, fallback) {
  try {
    return await fn()
  } catch {
    return fallback
  }
}

export function register(on, options) {
  const given = options || {}
  opts.replyLine = ['changes', 'always', 'off'].includes(given.replyLine) ? given.replyLine : 'changes'
  opts.reportAtStart = given.reportAtStart !== false
  opts.limitMarks = given.limitMarks === true
  opts.handoffFolder = typeof given.handoffFolder === 'string' ? given.handoffFolder : ''

  on('session.start', async ($, e, next) => {
    const result = await next(e)
    now = await $.clock.now()
    home = (await quiet(() => $.env.get('USERPROFILE'), '')) || (await quiet(() => $.env.get('HOME'), '')) || ''
    S.id = (await quiet(() => $.session.id(), '')) || S.id
    S.cwd = (await quiet(() => $.session.cwd(), '')) || (e && e.cwd) || S.cwd
    S.label = basename(S.cwd)
    S.model = (await quiet(() => $.session.model(), '')) || S.model
    const savedSettings = await quiet(() => $.store.get('settings'), null)
    if (savedSettings && typeof savedSettings === 'object') Object.assign(settings, savedSettings)
    await readRecording($)
    names.meter = (await registerCommand($, 'meter', 'Context, cache, limits and cost in brief; /meter full for the whole report, /meter panel for the side panel', '[full | panel | debug | ttl 5|60|auto | big 150k | alerts on|off]')) || names.meter
    names.keepwarm = (await registerCommand($, 'keepwarm', "Keep this chat's prompt cache warm (default 4 hours), or /keepwarm off", '[hours|off]', true)) || names.keepwarm
    names.board = (await registerCommand($, 'board', 'Every chat on this machine: state, context, cache, cost', '', true)) || names.board
    names.handoff = (await registerCommand($, 'handoff', 'Session handoff; /handoff continue clears this chat and carries on with it', '[continue]')) || names.handoff
    const savedDay = await quiet(() => $.store.get(dayKey(now)), null)
    S.today = { ...EMPTY, ...(savedDay && typeof savedDay === 'object' ? savedDay : {}) }
    await tryRefresh($, true)
    await shareLimits($)
    await heartbeat($, true)
    await readFleet($)
    refreshUi($)
    await quiet(() => $.clock.every(TICK, () => tick($).catch(() => {})), null)
    await quiet(() => $.clock.every(FAST_TICK, () => fastTick($).catch(() => {})), null)
    if (opts.reportAtStart && !S.reported) {
      S.reported = true
      await quiet(() => $.session.append({ message: { type: 'system', content: [{ type: 'text', text: summary() }] } }), null)
    }
    return result
  })

  // No classic.SessionStart hook: where an organization's own plugin answers that
  // event first, the engine skips this one and posts a "hook was skipped" notice
  // into every new chat. session.end below covers /clear, and a resumed or
  // branched chat is a fresh process that runs session.start above.

  on('session.end', async ($, e, next) => {
    if (S.id) await quiet(() => $.store.delete('hb:' + S.id), null)
    // a /resume also continues the process under another id, and with no classic hook it needs the same reset
    const cleared = !!(e && (e.reason === 'clear' || e.reason === 'resume'))
    if (cleared) {
      // the process goes on under a new session id, with nothing cached yet
      S.lastActivity = 0
      S.keepWarm = false
      S.id = ''
      S.label = basename(S.cwd)
      S.shownPercent = -100
      S.categories = []
      // the old chat's fill says nothing about the fresh one
      S.hasReading = false
      S.percent = 0
      S.ctx = 0
      S.lastRequestCtx = 0
    }
    const r = await next(e)
    // No session.start follows a /clear, so read the fresh chat's figures now
    // instead of leaving the old ones up until the next tick
    if (cleared) await quiet(() => $.clock.after(1500, () => tick($).catch(() => {})), null)
    return r
  })

  // The first prompt names the chat on the board. Nothing is asked and nothing is held.
  on('prompt.submit', async ($, e, next) => {
    now = await $.clock.now()
    const typed = e.origin && e.origin.kind === 'composer'
    if (typed && e.text && S.label === basename(S.cwd)) S.label = basename(S.cwd) + ' · ' + clip(e.text, 40)
    // A new message in this chat makes a waiting handoff out of date (its file stays)
    if (H.text && !H.continuing && typed && !String(e.text || '').trim().startsWith('/')) {
      H.text = ''
      H.path = ''
      refreshUi($)
    }
    return next(e)
  })

  on('turn.start', async ($, e, next) => {
    if (e.agentId) return next(e)
    now = await $.clock.now()
    S.working = true
    S.turnRewrote = 0
    if (e.turnId) S.turnId = e.turnId
    await heartbeat($, true)
    refreshUi($)
    return next(e)
  })

  // Each main-loop request: did it read the cache, or rewrite it?
  on('turn.step', async function* ($, e, next) {
    const startedAt = await $.clock.now()
    const result = yield* next(e)
    if (e.agentId || !result || !result.usage) return result
    now = await $.clock.now()
    const u = result.usage
    const total = totalInput(u)
    const written = u.cache_creation_input_tokens || 0
    // A cold restart writes again what was already there: the request read back
    // less than half of the context this chat had before it. A big file read
    // into a warm chat also writes a lot, but it still reads the old part.
    // Measured against the last request's own size, not S.ctx, which a usage
    // reading may already have raised to include the new file.
    const lostCache = (u.cache_read_input_tokens || 0) < 0.5 * S.lastRequestCtx
    const gap = S.lastActivity ? startedAt - S.lastActivity : 0
    S.model = u.model || S.model
    const afterCompact = justCompacted
    justCompacted = false
    if (afterCompact) {
      // the first request after a compaction writes the new, shorter context: expected
    } else if (S.lastActivity && total > 30000 && written / total > 0.5 && lostCache) {
      // A rewrite after 5-60 idle minutes means this session runs on the 5-minute TTL
      if (!settings.ttlMin && gap > 5.5 * MIN && gap < S.ttlMin * MIN) {
        S.ttlMin = 5
        S.ttlSource = 'measured'
      }
      S.coldRestarts.push({ at: now, tokens: written, usd: rewriteCost(written, S.model, ttlMin()), gapMin: Math.round(gap / MIN) })
      S.turnRewrote += written
    } else if (S.lastActivity && total > 30000 && gap > 5.5 * MIN && cachedShare(u) > 0.8) {
      // A hit after more than 5 idle minutes proves the 1-hour TTL
      if (!settings.ttlMin) {
        S.ttlMin = 60
        S.ttlSource = 'measured'
      }
    }
    S.ctx = total
    S.lastRequestCtx = total
    S.lastActivity = now
    return result
  })

  on('turn.complete', async ($, e, next) => {
    const r = await next(e)
    now = await $.clock.now()
    let reply = null
    if (e.usage) {
      reply = fromUsage(e.usage, requestCost(e.usage, e.usage.model || S.model, ttlMin()))
      S.session = add(S.session, reply)
      const key = dayKey(now)
      const saved = await quiet(() => $.store.get(key), null)
      S.today = add({ ...EMPTY, ...(saved && typeof saved === 'object' ? saved : {}) }, reply)
      await quiet(() => $.store.set(key, S.today), null)
    }
    if (e.agentId) {
      await tryRefresh($, false)
      refreshUi($)
      return r
    }
    if (reply) {
      S.last = reply
      S.lastActivity = now // the turn's requests just touched the cache
    }
    S.working = false
    S.waitingSince = 0
    S.tool = ''
    S.lastTurnEnd = now
    await tryRefresh($, true)
    await shareLimits($)
    if (H.armed && e.turnId !== H.notTurn) await captureHandoff($, e)
    await heartbeat($, true)
    refreshUi($)
    const rewrote = S.turnRewrote
    if (opts.replyLine !== 'off' && e.reason === 'answer' && S.hasReading) {
      if (opts.replyLine === 'always' || rewrote > 0 || Math.abs(S.percent - S.shownPercent) >= 5) {
        S.shownPercent = S.percent
        return { ...r, text: underReply(reply, rewrote) }
      }
    }
    return r
  })

  on('session.compact', async ($, e, next) => {
    const r = await next(e)
    justCompacted = true
    await tryRefresh($, true)
    refreshUi($)
    return r
  }).catch(($, e, next) => next(e))

  on('session.measure', async ($, e, next) => {
    applyUsage(e)
    return next(e)
  })

  // Waiting on the person: a permission prompt or a question
  on('tool.check', async ($, e, next) => {
    const d = await next(e)
    if (d && d.decision === 'ask' && !S.waitingSince) {
      now = await $.clock.now()
      S.waitingSince = now
      S.waitingFor = 'permission for ' + e.tool
    }
    return d
  })

  on('tool.call', async ($, e, next) => {
    if (!e.agentId) S.tool = e.tool
    // Claude calling the handoff skill itself: this turn's answer is the handoff
    if (!e.agentId && e.tool === 'Skill' && HANDOFF_SKILL.test(String(e.skill || ''))) armHandoff(true)
    if (e.tool === 'AskUserQuestion') {
      now = await $.clock.now()
      S.waitingSince = now
      S.waitingFor = 'a question'
    }
    try {
      return await next(e)
    } finally {
      if (S.waitingSince) {
        S.waitingSince = 0
        S.waitingFor = ''
      }
    }
  })

  // /session-handoff from anywhere (typed, the band, /handoff): watch for its answer
  on('command.run', async ($, e, next) => {
    if (HANDOFF_SKILL.test(String(e.command || ''))) armHandoff(false)
    return next(e)
  })

  // /handoff runs the handoff; /handoff continue clears this chat and sends it.
  // Both run off the hook: a command started inside a hook the session is
  // waiting on is refused.
  on('command.run', { command: ['handoff', 'cm-handoff'] }, async ($, e) => {
    now = await $.clock.now()
    const arg = String(e.args || '').trim().toLowerCase()
    if (arg === 'continue' || arg === 'go') {
      if (!H.text) return { text: `No handoff ready yet. Type /${names.handoff} to make one.` }
      $.clock.after(50, () => clearAndContinue($).catch(() => {}))
      return { text: 'Clearing this chat and continuing with the handoff.' }
    }
    $.clock.after(50, () => runHandoff($).catch(() => {}))
    return { text: `Running the session handoff. When it finishes, type /${names.handoff} continue (or press c on the band) to clear this chat and carry on with it.` }
  })

  on('command.run', { command: ['meter', 'cm-meter'] }, async ($, e) => {
    now = await $.clock.now()
    const args = String(e.args || '').trim().toLowerCase()
    const [key, value] = args.split(/\s+/)
    await tryRefresh($, true)
    if (key === 'ttl' || key === 'big' || key === 'alerts') {
      if (key === 'ttl') settings.ttlMin = value === '5' ? 5 : value === '60' ? 60 : 0
      if (key === 'alerts') settings.alerts = value !== 'off'
      if (key === 'big') {
        const n = parseTokens(value)
        if (n) settings.bigTokens = n
      }
      await quiet(() => $.store.set('settings', settings), null)
      refreshUi($)
      return { text: summary() }
    }
    refreshUi($)
    if (key === 'panel') {
      await readFleet($)
      const opened = await $.ui.open({ id: PANE, title: 'Context meter' })
      return {
        text: opened && opened.isPlaced ? 'Context meter panel opened. Close it any time; it only opens when you ask.' : 'This window has no room for side panels, so the panel cannot open here.',
      }
    }
    if (key === 'debug') {
      const surfaces = await quiet(() => $.session.surfaces(), [])
      return {
        text: [
          `context-meter ${VERSION}`,
          `Screens attached: ${surfaces.length === 0 ? 'none' : surfaces.join(', ')}`,
          `Status line set to: ${S.statusText ?? '(nothing yet)'}`,
          `Last problem: ${S.lastError ?? 'none'}`,
          `Replies counted this session: ${S.session.replies}`,
          `Line under replies: ${opts.replyLine} · Full report at start: ${opts.reportAtStart ? 'on' : 'off'} · Limit marks: ${opts.limitMarks ? 'on' : 'off'}`,
          `Chats seen: ${fleet.length} · Recording mode: ${rec.on ? 'on' : 'off'}`,
        ].join('\n'),
      }
    }
    return { text: key === 'full' ? summary() : brief() }
  })

  on('command.run', { command: ['keepwarm', 'cm-keepwarm'] }, async ($, e) => {
    now = await $.clock.now()
    const arg = String(e.args || '').trim().toLowerCase()
    if (arg === 'off' || (arg === '' && S.keepWarm)) {
      stopKeepWarm($, 'turned off')
    } else {
      const hours = Number(arg) > 0 ? Math.min(24, Number(arg)) : settings.keepWarmHours
      startKeepWarm($, hours)
    }
    await heartbeat($, true)
    refreshUi($)
    return {}
  })

  on('command.run', { command: ['board', 'cm-board'] }, async ($) => {
    now = await $.clock.now()
    await heartbeat($, true)
    await readFleet($)
    const surface = await quiet(() => $.session.surface(), null)
    if (!surface) return { text: boardText() }
    await tryRefresh($, true)
    const opened = await quiet(() => $.ui.open({ id: PANE, title: 'Context meter', focus: true, closeOnEscape: true }), null)
    return opened && opened.isPlaced ? {} : { text: boardText() }
  })

  // The band above the prompt: one row, only while something needs attention
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const below = await next(e)
    await quiet(() => read($, rev), 0)
    if (e.props && e.props.hasSurvey) return below
    return drawBand($, e, below)
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    await quiet(() => read($, rev), 0)
    return drawPane($, e)
  })
}
