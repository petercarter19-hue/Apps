<p align="center"><img src="docs/kit/banner.svg" alt="Make your own context meter: one calm row for context, prompt cache, plan limits, and cost" width="100%"></p>

One calm status row sits right under the box where you type to Claude. It tells you, at a glance, everything that matters about your session: how full the context window is, whether the prompt cache is warm or cooling down, how much of your 5-hour and weekly usage limits you have used, and what the session has cost at list prices. It never interrupts you with yes/no popups and never holds a message back. When a big chat's cache is about to go cold or the window gets full, a quiet one-row band appears above the prompt with one-key buttons to keep it warm or hand off to a fresh chat. You don't write any code. You paste one message to your AI coding app, try each step, and tell it what happened.

| ⏱️ About an hour | 💬 About 6 | 💵 $0 | 🧑‍💻 No code |
|:-:|:-:|:-:|:-:|
| step by step, mostly waiting | short messages to send | beyond your AI plan | you write none of it |

> [!IMPORTANT]
> **Made with Claude Code, works with any AI app:** We built ours with Claude Code. You can use any AI coding app you like, for example Antigravity, Codex or Cursor: the messages and steps are the same. Section 3 shows where to paste the message in each.

**Contents**

1. [🎯 What you'll end up with](#1--what-youll-end-up-with)
2. [🧰 What you need](#2--what-you-need)
3. [🛠️ Get set up (10 minutes)](#3-%EF%B8%8F-get-set-up-10-minutes)
4. [🎨 Choose your options](#4--choose-your-options)
5. [💬 The one message that builds it](#5--the-one-message-that-builds-it)
6. [🧪 Try each step](#6--try-each-step)
7. [✨ Make it your own](#7--make-it-your-own)
8. [🩹 When something goes wrong](#8--when-something-goes-wrong)
9. [🛡️ Stay safe](#9-%EF%B8%8F-stay-safe)
10. [🎁 Share it with a friend](#10--share-it-with-a-friend)
11. [📖 Words you'll hear](#11--words-youll-hear)

## 1. 🎯 What you'll end up with

- **One fixed five-part status row under the prompt box:** always the same five parts, in the same places:
  `Context ██████░░░░ 62%  ·  Cache ● 42m  ·  5h 45%, 2h 10m  ·  Week 38%  ·  Session $4.20`
  - **Context:** a 10-block fill bar and percent so you know when to compact or hand off before auto-compaction surprises you.
  - **Cache:** warm countdown (`● 42m`), live work indicator (`● in use`), ten-second cooling steps (`◐ 4m 20s`), cold rewrite estimate (`○ cold, rewrite 180k ($1.10)`), or keep-warm status (`◆ kept to 3:40pm`).
  - **5h & Week:** your 5-hour usage percent with time left until reset, plus your weekly usage percent. Shared automatically across your chats so even a brand-new chat shows them right away.
  - **Session:** what the conversation has cost at API list prices (on a subscription this counts against your usage limits; it is not a bill).
  - **A sixth part only when needed:** `1 chat waiting on you` or `2 chats cooling` when another Claude Code chat on your computer needs attention.
- **A quiet attention band above the prompt:** invisible while everything is calm; appears as a single row only when a big chat is cooling or cold, context hits 80%+, a plan limit hits 80%+, keep warm is on, or a handoff is ready. Single-key buttons (`1` keep/stop warm, `h` handoff, `c` clear and continue) show only when useful.
- **Show only, never interrupt:** it never asks a yes/no question before you send a message and never blocks or delays a prompt.
- **One docked side panel (`/meter panel`):** opens only when you ask. Shows this chat (context fill, cache timer, what fills the window by category, token tallies for this session, last reply, and today, plus both limits) followed by **All chats** running on your computer, with one-click `keep warm` for other big chats.
- **Handy commands & theme:** `/meter`, `/meter full`, `/meter panel`, `/meter debug`, `/board`, `/keepwarm`, `/handoff`, plus the **Forest** dark terminal theme (`/theme`).

<p align="center"><img src="docs/kit/where-it-sits.png" alt="Claude Code chat showing the five-part status row under the prompt box: Context 62%, Cache 42m, 5h 45%, Week 38%, Session $4.20" width="760"><br><sub>Where it sits: the five-part status row sits calmly under the prompt box, with an optional one-line reply summary when context shifts.</sub></p>

<p align="center"><img src="docs/kit/row-states.png" alt="Six states of the five-part status row: warm, working, cooling, cold with rewrite cost, kept warm, and another chat waiting" width="760"><br><sub>Every state of the status row keeps the same five parts in the same order.</sub></p>

Building it takes about an hour, mostly waiting. You'll send about half a dozen short messages, or two if you let the AI build it all in one go.

## 2. 🧰 What you need

- **A computer running Claude Code** (Windows, macOS, or Linux). The finished mod is plain JavaScript (`.mjs`) with no build step and takes well under 1 MB.
- **An AI coding app that can build on your computer:** one that can create files and run commands for you, not just chat — for example **Antigravity, Claude Code, Codex, or Cursor**. Any of them works; nothing in the messages is tied to one.
- **Claude Code, to run the mod.** Context Meter draws inside Claude Code's own window (the desktop app or the terminal). Whichever AI app you build with, you need Claude Code installed to run and test it.

| Part of the mod | What runs it | Cost |
|---|---|---|
| Status row, band, side panel, commands | Plain JavaScript (`.mjs`) written by your AI using Claude Code's plugin hooks | $0 |
| Context, cache, limits, and token tracking | Reads your local Claude Code session usage and local plugin store | $0 |
| Validation and automated tests | Claude Code's built-in `claude plugin validate` and `claude plugin test` | $0 |
| Optional `/keepwarm` pings | Tiny `$.model.fork` pings — only while you explicitly turn `/keepwarm` on | Counts gently toward your plan only when enabled |

> [!TIP]
> You never need a third-party server, an external API key, or a cloud account for this mod. Everything runs locally on your computer.

## 3. 🛠️ Get set up (10 minutes)

1. **Install your AI coding app** and sign in. Make sure it can create files and run terminal commands on your computer.
2. **Open its agent workspace** (the mode where it edits files and runs tests for you).
3. **Create an empty folder** for your mod, for example `C:\ContextMeter` (or `~/ContextMeter` on Mac/Linux), and open it in your AI app.
4. **Allow tool permissions** in that folder when asked so your AI app can create the plugin files and run `claude plugin validate` and `claude plugin test`.

Where to paste the kickoff message in popular AI coding apps (listed alphabetically):

| If you use | Open your folder | Paste the message into | To see the meter |
|---|---|---|---|
| Antigravity | Open the empty folder as your workspace | A new conversation or task with the agent | Open Claude Code and start a new session |
| Claude Code | In the Claude desktop app, open the Code tab and pick the folder; or run `claude` in a terminal inside the folder | The chat box | Right there: it appears under the box you type in |
| Codex | In the Codex app, add the folder as a project; or run `codex` in a terminal inside the folder | The chat box | Open Claude Code and start a new session |
| Cursor | File › Open Folder | The Agent chat in that same window | Open Claude Code and start a new session |
| Something else | Any AI coding app that can create files and run commands in a folder | Wherever you talk to its agent | Open Claude Code and start a new session |

## 4. 🎨 Choose your options

Decide these before you start, or keep the suggested defaults. Fill your choices into the `[brackets]` of the message in section 5.

| Choice | Suggested | Notes |
|---|---|---|
| Mod name | `context-meter` | Short, lowercase, with dashes. This is what `/plugin` lists. |
| Big-chat threshold | `150k` | Chats at or above this token size show cooling/cold warnings on the attention band. Change anytime with `/meter big 150k`. |
| Attention threshold | `80`% | Context or plan-limit percent where the attention band appears above the prompt. |
| Default keep-warm duration | `4 hours` | How long `/keepwarm` holds a cache warm before turning off automatically (capped at 24h). |
| Line under replies (`replyLine`) | `changes` | `changes` (when context moves 5+ points or cache rewrites), `always`, or `off`. |
| Full report at start (`reportAtStart`) | `true` | Posts the full breakdown once at session start (visible only to you; Claude never reads it). |
| Near-limit marks (`limitMarks`) | `false` | Off by default. When turned on in settings, shows `near 5h limit` at `94`% and `near weekly limit` at `96`%. |
| Bundled theme | `Forest` | Calm moss, pine, and leaf greens (`themes/forest.json`). Pick with `/theme` in a terminal. |

## 5. 💬 The one message that builds it

Adjust any `[brackets]` you want to customize and paste this whole message into your AI coding app. Every lesson from building version 1.0.0 is already baked in.

```text
I want to build a mod for Claude Code called [context-meter]: one calm status row under the prompt box that shows how full my context window is, whether my prompt cache is warm, my 5-hour and weekly usage limits, and what the session has cost — plus a one-row attention band above the prompt only when something needs action, a docked side panel with every chat on this computer, and quick commands for keep-warm and session handoff. I'm not technical and I've never coded. Build it step by step, show me something working after each step, and test what you can yourself before asking me.

FREE, ON MY COMPUTER
- It's a Claude Code plugin (plain JavaScript `.mjs` hooks module, no build step needed). No paid third-party services, no extra accounts, no external servers. Everything stays on my computer.
- The only network requests the mod ever makes are keep-warm pings (`$.model.fork`), and only while I explicitly have keep warm turned on.
- First check which version of Claude Code I have and whether I use the desktop app or the terminal. Tell me in one line what you found.
- While we build, load it as a development mod that reloads when it changes. If I already have another copy of this mod (or a separate cache-keeper mod) enabled, turn that copy off first so commands and hotkeys do not clash.

CORE RULE: SHOW ONLY, NEVER INTERRUPT
- It only shows information. It never asks a yes/no question before a send, never returns drop/deny on `prompt.submit`, and never holds a message back.

WHAT IT SHOWS
1. ONE FIXED FIVE-PART STATUS ROW UNDER THE PROMPT
   Always the same five parts, in the same order:
   `Context ██████░░░░ 62%  ·  Cache ● 42m  ·  5h 45%, 2h 10m  ·  Week 38%  ·  Session $4.20`
   - Context: a 10-block fill bar (`█` / `░`) and whole percent.
   - Cache:
     - `● 42m` while warm (time left in the cache window, auto-measured 60 min or 5 min).
     - `● in use` while Claude is actively working (countdown pauses so it never shows stale numbers).
     - `◐ 4m 20s` when under 5 minutes left (cooling, counting down in 10-second steps).
     - `○ cold, rewrite 180k ($1.10)` once expired, showing estimated rewrite tokens and list-price cost.
     - `◆ kept to 3:40pm` while keep warm is active.
     - `○ none yet` before the first request.
   - 5h: percent of the 5-hour limit used and time until reset (`5h –` if unavailable or already reset).
   - Week: percent of the weekly limit used (`Week –` if unavailable or already reset).
   - Session: total session cost at API list prices (note clearly in reports that on a subscription this counts against plan limits, not a bill).
   - A sixth part appears ONLY while another active chat on this computer needs attention: `1 chat waiting on you` or `2 chats cooling`.

2. ONE-ROW ATTENTION BAND ABOVE THE PROMPT (QUIET UNTIL NEEDED)
   - Draw nothing above the prompt when everything is calm (never draw an empty row with a lone button — for example, 70–79% context with nothing else wrong draws no band).
   - Appear as one clean row ONLY when: a big chat (default [150k] tokens) is cooling or cold, context reaches [80]%+, a plan limit reaches [80]%+, keep warm is on, or a handoff is ready/running.
   - Show only useful buttons with single-key hotkeys:
     - `keep warm` (`1`) while a big chat is cooling; `stop warm` (`1`) while kept warm.
     - `handoff` (`h`) when context is 70%+ or a big chat is cold (while the band is shown).
     - `clear and continue` (`c`) once a handoff summary is ready.

3. ONE DOCKED SIDE PANEL (`/meter panel` AND `/board`)
   - Opens ONLY when I ask for it. Works cleanly on desktop, terminal, VS Code, and mobile (even narrow 24-column widths).
   - Top half (this chat): fill %, 20-block bar, token counts, expandable `▸ Show details` / `▾ Hide details`, cache status + `keep warm` button, "What's in it" category bars (Messages, System tools, Skills, System prompt, etc.), token tallies for This session / Last reply / Today (input, output, cache read, cache write, % from cache), and 5h + Weekly limits.
   - Bottom half (`All chats`): every open Claude Code chat on this computer sorted by urgency (waiting first, then working, then idle), showing state, context bar, cache timer, cost, running subagents, and a `keep warm` button for other big chats (delivered through the shared plugin store).

4. COMMANDS, SKILL, OPTIONS, AND THEME
   - `/meter`: short 6-line summary; `/meter full`: full report + today's totals + version; `/meter panel`: open side panel; `/meter debug`: diagnostic view (screens, status line, last problem, options, chat count); `/meter ttl 5|60|auto`, `/meter big 150k`, `/meter alerts on|off`.
   - `/keepwarm [hours|off]`: keep this chat's cache warm for [4 hours] by default (capped at 24h), sending a tiny `$.model.fork` ping shortly before expiry.
   - `/board`: opens the side panel on visual surfaces, or prints a clean text table where there is no screen.
   - `/handoff` and `/handoff continue`: runs a bundled `session-handoff` skill (structured chat-only summary with fixed headings), strips any preamble before `# Session Handoff`, saves a local markdown backup in my handoff folder, and lets `clear and continue` (or pressing `c`) run `/clear` and submit the handoff as the fresh chat's first prompt (falling back to filling the prompt box if submit fails).
   - Line under replies (`replyLine`, default [changes]): show a one-line meter with that reply's own cost under replies when context moved 5+ points or the cache was rewritten (`changes`), under every reply (`always`), or never (`off`). Do not repeat the session total on the reply line or cold band text.
   - Full report at start (`reportAtStart`, default [true]): post the full report once at session start as a local system note (only I see it; Claude does not read it).
   - Near-limit marks (`limitMarks`, default [false]): off by default; when turned on, show neutral labels `near 5h limit` at [94]% and `near weekly limit` at [96]%.
   - Handoff folder (`handoffFolder`, default empty -> `.claude/mods-data/context-meter/handoffs` in my user folder).
   - Include the [Forest] dark color theme (`themes/forest.json`) selectable via `/theme`.

PRIVACY AND SAFETY
- Everything stays on my computer: per-chat heartbeats, shared account limits, and daily token tallies in the mod's own plugin store, plus local handoff markdown backups.
- Support optional recording-mode masking (if `.claude/mods-data/recording.json` has `on: true`, mask chat labels and, in strict mode, hide dollar amounts as `$•••`).
- Never fail silently: if the store, UI, or usage call fails, keep the session running and record the error under "Last problem" in `/meter debug`.
- Tests use a fake clock, fake store, and fake env (`claude-code/testing`). They never touch my real settings, real sessions, or screen.

WHAT WE LEARNED BUILDING ONE (do these from the start)
- Skip `classic.SessionStart` hooks (they trigger engine "hook was skipped" notices when another plugin handles it first). Reset session id, cache timer, fill, and `lastRequestCtx` in `session.end` on both `clear` and `resume`, then schedule a one-shot 1.5-second refresh so the row updates right away.
- Before a chat's first reply, the engine may report `0%` with `0` tokens while still providing a category breakdown. Treat `0%` with `0` tokens as no reading yet, and estimate initial fill from the `kind === 'used'` breakdown categories until a real reading arrives.
- Plan limits belong to the account, not one chat: share the latest reading across chats via the plugin store, ignore expired reset windows, ignore future-dated timestamps (more than 1 minute ahead), and validate field types so corrupt records never break the row.
- Detect cold restarts against the previous main-loop request's input size (`lastRequestCtx`), not `S.ctx` (which a usage measurement can raise before a large file read), and skip the first request after compaction.
- In keep-warm pings, check that the reply actually answered (`!(reply.isAnswered === false && reply.reason !== 'empty-reply')`) and actually read the cache rather than rewriting it — failed API calls still carry a `usage` object and must turn keep warm off immediately.
- Keep cost numbers where they belong: reply cost on the under-reply line, rewrite estimate on the cold-cache text, and session total on the status row, `/meter`, panel, and `/board`.
- Clip long labels and waiting-for messages from other chats so malformed heartbeats never overflow a narrow 24-column panel.
- Include MIT licensing and credit Nate Herk's Cache Keeper (MIT) if adapting its pricing, formatting, privacy, or handoff modules.

BUILD ORDER (all of it by the end)
1. The fixed 5-part status row under the prompt, shared account limits, pre-reply breakdown estimate, and `/meter` + `/meter full` + `/meter debug`.
2. Prompt cache tracking (warm, in use, cooling in 10s steps, cold with rewrite cost), cold-restart detection, and `/keepwarm`.
3. The one-row attention band above the prompt (only when needed) and the under-reply line.
4. The docked side panel (`/meter panel`) and multi-chat heartbeat board (`/board` + sixth status-row part).
5. The `/handoff` workflow (`session-handoff` skill, local backup, `clear and continue`), the Forest theme, and full edge-case tests.

HOW TO WORK WITH ME
- Plain English, short answers. Pick sensible defaults and tell me what you picked; don't ask me technical questions.
- Short plan first, then build. No long research reports.
- If I mention a new idea, add it to the list instead of building it, unless I say "now".
- After each step, run `claude plugin validate` and `claude plugin test`, tell me plainly what you tested and what you couldn't, and tell me exactly what to do to see it (for example "start a new session" or "type /meter panel").

Start with step 1.
```

> [!IMPORTANT]
> **Want it all in one go?** Use [prompts/kickoff-all-in-one-go.txt](prompts/kickoff-all-in-one-go.txt) instead — it builds all 5 steps, runs `validate` and `test` on each one, and stops only when everything passes or a choice only you can make comes up.

## 6. 🧪 Try each step

After each step, try it yourself in a new Claude Code session. If it works, reply **"Works. Next step."** If something looks off, tell the AI what you did and what you saw.

### Step 1 · The five-part status row and `/meter`

Start a new session. Right under the prompt box, check that all five parts appear in order: `Context`, `Cache`, `5h`, `Week`, and `Session`. Type `/meter` for the short 6-line summary, `/meter full` for the full report, and `/meter debug` to confirm `Last problem: none`.

### Step 2 · Prompt cache timer and `/keepwarm`

Send a quick message and watch the cache switch to `Cache ● in use` while Claude works, then `Cache ● 1h` (or `5m`) once the reply finishes. Try `/keepwarm` and verify the row changes to `Cache ◆ kept to ...`, then turn it off with `/keepwarm off`.

### Step 3 · The attention band and reply line

Confirm the space above the prompt stays completely empty during normal work. When context reaches 80%+, a limit reaches 80%+, or a big chat starts cooling, one clean row appears above the prompt with only the useful buttons — and you can still type and send freely without any yes/no prompt.

<p align="center"><img src="docs/kit/attention-band.png" alt="The one-row attention band above the prompt: cooling cache with keep warm and handoff buttons, and handoff ready with clear and continue" width="760"><br><sub>The attention band shows only when something needs action, with single-key shortcuts on the right.</sub></p>

### Step 4 · Side panel (`/meter panel`) and all-chats board (`/board`)

Type `/meter panel` to open the docked side panel. Click **▸ Show details** to inspect per-category window percentages and plain-English token explanations. Open a second Claude Code chat in another window and check that both appear under **All chats** (and in `/board`).

<p align="center"><img src="docs/kit/side-panel.png" alt="Claude Code window with the docked Context meter side panel open on the right showing context fill, cache, categories, tokens, limits, and All chats" width="760"><br><sub>The docked side panel combines this chat's breakdown with every active chat on your computer.</sub></p>

### Step 5 · Handoff flow, commands, and Forest theme

Type `/handoff` to generate a structured summary and save a local markdown backup. Confirm the band shows `Handoff ready` with `clear and continue` (press `c` or type `/handoff continue`) to clear the chat and carry on cleanly. In a terminal, run `/theme` and try **Forest**.

<p align="center"><img src="docs/kit/commands-overview.png" alt="Preview of /meter, /keepwarm, /board, and /handoff command outputs" width="760"><br><sub>The four everyday commands at a glance. All sample projects and figures shown here are made up.</sub></p>

## 7. ✨ Make it your own

Once everything works, customize anything in plain words:

| You want | Say to the AI |
|---|---|
| Lower or higher big-chat threshold | Type `/meter big 100k` (or say: "Change the default big-chat threshold from 150k to 100k.") |
| Line under every reply (or never) | Type `/config`, open Context Meter's **Line under replies** option, and pick `always` or `off`, then `/reload-plugins`. |
| Turn on near-limit marks | Type `/config`, switch **Near-limit marks** on, then `/reload-plugins`. Or ask the AI to customize the 94% / 96% thresholds and wording. |
| Custom handoff backup folder | Type `/config` and set **Handoff folder** to any folder path on your computer. |
| Shorter default keep-warm timer | "Change the default `/keepwarm` duration from 4 hours to 2 hours." |
| Quieter multi-chat alerts | Type `/meter alerts off` to stop toast alerts for other chats while keeping the sixth row part. |
| Skip the start-of-session report | Type `/config`, switch **Full report at start** off, then `/reload-plugins`. |
| Different theme colors | "Edit `themes/forest.json` to make a calm ocean-blue palette with readable contrast." |
| Know exactly what's saved | "List every key this mod writes to `$.store` and every file it writes on disk." |

> [!TIP]
> Ask for one change at a time, run `claude plugin validate .` and `claude plugin test .`, and try it before asking for the next.

## 8. 🩹 When something goes wrong

Tell your AI app what you did and what you saw. These ready-made messages cover the snags we hit building version 1.0.0:

| What happens | Say to the AI |
|---|---|
| The row doesn't appear or hides behind `+1` | "Check that no other mod is pinning a status line or fighting over `context-meter`, run `/meter debug`, and tell me what `Status line set to` shows." |
| Commands got renamed to `/cm-meter` or `/cm-board` | "Another mod already claimed those command names. Check which plugins are enabled and disable the old copy of context-meter or cache-keeper." |
| A brand-new chat shows `0%` instead of system prompt + tools | "Treat `0%` with `0` tokens as no reading yet, and estimate initial fill from the `kind === 'used'` breakdown categories until the first reply." |
| After `/clear` or `/resume` the old fill and cache stay stuck | "Reset session id, cache timer, fill, and `lastRequestCtx` in `session.end` for both `clear` and `resume`, and trigger a 1.5-second refresh." |
| An extra "hook was skipped" message appears in new chats | "Remove any `classic.SessionStart` hook; handle startup in `session.start` and clear/resume in `session.end`." |
| Reading a big file into a warm chat falsely says `cache rewritten` | "Compare `cache_read_input_tokens` against the previous request's input size (`lastRequestCtx`), not `S.ctx`, so a big file read doesn't look like a cold restart." |
| `/keepwarm` stays green even after an API error | "Check `reply.isAnswered !== false` (or `reason === 'empty-reply'`) on `$.model.fork` pings; an API error still carries a `usage` object and must turn keep warm off." |
| The attention band shows at 75% with an empty message | "Never draw the `AbovePrompt` band when there are zero attention items and no handoff in progress; a lone button is not enough reason." |
| Something feels wrong and you aren't sure why | Type `/meter debug` and read `Last problem`. Then say: "`/meter debug` says the last problem was [what it says]. Fix it and add a test." |

## 9. 🛡️ Stay safe

- **Everything stays on your computer.** The mod has no external servers, no telemetry, and no analytics.
- **Keep-warm pings are explicit and opt-in.** The mod sends zero network requests unless you turn `/keepwarm` on, and stops automatically when the timer expires or if a ping fails or writes instead of reading the cache.
- **What it stores locally:** small per-chat heartbeats (`hb:<id>`), shared account limit readings (`limits`), today's token tallies (`day:YYYY-MM-DD`), and your `/meter` settings in Claude Code's plugin store, plus local handoff markdown backups in your handoff folder (default `~/.claude/mods-data/context-meter/handoffs`). You can delete any of them anytime.
- **Screen-recording privacy:** if `.claude/mods-data/recording.json` has `{ "on": true }`, chat labels on the board and toasts are automatically masked (`hooks/privacy.mjs`); with `{ "on": true, "strict": true }`, dollar figures display as `$•••`.
- **Safe tests:** `claude plugin test .` uses mocked clocks, mocked storage, and mocked environment variables — never your real settings or real sessions.
- **Only install mods you trust.** A plugin runs inside Claude Code. Read the code (or have your AI summarize it) before enabling it.

## 10. 🎁 Share it with a friend

Want to share your finished mod cleanly? Paste [prompts/share-it.txt](prompts/share-it.txt):

```text
Make a copy of my context meter mod that I can share with a friend. Build it in a separate folder and don't touch the copy I use.
- None of my data: no saved counts, no heartbeats, no handoff files, no logs, and none of my personal names or folder paths anywhere. Search the whole copy to prove it's clean.
- Keep neutral public defaults (for example, near-limit marks off by default) and include the MIT license file plus any third-party license notices.
- Package it as a plugin marketplace folder, with a short "How to add it" in plain words: how to add the marketplace and install the mod, that it needs Claude Code, how to see it (start a new session, then type /meter and /meter panel), and how to turn it off or remove it.
- Run `claude plugin validate` and `claude plugin test` on the clean copy, check that it installs cleanly in a fresh session, and tell me what you checked.
```

## 11. 📖 Words you'll hear

| Word | What it means |
|---|---|
| AI coding app | An AI app that can create files and run commands on your computer, not just chat — for example Antigravity, Claude Code, Codex, or Cursor. |
| Context window | The working memory of one chat (system prompt, tools, files read, and messages). When it fills up, the chat compacts or needs a handoff. |
| Prompt cache | Stored copy of your recent chat context so Claude can reuse it at ~1/10th the input token cost while warm (typically 5 min or 60 min). |
| Cold restart / rewrite | When a cache expires before your next message and Claude has to rewrite the conversation context into the cache again. |
| Keep warm (`/keepwarm`) | Sends a tiny fork ping just before your cache expires so a large active chat stays warm while you step away. |
| Handoff (`/handoff`) | Asks Claude to write a structured end-of-session summary (`session-handoff` skill), saves a local backup, and starts a fresh chat with it. |
| Status row | The single five-part line under the prompt box that stays in the same order throughout the session. |
| Attention band | The optional one-line strip above the prompt that appears only when something needs action. |
| Side panel (`/meter panel`) | A docked panel showing this chat's detailed breakdown and every active chat on your computer. |
| Plugin store (`$.store`) | Local storage inside Claude Code where the mod keeps heartbeats, shared limits, settings, and today's totals. |
| Marketplace | A GitHub repository or folder listing Claude Code plugins you can install with `/plugin install`. |

---

**License & credit:** Context Meter is released under the [MIT License](LICENSE) (`Copyright (c) 2026 petercarter19-hue`). Its prompt cache tracking, pricing math (`hooks/pricing.mjs`), formatting (`hooks/fmt.mjs`), recording-mode privacy masking (`hooks/privacy.mjs`), `skills/session-handoff/SKILL.md`, and ported keep-warm/board/handoff flows incorporate and adapt **Cache Keeper** by **Nate Herk** (MIT, [LICENSE-cache-keeper](LICENSE-cache-keeper)).
