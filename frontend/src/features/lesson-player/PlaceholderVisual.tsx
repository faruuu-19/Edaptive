"use client";

import { pictureUrl, type DeliveryContext, type PublicTurn } from "@/lib/lesson-delivery-api";
import styles from "./lesson-player.module.css";

/**
 * Lesson pictures are future work. Until they exist, the card's own description of what the picture
 * will show is written out here, clearly labelled, with any approved picture files the lesson already has.
 */
export function PlaceholderVisual({ turn, delivery, activeStep }: { turn: PublicTurn; delivery: DeliveryContext; activeStep: number }) {
  const { visual } = turn;
  if (!visual.facts.length && !visual.steps.length && !visual.images.length) return null;
  return <aside className={styles.placeholder} aria-label="Picture coming later">
    <div className="row spread">
      <strong>{visual.title ? `Picture coming later: ${visual.title}` : "Picture coming later"}</strong>
      <span className={styles.previewBadge}>Preview</span>
    </div>
    {visual.images.length > 0 && <div className={styles.pictures}>
      {visual.images.map(token => (
        // eslint-disable-next-line @next/next/no-img-element -- a local, checked lesson picture; no image optimiser offline
        <img key={token} src={pictureUrl(delivery, token)} alt="" className={styles.picture} />
      ))}
    </div>}
    {visual.facts.length > 0 && <ul className={styles.facts}>{visual.facts.map(fact => <li key={fact}>{fact}</li>)}</ul>}
    {visual.steps.length > 0 && <ol className={styles.steps}>
      {visual.steps.map((step, i) => <li key={`${i}-${step}`} className={i === activeStep ? styles.activeSentence : ""}>{step}</li>)}
    </ol>}
  </aside>;
}
