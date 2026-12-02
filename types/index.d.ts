/** Was die Statuszeile über dem Prompt zeigt. */
export type VoiceStatus = 'off' | 'setup' | 'loading' | 'idle' | 'listening' | 'thinking' | 'speaking' | 'muted' | 'error'

export type VoiceView = {
  status: VoiceStatus
  /** live mitgeschriebene Teil-Abschrift, solange der Nutzer spricht */
  heard: string
  /** zuletzt erkannte Äußerung */
  last: string
  /** Sprache der letzten Äußerung: 'de', 'en' oder '' */
  lang: string
  /** Sprechende bis erster Ton der letzten Antwort von Claude, in ms */
  latencyMs: number | null
  /** Sprechende bis erster Ton überhaupt (auch Quittung), in ms */
  firstSoundMs: number | null
  /** Mikrofonpegel 0 bis 1 */
  level: number
  /** Hinweis oder Fehler */
  message: string
  /** Erkennung und Stimme, wie die Engine sie meldet */
  engine: string
}

declare module 'claude-code' {
  interface PluginState {
    'agent-voice-2': { view: Shaped<VoiceView> }
  }
}
