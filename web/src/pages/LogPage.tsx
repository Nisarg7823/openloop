import { useEffect, useState } from 'react'
import { StatusBadge } from '../components/StatusBadge'
import { api, type LogEntry } from '../lib/api'

export function LogPage() {
  const [entries, setEntries] = useState<LogEntry[] | null>(null)
  const [briefText, setBriefText] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api
      .recentLog(50)
      .then(setEntries)
      .catch((err) => setError(String(err)))
    api
      .latestBrief()
      .then((res) => setBriefText(res.text))
      .catch(() => setBriefText(null))
  }, [])

  return (
    <div className="space-y-6 p-6">
      <div>
        <h2 className="mb-2 font-medium text-neutral-900 dark:text-neutral-100">
          Latest finished brief
        </h2>
        {briefText ? (
          <pre className="whitespace-pre-wrap rounded-lg border border-neutral-200 p-4 text-sm dark:border-neutral-800">
            {briefText}
          </pre>
        ) : (
          <p className="text-neutral-500">No finished run yet.</p>
        )}
      </div>

      <div>
        <h2 className="mb-2 font-medium text-neutral-900 dark:text-neutral-100">
          Recent audit log
        </h2>
        {error && <p className="text-red-600">{error}</p>}
        {entries === null && !error && <p className="text-neutral-500">Loading...</p>}
        {entries && entries.length === 0 && (
          <p className="text-neutral-500">No actions logged yet.</p>
        )}
        {entries && entries.length > 0 && (
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b border-neutral-200 text-left text-neutral-500 dark:border-neutral-800">
                <th className="py-2 pr-4 font-medium">When</th>
                <th className="py-2 pr-4 font-medium">Application</th>
                <th className="py-2 pr-4 font-medium">Kind</th>
                <th className="py-2 pr-4 font-medium">Verdict</th>
                <th className="py-2 pr-4 font-medium">Disposition</th>
                <th className="py-2 pr-4 font-medium">Detail</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr
                  key={entry.action_id}
                  className="border-b border-neutral-100 dark:border-neutral-900"
                >
                  <td className="py-2 pr-4 text-neutral-500">
                    {new Date(entry.created_at).toLocaleString()}
                  </td>
                  <td className="py-2 pr-4">{entry.application_key}</td>
                  <td className="py-2 pr-4">{entry.kind.replace(/_/g, ' ')}</td>
                  <td className="py-2 pr-4">
                    <StatusBadge value={entry.verdict} />
                  </td>
                  <td className="py-2 pr-4">
                    <StatusBadge value={entry.disposition} />
                  </td>
                  <td className="max-w-xs py-2 pr-4 text-neutral-500">{entry.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
