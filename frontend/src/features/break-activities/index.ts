// Public API of the break-activities feature (Track B pilot): the child's break between lessons, the parent's
// break settings and the parent's plain-language summary. Only activity ids and outcomes are ever saved.
export { BreakTime } from './BreakTime';
export { ActivityPreview } from './ActivityPreview';
export { BreakSettingsCard } from './BreakSettingsCard';
export { BreakParticipation } from './BreakParticipation';
export { breakWindow, minutesLeft, visibleOffers, REMINDER_MINUTES } from './break-flow';
export type { BreakLines, BreakWindow, Offer } from './break-flow';
