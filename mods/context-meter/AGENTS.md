# Notes for the AI building this mod

This folder is a finished, working Claude Code mod (`context-meter` 1.0.0): a plain `.mjs` hooks plugin (`hooks/register.mjs`) that displays one consistent five-part status row under the prompt, a one-row attention band above the prompt only when something needs attention, a docked side panel (`/meter panel`), and `/meter`, `/keepwarm`, `/board`, and `/handoff` commands plus the `session-handoff` skill and `Forest` theme. It runs inside Claude Code (the desktop app or the terminal). The person you are helping may never have coded, so use plain words, short answers, and sensible defaults, and tell them what you picked.

## Files

- `.claude-plugin/plugin.json`: plugin manifest (`name`, `version`, `description`, `author`, `types`, `license`, `userConfig`).
- `hooks/hooks.json`: points to `./register.mjs`.
- `hooks/register.mjs`: main hooks module (`VERSION` here must match `plugin.json`).
- `hooks/pricing.mjs`, `hooks/fmt.mjs`, `hooks/privacy.mjs`: list-price cost math, formatting helpers, and recording-mode privacy masking (from Cache Keeper by Nate Herk, MIT).
- `skills/session-handoff/SKILL.md`: structured chat-only end-of-session handoff skill (from Cache Keeper by Nate Herk, MIT).
- `themes/forest.json`: Forest dark color theme.
- `types/index.d.ts`: declares the `context-meter.rev` state atom.
- `tests/meter.test.ts` and `tests/break.test.ts`: automated hook and UI tests (50 tests total).
- `LICENSE` and `LICENSE-cache-keeper`: MIT licenses for Context Meter and Nate Herk's Cache Keeper.

## Check and test

From this folder:

```
claude plugin validate .
claude plugin test .
```

`validate` warns that `CLAUDE.md` at the plugin root is not loaded as project context. That is expected: `CLAUDE.md` and `GEMINI.md` exist for AI coding apps opened in this folder, not for the installed plugin.

Every test must pass before installing or swapping in a change. Tests use `claude-code/testing` with `mock.clock`, `mock.store`, and `mock.env` — they never touch real settings, real sessions, or the screen.

## To see it while building

Load the folder as a development mod while iterating, and disable any previously installed copy of `context-meter` (or separate cache-keeper plugins) so two mods do not fight over `/meter`, `/keepwarm`, `/board`, `/handoff`, `session-handoff`, or band hotkeys (`1`, `c`, `h`). Start a new session to see the updated row, and run `/meter debug` to confirm the running version and status line.

## Rules learned building version 1.0.0

- **Never ask before a send:** `prompt.submit` only names the chat on the board and clears a stale waiting handoff. Never call `ui.ask`, never return `drop` or `deny`, and never hold a message back.
- **Keep the five-part row fixed:** Always render the same five parts in the same order:
  `Context ██████░░░░ 62%  ·  Cache ● 42m  ·  5h 45%, 2h 10m  ·  Week 38%  ·  Session $4.20`
  When limits are missing or their reset window has already passed, show `5h –` / `Week –` rather than dropping the part or displaying stale numbers. Only append a sixth part when another active chat on the machine needs attention (`1 chat waiting on you` or `2 chats cooling`).
- **Keep costs in their approved places:** The line under a reply shows that reply's own cost; the cold-cache text shows the estimated rewrite cost; the session total lives on the status row, `/meter`, the panel, and `/board` (not repeated on the reply line or cold band text).
- **Attention band stays quiet until needed:** Draw the `AbovePrompt` band only when there is a real attention item (big chat cooling/cold, context >= 80%, limit >= 80%, keep warm active, or handoff ready/running). Never draw an empty row with a lone button (for example, context 70–79% with nothing else wrong draws no band).
- **One redraw atom:** Bump `rev` (`atom({ plugin: 'context-meter', key: 'rev' }, 0)`) and call `$.ui.invalidate('ui.render')` whenever the band or panel changes.
- **No `classic.SessionStart` hook:** Skipping `classic.SessionStart` avoids engine "hook was skipped" notices when another plugin handles it first. Handle `/clear` and `/resume` in `session.end` by resetting cache clock, session id, fill, and `lastRequestCtx`, then scheduling a one-shot refresh (`1500ms`) so the fresh chat updates right away.
- **Pre-reply context estimate:** Before the first reply, the engine may report `percent: 0, tokens: 0` with a breakdown of what is already in the window (system prompt, tools, skills). Do not treat `0%` with `0` tokens as a real reading; sum the `kind === 'used'` breakdown categories until a real reading arrives.
- **Share account limits safely across chats:** Plan limits belong to the account, not one chat. Save the latest reading in `$.store` under `limits` and let a new chat adopt a newer reading, but reject future-dated timestamps (`savedAt > now + MIN`), ignore expired reset windows, and type-check every field so corrupt store records never break the row.
- **Measure cold restarts accurately:** Compare `cache_read_input_tokens < 0.5 * S.lastRequestCtx` (the previous main-loop request's input size, not `S.ctx`, which `session.measure` may have raised for a new large file read). Skip the first request after compaction (`justCompacted`).
- **Verify keep-warm pings:** Check `reply && reply.usage && !(reply.isAnswered === false && reply.reason !== 'empty-reply')`. API error results can still carry an empty `usage` object; treat failed pings or pings that write instead of reading as cache loss and turn keep warm off with a clear toast.
- **Neutral public defaults:** `limitMarks` defaults to `false` (`given.limitMarks === true`). When enabled, show neutral labels (`near 5h limit` at 94%, `near weekly limit` at 96%).
- **Handoff capture and continuation:** When `/session-handoff` runs (from the band button, `/handoff`, or Claude calling the skill), strip any preamble before `# Session Handoff`, save a local backup in `handoffFolder` (or `~/.claude/mods-data/context-meter/handoffs`), and let `clear and continue` (or `/handoff continue`) run `/clear` and submit the handoff as the new chat's first prompt (falling back to `prompt.fill` if submit fails).
- **Never fail silently:** Wrap store, UI, and usage calls defensively so a broken store or narrow surface never blocks a turn, and record the last error for `/meter debug`.
- **Credit & licenses:** Keep `LICENSE` (MIT) and `LICENSE-cache-keeper` (MIT, Nate Herk) intact.

## Rules for working

- **Build changes in a copy** and swap them in only when `claude plugin validate .` and `claude plugin test .` pass.
- **One change at a time:** Test each change before starting the next. See `KIT.md` section 7 ("Make it your own") for safe customization patterns.
