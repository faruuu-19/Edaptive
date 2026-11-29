// Public API of the speech-input feature (Track C): a child's spoken answer turned into text on
// this computer. Other features use only these exports. Audio is never stored or logged.
export { SpeechAnswer } from './SpeechAnswer';
export { useSpeechToText } from './useSpeechToText';
export { SpeechToText } from './speech-to-text';
export type { SpeechToTextDeps } from './speech-to-text';
export { speechMessage } from './speech-state';
export type { SpeechState, SpeechStatus } from './speech-state';
