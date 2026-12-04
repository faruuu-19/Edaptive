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
    const numbers = numbersIn(trimmed);
    return numbers.length ? numbers.join(", ") : undefined;
  }
  if (method === "enter_repeated_addition") {
    const addends = numbersIn(trimmed);
    const total = numbersIn(extra?.total ?? "");
    return addends.length && total.length === 1 ? { addends, total: total[0] } : undefined;
  }
  return trimmed ? trimmed : undefined;
}
