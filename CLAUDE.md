# Apps: Claude Code mods

This repository is a Claude Code plugin marketplace (`.claude-plugin/marketplace.json`, name `apps`) holding the mods, each in its own folder under `mods/`. The apps and skills in the other folders mostly have their own `CLAUDE.md`; this file covers the mods. A mod is a plugin of function hooks: a TypeScript or JavaScript module the engine loads and calls through `$`, the engine interface.

Many people who use these mods are not programmers, and many work on Windows in the Claude desktop app and PowerShell. Explain in plain words, give exact commands to paste, and say what they will see.

## The mods

| Mod | Version | What it does |
| --- | --- | --- |
| `context-meter` | 1.0.0 | One row for the whole chat: context fill, prompt cache countdown, 5-hour and weekly limits and session cost, plus an attention band, a side panel and a Forest theme in `themes/forest.json`. Its own `README.md` and `AGENTS.md` are the current detail. |
| `done-ping` | 0.3.0 | After a main-loop reply of `minSeconds` (default 60) or more: a toast, `$.ui.notify`, and one soft chime (`$.audio.play` on macOS, PowerShell `Media.SoundPlayer` on Windows, detected by `OS=Windows_NT`). `/done-ping` sends a test. |
| `mood-strip` | 0.8.2 | A full-width colored strip above the prompt: what Claude is doing or thinking, its last steps and the plan, colored by how the session is going. Its own `README.md` is the current detail. |
| `todo-panel` | 0.1.0 | A to-do list kept in `$.store` (key `items`), shown in a pane, driven by `/todo` and by two tools Claude calls when asked (`mcp__todo-panel__add`, `mcp__todo-panel__list`). |

Each mod folder holds `.claude-plugin/plugin.json`, `hooks/hooks.json` (one module path), `hooks/register.ts`, `.tsx` or `.mjs`, a `types/index.d.ts` contract when it keeps `$.state` values, a `README.md`, and `tests/*.test.ts(x)`.

## Working on a mod

The API's authority is the declaration file the engine writes beside a loaded mod, `<mod>/.claude-plugin/types/claude-code/index.d.ts` (ignored by git), and the `plugin-authoring` skill. Load that skill before changing a mod.

Check every change before committing (in PowerShell, `claude` is `claude.cmd`; see Windows below):

```
claude.cmd plugin validate <mod folder>
claude.cmd plugin test <mod folder>
```

`mods/mood-strip` is the one mod with a `tsconfig.json`, so for it also run `npx tsc -p mods/mood-strip`.

`plugin validate` on the repository root checks the marketplace too.

### Seeing a change without restarting

An installed plugin only changes after `plugin update` and a restart. While developing, load the mod from this folder instead, which hot-reloads each save when the turn ends:

1. Turn off the installed copy, so it does not run twice: `claude.cmd plugin disable context-meter@apps`
2. Start Claude Code on the folder: `claude.cmd --plugin-dir C:\path\to\apps\mods\context-meter` (repeat `--plugin-dir` for several). A session the desktop app starts reads the same folders from the `CLAUDE_CODE_PLUGIN_DIRS` environment variable (absolute paths, separated by `;` on Windows).
3. When done, `claude.cmd plugin enable context-meter@apps` and release as below.

### Releasing

1. Bump `version` in the mod's `plugin.json` (and `VERSION` in `mods/context-meter/hooks/register.mjs`, which `/meter full` and `/meter debug` print).
2. Update the mod's `README.md`, and the table in the root `README.md` and `marketplace.json` when a mod is added or its summary changes.
3. Validate and test as above, commit, push to `main`.
4. On your computer: `claude.cmd plugin marketplace update apps`, then `claude.cmd plugin update <mod>@apps`, then fully restart the app. A new mod: `claude.cmd plugin install <mod>@apps`.

## What the engine allows (learned building these)

- A helper that takes `$` must be a top-level function declaration (or a const bound to one), never a closure inside `register`: the module does not load otherwise.
- `turn.complete` returning `{ ...result, text }` with a different text shows that text under the answer; the transcript is not rewritten. That text is plain (no hover, no clicks).
- `$.session.append({ message: { type: 'system', content: [{ type: 'text', text }] } })` adds a notice the person sees and the model never reads (no context cost). A `session.append` hook in a test must call `next(e)`.
- `$.state` survives a reload and `session.start` runs again on each reload, so a once-per-session action keeps a flag in state (context-meter's `reported`).
- Hover: a keyed `Box` scopes hover for what is beneath it; a hidden `Box` (`display: 'none'`, `hover: { display: 'flex' }`) must not carry a key of its own, or the tree is refused. Whether a surface draws hover is the surface's business; clicks (`Button` `onPress`) always reach the mod, so use a click for anything the person must be able to open.
- On the desktop app, raw hex colors on `Box`/`Text` are not painted (a white bar); theme keys are. An `Svg` paints exact colors: give it `width={4000}` and an inner `style="width:100%"` to fill the row. Redrawing an `Svg` every second flashes, so redraw only on change and fade with SMIL `<animate>` (a negative `begin` resumes mid-fade). A `Button` holds only text, not an `Svg`, and a `PromptHint` button was not clickable on desktop.
- Right-click is only reachable through a `Client` element's surface module, which the desktop app does not run. Do not promise right-click.
- `$.audio.play` plays only on macOS. `$.ui.notify` writes through terminal channels (iTerm2, kitty, Ghostty, the bell); in the desktop app the toast is what shows.
- `$.process.run` runs a program on the host (no shell), which is how done-ping plays sound on Windows.
- A cloud session viewed in the app may have no surface attached (`$.session.surfaces()` empty), so panes, bands and the status line do not show there; command output and the line under replies do.
- A mod's tools are deferred behind ToolSearch by default, which keeps them out of the context until used.

## Windows

- PowerShell refuses `claude` (the npm `claude.ps1` shim) while scripts are disabled. Use `claude.cmd`, or Command Prompt, or `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` if you choose to.
- Install scope is `user`, so the desktop app's local sessions load what the terminal installs.
