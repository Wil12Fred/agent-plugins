/* Voice mode: talk with the chat hands-free. The loop (`VoiceLoop`), the hook that gives it the
 * microphone and the speaker (`useVoice`), and the bar that takes the composer's place (`VoiceBar`).
 * The app gives the server's side (`VoiceApi`, or an `Ear` of its own), its words (`VoiceTexts`) and
 * its choices (`VoiceOptions`). */

export * from "./logic";
export * from "./loop";
export { askingForMicrophone, BARGE_BY_VOICE, microphoneAllowed, NEVER_STARTED_MS, useMic, useVoice, type UseVoiceProps, type Voice } from "./use-voice";
export { VoiceBar, type VoiceBarProps } from "./VoiceBar";
