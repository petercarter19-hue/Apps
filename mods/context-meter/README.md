# context-meter

One Claude Code mod for the whole chat: how full the context window is, whether the prompt cache is warm, your 5-hour and weekly limits, and what the session has cost. It only shows. It never asks before a send and never holds a message back.

> [!NOTE]
> **Made with Claude Code, works with any AI app.** Built with Claude Code; you can use any AI coding app you like to build or customize your own copy, for example Antigravity, Codex or Cursor — the messages and steps in the kit are the same. The mod itself runs inside Claude Code (the desktop app or the terminal).

![Context Meter 1.0.0: the five-part status row under the prompt showing Context fill, Cache countdown, 5-hour limit and reset, Weekly limit, and Session cost](docs/context-meter.png)

Version 1.0.0 joins two mods into one: Context Meter (the fill meter, what fills the window, tokens by kind, and the Forest theme) and Cache Keeper by Nate Herk (cache state and countdown, rewrite cost, keep warm, the all-chats board, and session handoff).

## The row under the prompt

Always the same five parts, in the same places:

```
Context ██████░░░░ 62%  ·  Cache ● 42m  ·  5h 45%, 2h 10m  ·  Week 38%  ·  Session $4.20
```

| Part | What it says |
|---|---|
| Context | The 10-block fill bar and percent |
| Cache | `● 42m` warm with time left · `◐ 4m 20s` cooling, in ten-second steps · `○ cold, rewrite 180k ($1.10)` · `● in use` while Claude works · `◆ kept to 3:40pm` while keep warm is on |
| 5h | Percent of the 5-hour limit used and the time until it resets. Optional near-limit mark at 94% (`near 5h limit`, off by default) |
| Week | Percent of the weekly limit used. Optional near-limit mark at 96% (`near weekly limit`, off by default) |
| Session | What the chat has cost at list prices. On a subscription this counts against your limits; it is not a bill |

A sixth part appears only while another chat on your computer needs you: `1 chat waiting on you` or `2 chats cooling`.

## The band above the prompt

One row, and only while something needs attention: a big chat's cache is about to go cold or already is, the context is 80% full or more, a limit is at 80% or more, keep warm is active, or a handoff is ready. Buttons appear only when they are useful:

- **keep warm** (press `1`) while a big chat is cooling, **stop warm** while it is kept.
- **handoff** (press `h`) once the context passes 70% or a big chat has gone cold.
- **clear and continue** (press `c`) once a handoff is ready.

## Commands

| Command | What it does |
|---|---|
| `/meter` | A few short lines: context, cache, limits, top categories, tokens, cost |
| `/meter full` | The whole report, including today's totals and the installed version |
| `/meter panel` | The side panel: this chat, then every chat on this machine |
| `/meter ttl 5\|60\|auto`, `/meter big 150k`, `/meter alerts on\|off` | Change cache window override, big-chat threshold, or other-chat alerts |
| `/meter debug` | What the meter sees (attached screens, status line, last problem, options) |
| `/board` | Every chat on this machine: state, context, cache, cost |
| `/keepwarm [hours\|off]` | Keep this chat's cache warm (4 hours by default). Each ping is a small model request |
| `/handoff`, `/handoff continue` | Write a structured handoff, then clear this chat and carry on with it |

Includes the **Forest** color theme (`themes/forest.json`). In a terminal, run `/theme` and pick **Forest**.

## Options

Configure in `/config` or via `claude plugin configure context-meter@apps`, then `/reload-plugins`:

- **Line under replies** (`replyLine`, default `changes`): show the one-line meter under a reply only when context moved 5+ points or the cache was rewritten (`changes`), under every reply (`always`), or never (`off`).
- **Full report at start** (`reportAtStart`, default `true`): show the full report once at the start of a session (only you see it; Claude does not read it).
- **Near-limit marks** (`limitMarks`, default `false`): when enabled, shows `near 5h limit` at 94% of the 5-hour window and `near weekly limit` at 96% of the weekly window.
- **Handoff folder** (`handoffFolder`, default empty): where handoff copies are saved. Empty saves them under `.claude/mods-data/context-meter/handoffs` in your user folder.

## Install

In a Claude Code session (one-step install on Claude Code 2.1.275+):

```
/plugin install context-meter --marketplace petercarter19-hue/apps
```

Or add the marketplace once and install:

```
/plugin marketplace add petercarter19-hue/apps
/plugin install context-meter@apps
```

From a shell:

```
claude plugin marketplace add petercarter19-hue/apps
claude plugin install context-meter@apps
```

In the Claude desktop app: click **+** next to the prompt box, then **Plugins**, **Add marketplace** with `petercarter19-hue/apps`, then **Add plugin** and pick **context-meter**.

## Where the data lives

Everything stays on your computer. Each chat keeps a small heartbeat, shared account limit readings, and the day's token totals in the mod's own plugin store, and handoff copies go to your handoff folder. The only network requests the mod ever makes are keep-warm pings (`$.model.fork`), and only while you explicitly have `/keepwarm` turned on.

## Build your own

You don't need to write any code. The kit walks you through building your own version with AI, step by step:

| | |
|---|---|
| [KIT.md](KIT.md) | The build-it-yourself kit: what you need, setup, options, each step, making it your own, fixing problems, staying safe |
| [docs/build-it-yourself-kit.pdf](docs/build-it-yourself-kit.pdf) | The same kit, ready to print |
| [prompts/](prompts/) | Every message to paste, in [the order to send them](prompts/README.md) |
| [hooks/](hooks/), [skills/](skills/), [themes/](themes/), [types/](types/), [tests/](tests/) | The finished code, handoff skill, Forest theme, and 50 automated tests |
| [AGENTS.md](AGENTS.md) | Notes your AI coding app reads to check and test the code (`CLAUDE.md` and `GEMINI.md` point to it) |

Every lesson from building version 1.0.0 is already built into the kickoff prompt so your first build goes smoothly.

## License and credit

- Context Meter is licensed under the [MIT License](LICENSE) (`Copyright (c) 2026 petercarter19-hue`).
- The prompt cache countdown, rewrite-cost pricing, keep warm, all-chats board, recording-mode privacy masking, and session handoff workflow incorporate and adapt **Cache Keeper** by **Nate Herk** (also MIT, see [LICENSE-cache-keeper](LICENSE-cache-keeper)): specifically `hooks/pricing.mjs`, `hooks/fmt.mjs`, `hooks/privacy.mjs`, `skills/session-handoff/SKILL.md`, and ported cache/board/handoff logic in `hooks/register.mjs`.
