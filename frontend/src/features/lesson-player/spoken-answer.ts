import { LiveNarrator } from "@/features/voice";
import { askLessonQuestion, type DeliveryContext, type LessonQuestionPurpose } from "@/lib/lesson-delivery-api";
import { streamAnswerSpeech } from "@/lib/voice-preview-api";

/**
 * Answers a mid-lesson question and has the teacher say the answer aloud, like a conversation. After a real
 * answer she asks "Did you get it now?" before the panel offers the microphone for the child's reply.
 * If playback fails, the panel can still show the written answer.
 */
export async function askAndSpeak(
  delivery: DeliveryContext, question: string, signal: AbortSignal,
  conversation: { question: string; answer: string }[] = [], purpose: LessonQuestionPurpose = 'question',
) {
  const reply = await askLessonQuestion(delivery, question, signal, conversation, purpose);
  if (reply.speech && !signal.aborted) {
    try {
      const narrator = new LiveNarrator();
      const playback = new Promise<void>(resolve => {
        const done = () => {
          signal.removeEventListener("abort", stop);
          resolve();
        };
        const stop = () => { narrator.cancel(); done(); };
        signal.addEventListener("abort", stop, { once: true });
        void narrator.speak("answer", "", { onPlaying: () => undefined, onCaption: () => undefined, onComplete: done },
          undefined, (speaking, onFrame) => streamAnswerSpeech(delivery, reply.text, reply.speech, speaking, onFrame))
          .catch(stop);
      });
      return { text: reply.text, checkUnderstanding: reply.check, playback };
    } catch {
      // An unavailable audio device still leaves an answer the child can read.
    }
  }
  return { text: reply.text, checkUnderstanding: reply.check };
}
