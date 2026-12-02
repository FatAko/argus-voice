/** What the status line above the prompt shows. */
export type VoiceStatus = 'off' | 'setup' | 'loading' | 'idle' | 'listening' | 'thinking' | 'speaking' | 'muted' | 'error'

export type VoiceView = {
  status: VoiceStatus
  /** partial transcript, written live while the user speaks */
  heard: string
  /** the last recognized utterance */
  last: string
  /** language of the last utterance: 'de', 'en' or '' */
  lang: string
  /** end of speech to the first sound of Claude's last reply, in ms */
  latencyMs: number | null
  /** end of speech to the first sound of any kind (acknowledgement included), in ms */
  firstSoundMs: number | null
  /** microphone level, 0 to 1 */
  level: number
  /** notice or error */
  message: string
  /** recognition and voice, as the engine reports them */
  engine: string
}

declare module 'claude-code' {
  interface PluginState {
    'argus-voice': { view: Shaped<VoiceView> }
  }
}
