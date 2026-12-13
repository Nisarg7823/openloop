import type { DailyBrief } from '../lib/api'

export function BriefSummary({ brief }: { brief: DailyBrief }) {
  return (
    <div className="space-y-3 rounded-lg border border-neutral-200 p-4 text-sm dark:border-neutral-800">
      <p className="font-medium text-neutral-900 dark:text-neutral-100">
        Run {brief.run_id} - {brief.messages_seen} message(s) processed
      </p>
      {brief.new_applications.length > 0 && (
        <p>
          <span className="text-neutral-500">New applications: </span>
          {brief.new_applications.join(', ')}
        </p>
      )}
      {brief.stage_changes.length > 0 && (
        <div>
          <p className="text-neutral-500">Stage changes:</p>
          <ul className="list-inside list-disc text-neutral-700 dark:text-neutral-300">
            {brief.stage_changes.map((change, i) => (
              <li key={i}>
                {change.application_key}: {change.from_stage ?? 'new'} → {change.to_stage}
              </li>
            ))}
          </ul>
        </div>
      )}
      {brief.actions_taken.length > 0 && (
        <div>
          <p className="text-neutral-500">Actions taken:</p>
          <ul className="list-inside list-disc text-neutral-700 dark:text-neutral-300">
            {brief.actions_taken.map((result, i) => (
              <li key={i}>
                {result.application_key}: {result.disposition}
                {result.detail ? ` - ${result.detail}` : ''}
              </li>
            ))}
          </ul>
        </div>
      )}
      {brief.errors.length > 0 && (
        <div className="text-red-600">
          <p>Errors:</p>
          <ul className="list-inside list-disc">
            {brief.errors.map((error, i) => (
              <li key={i}>{error}</li>
            ))}
          </ul>
        </div>
      )}
      {brief.new_applications.length === 0 &&
        brief.stage_changes.length === 0 &&
        brief.actions_taken.length === 0 &&
        brief.errors.length === 0 && <p className="text-neutral-500">Nothing open. Quiet run.</p>}
    </div>
  )
}
