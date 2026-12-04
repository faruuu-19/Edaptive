import { Timetable } from '@/features/lesson-player';
import { getMathsModules } from '@/lib/maths-modules';
export default async function Page({ searchParams }: { searchParams: Promise<{ listen?: string; student?: string; subject?: string }> }) {
  const { listen, student, subject } = await searchParams;
  const mathsModules = await getMathsModules();
  return <main className="page"><Timetable autoStart={listen === '1'} studentId={student} mathsModules={mathsModules} subject={subject === 'math' || subject === 'science' || subject === 'english' ? subject : undefined} /></main>;
}
