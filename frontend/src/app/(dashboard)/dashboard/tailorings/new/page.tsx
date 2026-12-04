import { NewTailoringForm } from '@/components/dashboard/NewTailoringForm';

export default async function NewTailoringPage({
  searchParams,
}: {
  searchParams: Promise<{ debug?: string }>;
}) {
  // ?debug=1 offers the choice of scoring flow, for comparing them.
  const { debug } = await searchParams;
  return (
    <div className="h-full">
      <NewTailoringForm debug={debug === '1'} />
    </div>
  );
}
