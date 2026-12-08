export type Scene = { folder: string; background: string; characters: { file: string; left: number; bottom: number; width: number }[]; window?: boolean };
const room = (folder: string, file: string, width = 30): Scene => ({ folder, background: 'learning-room.png', characters: [{ file, left: 49, bottom: 7, width }] });
const bedroom = (folder: string, file: string, width: number): Scene => ({ folder, background: 'bedroom.png', characters: [{ file, left: 53, bottom: 3, width }] });
export const ACTIVITY_SCENES: Record<string, Scene> = {
  ten_jumps: room('jumping', 'jumping.gif', 32),
  star_stretch: room('star-exercise', 'star-exercise.gif', 42),
  animal_walk: { folder: 'animal-walk', background: 'bedroom.png', characters: [{ file: 'frog-hop.gif', left: 41, bottom: 3, width: 34 }, { file: 'crawling.gif', left: 63.5, bottom: 3, width: 29 }] },
  march: bedroom('march-on-the-spot', 'marching.gif', 42),
  outdoor_play: { folder: 'play-outside', background: 'park.png', characters: [{ file: 'slide.gif', left: 60, bottom: 15, width: 49 }] },
  dancing: { folder: 'dancing', background: 'fitness-room.png', characters: [{ file: 'dancing.gif', left: 50, bottom: 7, width: 30 }] },
  colouring: room('coloring', 'coloring.gif'),
  drawing: room('drawing', 'drawing.gif'),
  puzzle: { folder: 'puzzle-solving', background: 'study-room.png', characters: [{ file: 'puzzle.gif', left: 50, bottom: 15, width: 36 }] },
  cycling: { folder: 'cycling', background: 'park-road.png', characters: [{ file: 'beckoning.gif', left: 26, bottom: 9, width: 24 }, { file: 'cycling.gif', left: 75, bottom: 9, width: 24 }] },
  breathing: bedroom('breathing', 'breathing.gif', 28),
  drink_water: { folder: 'drinking-water', background: 'kitchen.png', characters: [{ file: 'drinking-water.gif', left: 50, bottom: 5, width: 34 }] },
  look_far: { folder: 'looking-far-away', background: 'window.png', window: true, characters: [{ file: 'looking.gif', left: 48, bottom: 24.5, width: 92.3 }] },
};

export type StepTool = { kind: 'count'; target: number; label: string } | { kind: 'timer'; target: number; label: string };
/** Counts come from the reviewed activity instructions, not the animation's frame count. */
export function stepTool(id: string, step: number): StepTool | null {
  if (id === 'ten_jumps' && step === 1) return { kind: 'count', target: 10, label: 'Tap a number after each jump.' };

  if (id === 'star_stretch' && step === 2) return { kind: 'count', target: 5, label: 'Hold your star stretch and tap as you count to five.' };


  if (id === 'breathing' && step === 2) return { kind: 'count', target: 5, label: 'Breathe out slowly. Repeat your slow breath, then tap a number.' };
  if (id === 'look_far' && step === 2) return { kind: 'timer', target: 20, label: 'Look at something far away. The timer will count for you.' };
  return null;
}

export function nextCount(current: number, pressed: number, target: number) {
  return pressed === current + 1 && pressed <= target ? pressed : current;
}
