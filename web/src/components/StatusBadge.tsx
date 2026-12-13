const COLORS: Record<string, string> = {
  // stages
  discovered: 'bg-neutral-100 text-neutral-700',
  applied: 'bg-blue-100 text-blue-700',
  screen: 'bg-blue-100 text-blue-700',
  assessment: 'bg-amber-100 text-amber-700',
  technical: 'bg-amber-100 text-amber-700',
  onsite: 'bg-amber-100 text-amber-700',
  offer: 'bg-green-100 text-green-700',
  rejected: 'bg-red-100 text-red-700',
  ghosted: 'bg-neutral-200 text-neutral-500',
  withdrawn: 'bg-neutral-200 text-neutral-500',
  // fit
  strong: 'bg-green-100 text-green-700',
  good: 'bg-blue-100 text-blue-700',
  check: 'bg-neutral-100 text-neutral-600',
}

export function StatusBadge({ value }: { value: string | null }) {
  if (!value) return <span className="text-neutral-400">-</span>
  const classes = COLORS[value] ?? 'bg-neutral-100 text-neutral-700'
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${classes}`}>
      {value.replace(/_/g, ' ')}
    </span>
  )
}
