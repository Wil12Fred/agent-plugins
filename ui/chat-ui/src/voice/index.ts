/* Voice mode: talk with the chat hands-free. The hook that gives the loop the microphone and the
 * speaker (`useVoice`), and the bar that takes the composer's place (`VoiceBar`). The app gives the
 * server's side (`VoiceApi`, or an `Ear` of its own), its words (`VoiceTexts`) and its choices
 * (`VoiceOptions`). What an app uses, and no more: the detector and the loop's insides are imported
 * by their path (`chat-ui/src/voice/logic`) by whoever tests against them. */

export { announcedFor, meterShare, mustCheck, sentencesOf, stateLine, VOICE_ENGLISH, type Paused, type Phase, type Vad, type VoiceControl, type VoiceOptions, type VoiceTexts } from "./logic";
export { clipEar, NO_RECORDING, NOTHING_HEARD, type BargeMode, type Clip, type CutWhy, type Ear, type EarVoice, type Heard, type Mic, type Reading, type SendMeta, type VoiceApi, type VoiceError, type VoiceLoop, type VoiceState } from "./loop";
export { askingForMicrophone, microphoneAllowed, useMic, useVoice, type UseVoiceProps, type Voice } from "./use-voice";
export { VoiceBar, type VoiceBarProps } from "./VoiceBar";
