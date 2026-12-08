import { connection } from 'next/server';
import { notFound } from 'next/navigation';
import { ActivityPreview } from '@/features/break-activities';

export default async function Page() {
  await connection();
  if (process.env.NODE_ENV !== 'development') notFound();
  return <ActivityPreview />;
}
