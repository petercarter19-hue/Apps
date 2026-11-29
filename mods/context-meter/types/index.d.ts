declare module 'claude-code' {
  interface PluginState {
    'context-meter': {
      /** Bumped whenever the band or the panel has something new to draw. */
      rev: number
    }
  }
}
