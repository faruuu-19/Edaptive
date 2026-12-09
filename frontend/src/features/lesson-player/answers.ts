import type { Answer } from "@/lib/lesson-delivery-api";

/** The numbers a child typed or said, in order: "3, 4 and 5" gives [3, 4, 5]. */
export function numbersIn(text: string): number[] {
  return (text.match(/-?\d+/g) ?? []).map(Number);
}

/** The payload the lesson runtime expects for each way of answering. */
export function answerFor(method: string, text: string, extra?: { total?: string }): Answer | undefined {
  const trimmed = text.trim();
  if (method === "sequence_tiles") {
    const numbers = numbersIn(trimmed);
    return numbers.length ? numbers : undefined;
  }
  if (method === "spoken_number_sequence" || method === "spoken_number_pair") {
    return trimmed || undefined;
  }
  if (method === "enter_repeated_addition") {
    const addends = numbersIn(trimmed);
    const total = numbersIn(extra?.total ?? "");
    return addends.length && total.length === 1 ? { addends, total: total[0] } : undefined;
  }
  return trimmed ? trimmed : undefined;
}

const QUESTION_START = /^(what|why|how|who|where|when|which|can|could|is|are|do|does|i don'?t|i do not|help|explain|tell me|say that|repeat)\b/i;
const SMALL_NUMBERS = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine',
  'ten', 'eleven', 'twelve', 'thirteen', 'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen'];
const TENS = ['twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety'];

function spokenNumbers(text: string): number[] | undefined {
  const words = text.toLowerCase().replace(/^(?:my answer is|i think it(?:'s| is)|the answer is)\s+/, '')
    .replace(/[.!]+$/, '').replace(/([a-z])-([a-z])/g, '$1 $2').split(/[\s,;]+/).filter(Boolean);
  const values: number[] = [];
  for (let i = 0; i < words.length; i++) {
    const word = words[i];
    if (word === 'and' && values.length && i < words.length - 1) continue;
    if (/^-?\d+$/.test(word) && Number.isSafeInteger(Number(word))) { values.push(Number(word)); continue; }
    const small = SMALL_NUMBERS.indexOf(word);
    if (small >= 0) { values.push(small); continue; }
    const tens = TENS.indexOf(word);
    if (tens < 0) return undefined;
    const ones = SMALL_NUMBERS.indexOf(words[i + 1]);
    if (ones > 0 && ones < 10) i++;
    values.push((tens + 2) * 10 + (ones > 0 && ones < 10 ? ones : 0));
  }
  return values.length ? values : undefined;
}

const choiceText = (text: string) => text.toLowerCase().trim().replace(/[.!]+$/, '');
const ONES = SMALL_NUMBERS.slice(1, 10).join('|');
const UNDER_HUNDRED = `(?:${SMALL_NUMBERS.join('|')}|(?:${TENS.join('|')})(?:[ -](?:${ONES}))?)`;
const SPOKEN_WHOLE = new RegExp(`^(?:one thousand|(?:${ONES}) hundred(?: (?:and )?${UNDER_HUNDRED})?)[.!]?$`, 'i');

/** Speech heard while a question waits for an answer: the answer it gives, or undefined if it sounds like
 *  the child is asking something instead (then it goes to the teacher as a question). */
export function spokenAnswer(methods: string[], said: string, options: { id: string; label: string; audio_label: string }[] = []):
  { method: string; payload: Answer } | undefined {
  const text = said.trim().replace(/’/g, "'");
  if (!text || text.endsWith("?") || QUESTION_START.test(text)) return undefined;
  const numbers = spokenNumbers(text);
  for (const method of methods) {
    if (method === 'sequence_tiles' && numbers) return { method, payload: numbers };
    if (method === 'spoken_or_typed_number') {
      if (numbers?.length === 1) return { method, payload: String(numbers[0]) };
      if (SPOKEN_WHOLE.test(text)) return { method, payload: text };
    }
    if (method === 'spoken_number_sequence' && numbers) return { method, payload: numbers };
    if (method === 'spoken_number_pair' && numbers?.length === 2) return { method, payload: numbers };
    if (['number_tiles', 'picture_or_word_choice', 'spoken_or_typed_choice', 'selection', 'visual_selection'].includes(method)) {
      const matches = options.filter(option => [option.id, option.label, option.audio_label].some(label =>
        typeof label === 'string' &&
        (choiceText(label) === choiceText(text) || (numbers?.length === 1 && choiceText(label) === String(numbers[0])))));
      if (matches.length === 1) return { method, payload: matches[0].id };
    }
  }
  return undefined;
}
