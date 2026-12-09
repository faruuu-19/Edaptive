"use client";

import { useEffect, useState } from "react";
import { statusMessage, useDeviceInput } from "@/features/device-input";
import { SpeechAnswer } from "@/features/speech-input";
import type { Answer, TurnControl } from "@/lib/lesson-delivery-api";
import { answerFor, spokenAnswer } from "./answers";
import styles from "./lesson-player.module.css";

/** Answers a grown-up judges: the child answers out loud or on paper and nothing is recorded here. */
export const HUMAN_REVIEW = new Set(["adult_observation", "spoken_human_review", "written_work_human_review"]);
const TILES = new Set(["number_tiles", "picture_or_word_choice", "spoken_or_typed_choice", "selection", "visual_selection"]);
const SPOKEN = new Set(["spoken_or_typed_number", "spoken_or_typed_choice", "spoken_number_sequence", "spoken_number_pair"]);

const INSTRUCTIONS: Record<string, string> = {
  spoken_or_typed_number: "Say or type the number.",
  sequence_tiles: "Type the numbers in order, with commas between them.",
  spoken_number_sequence: "Say or type the numbers in order.",
  spoken_number_pair: "Say or type just the two numbers you picked.",
  enter_repeated_addition: "Type the numbers you add, then the total.",
  typed_text: "Type your answer.",
};

type Props = {
  control: TurnControl;
  studentId?: string;
  busy: boolean;
  onAnswer: (method: string, payload: Answer) => void;
  onBusy: (busy: boolean) => void;
};

export function AnswerPanel({ control, studentId, busy, onAnswer, onBusy }: Props) {
  const method = control.capture_method;
  const [text, setText] = useState("");
  const [total, setTotal] = useState("");
  const [usingMic, setUsingMic] = useState(false);
  const mic = useDeviceInput("microphone", usingMic && studentId ? studentId : null);
  const { start: startMic, stop: stopMic } = mic;
  useEffect(() => { if (usingMic) startMic(); return () => stopMic(); }, [usingMic, startMic, stopMic]);

  if (HUMAN_REVIEW.has(method)) {
    const how = method === "written_work_human_review" ? "Show your work to a grown-up." : "Tell a grown-up your answer.";
    return <section className={`card ${styles.answer}`} aria-label="Your answer">
      <p className={styles.answerPrompt}>{how}</p>
      <button className="btn btn-primary" disabled={busy} onClick={() => onAnswer(method, null)}>I have answered</button>
    </section>;
  }

  if (TILES.has(method) && control.options.length) {
    return <section className={`card ${styles.answer}`} aria-label="Choose your answer">
      <p className={styles.answerPrompt}>Choose your answer.</p>
      <div className={styles.tiles} role="group">
        {control.options.map(option => <button key={option.id} className={`btn ${styles.tile}`} disabled={busy}
          aria-label={option.audio_label || option.label} onClick={() => onAnswer(method, option.id)}>{option.label}</button>)}
      </div>
    </section>;
  }

  const payload = answerFor(method, text, { total });
  const send = (event?: React.FormEvent) => {
    event?.preventDefault();
    if (payload === undefined || busy) return;
    onAnswer(method, payload);
  };

  return <section className={`card ${styles.answer}`} aria-label="Your answer">
    <p className={styles.answerPrompt}>{INSTRUCTIONS[method] ?? "Type your answer."}</p>
    {SPOKEN.has(method) && studentId && usingMic && mic.status === "active"
      ? <SpeechAnswer studentId={studentId} micStream={mic.stream} label="Your answer" submitLabel="Send answer"
        onSubmit={heard => {
          const spoken = spokenAnswer([method], heard, control.options)?.payload ?? answerFor(method, heard);
          if (spoken !== undefined) onAnswer(method, spoken);
          setUsingMic(false);
        }} />
      : <form className="stack" onSubmit={send}>
        <label className="field">{method === "enter_repeated_addition" ? "Numbers you add" : "Your answer"}
          <input className="input" value={text} autoComplete="off" disabled={busy}
            inputMode={method === "typed_text" || SPOKEN.has(method) || method === "sequence_tiles" ? "text" : "numeric"}
            onFocus={() => onBusy(true)} onBlur={() => onBusy(false)} onChange={e => setText(e.target.value)} />
        </label>
        {method === "enter_repeated_addition" && <label className="field">Total
          <input className="input" value={total} inputMode="numeric" autoComplete="off" disabled={busy}
            onFocus={() => onBusy(true)} onBlur={() => onBusy(false)} onChange={e => setTotal(e.target.value)} />
        </label>}
        <div className="row">
          <button className="btn btn-primary" disabled={busy || payload === undefined}>Send answer</button>
          {SPOKEN.has(method) && studentId && <button type="button" className="btn" disabled={busy} onClick={() => setUsingMic(true)}>Say it instead</button>}
        </div>
      </form>}
    {usingMic && mic.status !== "active" && mic.status !== "idle" && mic.status !== "checking_consent"
      && <p className="notice" role="status">{statusMessage("microphone", mic.status).title} You can type instead.</p>}
  </section>;
}
