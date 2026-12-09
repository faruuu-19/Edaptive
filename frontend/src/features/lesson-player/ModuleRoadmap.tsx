import { useState } from 'react';
import type { LearningProgress, MathsModule, SubjectProgress } from '@/lib/lesson-delivery-api';
import subjectUnits from '@/lib/subject-units.json';
import styles from './module-roadmap.module.css';

function StateMark({ complete }: { complete: boolean }) {
  return <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {complete ? <path d="m5 12 4 4L19 6" /> : <><rect x="5" y="10" width="14" height="11" rx="3" /><path d="M8 10V7a4 4 0 0 1 8 0v3" /></>}
  </svg>;
}

export type PathSubject = 'math' | 'science' | 'english';
const SUBJECT = { math: 'Maths', science: 'Science', english: 'English' } as const;
// Every Science and English unit of each grade, from the curriculum (titles only).
const UNITS = subjectUnits as unknown as Record<'science' | 'english', Record<string, { module: number; title: string | null }[]>>;

/** This subject's saved progress: the Maths sequence, or one of the other subjects' paths. */
export function subjectProgress(progress: LearningProgress | null, grade: number, subject: PathSubject): SubjectProgress | null {
  if (progress?.grade !== grade) return null;
  return subject === 'math' ? progress : progress.subjects?.[subject] ?? null;
}

/** The modules (Science: units) a path shows, in order. */
export function pathModules(subject: PathSubject, grade: number, mathsModules: MathsModule[], progress?: LearningProgress | null): MathsModule[] {
  if (subject === 'math') return mathsModules;
  // Every unit of the grade, including the ones still ahead; progress fills in the ones started.
  const listed = (UNITS[subject][String(grade)] ?? []).map(item => ({ module: item.module, title: item.title ?? '' }));  // a unit the book names only by number
  if (listed.length) return listed;
  // No unit list for this grade yet: show the units its lessons belong to.
  const saved = progress && progress.grade === grade ? progress.subjects?.[subject]?.modules ?? [] : [];
  return saved.map(item => ({ module: item.module, title: '' }));
}

export function ModuleRoadmap({ subject = 'math', grade, modules, progress, currentModule }: {
  subject?: PathSubject; grade: number; modules: MathsModule[]; progress: LearningProgress | null; currentModule?: number;
}) {
  const [selected, setSelected] = useState<number | null>(null);
  const saved = subjectProgress(progress, grade, subject);
  const name = SUBJECT[subject];
  const part = subject === 'math' ? 'Module' : 'Unit';
  const headingId = `${subject}-path-heading`;
  const current = saved?.next_required?.module ?? currentModule;
  const completed = modules.filter(item => saved?.modules.some(p => p.module === item.module && p.status === 'completed')).length;
  // Units are long (6 or more lessons), so lessons taken is what moves first; whole units follow.
  const lessonsTaken = (saved?.modules ?? []).reduce((sum, p) => sum + (p.delivered_lessons ?? 0), 0);
  const rows = Array.from({ length: Math.ceil(modules.length / 2) }, (_, i) => modules.slice(i * 2, i * 2 + 2));

  if (!modules.length) {
    if (subject === 'math') return null;
    return <section className={`${styles.roadmap} ${styles[subject]} ui-roadmap`} aria-labelledby={headingId}>
      <header className={styles.header}>
        <div><span className={styles.grade}>GRADE {grade} · {name.toUpperCase()}</span><h2 id={headingId}>Your learning path</h2></div>
      </header>
      <p className={styles.intro}>Your {name} path will appear here when its lessons are ready.</p>
    </section>;
  }
  return <section className={`${styles.roadmap} ${styles[subject]} ui-roadmap`} aria-labelledby={headingId}>
    <header className={styles.header}>
      <div><span className={styles.grade}>GRADE {grade} · {name.toUpperCase()}</span><h2 id={headingId}>Your learning path</h2></div>
      <span className={styles.counter}>{lessonsTaken} {lessonsTaken === 1 ? 'lesson' : 'lessons'} taken<span>{completed} of {modules.length} {part.toLowerCase()}s complete</span></span>
    </header>
    <p className={styles.intro}>Follow your next available lesson. Look what’s ahead.</p>
    <ol className={styles.path} aria-label={`Grade ${grade} ${name} ${part.toLowerCase()}s`}>
      {rows.map((row, rowIndex) => <li className={`${styles.pathRow} ${rowIndex % 2 ? styles.reverse : ''}`} key={row[0].module}>
        <ol className={styles.rowModules}>
          {row.map(item => {
            const state = saved?.modules.find(p => p.module === item.module);
            const complete = state?.status === 'completed';
            const here = !complete && item.module === current;
            const visited = !complete && !here && ((state?.delivered_lessons ?? 0) + (state?.unfinished_lessons ?? 0) > 0);
            const label = complete ? 'Completed' : here ? 'You are here' : visited ? 'Lessons taken' : current !== undefined ? 'Locked' : 'Up next';
            const detailId = `${subject}-module-${item.module}-detail`;
            return <li key={item.module} className={`${styles.module} ${complete ? styles.complete : here ? styles.current : visited ? styles.visited : styles.locked}`}>
              <button type="button" className={styles.moduleButton} aria-label={`${part} ${item.module}${item.title ? `: ${item.title}` : ''}. ${label}`} aria-current={here ? 'step' : undefined} aria-expanded={selected === item.module} aria-controls={detailId} onClick={() => setSelected(selected === item.module ? null : item.module)}>
                <span className={styles.node}>{item.module}</span>
                <span className={styles.moduleLabel}>{part} {item.module}</span>
                {item.title && <span className={styles.title}>{item.title}</span>}
                <span className={styles.state}>{!here && <StateMark complete={complete} />}{label}</span>
              </button>
              <p className={styles.detail} id={detailId} hidden={selected !== item.module}>
                {complete ? `You’ve finished this ${part.toLowerCase()}’s lessons.` : here ? `${state?.delivered_lessons ?? 0}${state?.expected_lessons ? ` of ${state.expected_lessons}` : ''} lessons completed. Your next lesson follows your class schedule.` : visited ? `${state?.delivered_lessons ?? 0} lessons completed here. Your class follows the next available lesson in your grade.` : current !== undefined ? 'Your class will bring you here as you move through your modules.' : 'Your place will appear when your learning schedule is ready.'}
              </p>
            </li>;
          })}
        </ol>
      </li>)}
    </ol>
    <p className={styles.footer}>Little steps, steady progress.</p>
  </section>;
}
