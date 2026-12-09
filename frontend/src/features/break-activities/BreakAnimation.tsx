import { useState } from 'react';
import type { Offer } from './break-flow';
import styles from './break-activities.module.css';

const scenes: Readonly<Partial<Record<string, string>>> = {
  ten_jumps: 'jumping',
  star_stretch: 'star-exercise',
  animal_walk: 'animal-walk',
  march: 'march-on-the-spot',
  dancing: 'dancing',
  colouring: 'coloring',
  drawing: 'drawing',
  puzzle: 'puzzle-solving',
  cycling: 'cycling',
  outdoor_play: 'play-outside',
  breathing: 'breathing',
  drink_water: 'drinking-water',
  look_far: 'looking-far-away',
};

export function BreakAnimation({ activity }: { activity: Offer }) {
  const [playing, setPlaying] = useState(false);
  const scene = Object.hasOwn(scenes, activity.id) ? scenes[activity.id] : undefined;
  if (!scene) return null;

  return <div className={styles.animation}>
    <button className="btn" type="button" onClick={() => setPlaying(!playing)}>
      {playing ? 'Stop animation' : 'Play animation'}
    </button>
    {playing && <iframe
      className={styles.scene}
      src={`/break-animations/${scene}/index.html`}
      title={`${activity.title} animation`}
      sandbox=""
      tabIndex={-1}
    />}
  </div>;
}
