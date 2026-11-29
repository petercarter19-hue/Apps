# Claude Code mods

Small add-ons that change how Claude Code looks and behaves. You install them from this repository's plugin marketplace, and you don't write any code.

| Mod | What it does |
| --- | --- |
| [context-meter](context-meter/) | One calm row under the prompt showing context fill, prompt cache countdown (warm, cooling, cold with rewrite cost, or kept warm), 5-hour and weekly limits, and session cost — plus a quiet attention band above the prompt, a side panel with every chat on your PC (`/meter panel`), `/meter`, `/keepwarm`, `/board`, `/handoff`, and a Forest color theme. Never asks before a send. Includes a [build kit](context-meter/KIT.md). |
| [mood-strip](mood-strip/) | A full-width colored strip above the prompt that shows how the session is going: what Claude is doing or thinking right now, a trail of its last steps, and the plan's progress as dots. It changes color for working, waiting on you, wins, bumpy, stuck and done, fading slowly between them, and greets you by time of day when idle. `/mood demo` plays made-up scenes. |
| [done-ping](done-ping/) | A notification and a chime when Claude finishes a long task. `/done-ping` sends a test. |
| [todo-panel](todo-panel/) | A to-do list in a side panel that remembers between sessions. `/todo <text>` adds, `/todo done <n>` ticks off. |

## Install

In the Claude desktop app (Code tab, a local session): click + next to the prompt box, then Plugins, Add marketplace with `petercarter19-hue/apps`, then Add plugin and pick each mod you want.

At the prompt of a Claude Code terminal session, add the marketplace once (it is named `apps`), then install the mods you want:

```
/plugin marketplace add petercarter19-hue/apps
/plugin install context-meter@apps
/plugin install mood-strip@apps
/plugin install done-ping@apps
/plugin install todo-panel@apps
```

## License

[MIT](../LICENSE): use them, change them, share them.
