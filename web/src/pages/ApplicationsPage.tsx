import { useEffect, useState } from 'react'
import { StatusBadge } from '../components/StatusBadge'
import { api, type ApplicationOverview } from '../lib/api'

export function ApplicationsPage() {
  const [applications, setApplications] = useState<ApplicationOverview[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api
      .listApplications()
      .then(setApplications)
      .catch((err) => setError(String(err)))
  }, [])

  if (error) return <p className="p-6 text-red-600">{error}</p>
  if (applications === null) return <p className="p-6 text-neutral-500">Loading...</p>

  if (applications.length === 0) {
    return (
      <p className="p-6 text-neutral-500">
        No applications tracked yet. Run `openloop run` (or trigger a run from the Run page)
        first.
      </p>
    )
  }

  return (
    <div className="p-6">
      <table className="w-full border-collapse text-sm">
        <thead>
          <tr className="border-b border-neutral-200 text-left text-neutral-500 dark:border-neutral-800">
            <th className="py-2 pr-4 font-medium">Company</th>
            <th className="py-2 pr-4 font-medium">Role</th>
            <th className="py-2 pr-4 font-medium">Stage</th>
            <th className="py-2 pr-4 font-medium">Last contact</th>
            <th className="py-2 pr-4 font-medium">Open loop</th>
            <th className="py-2 pr-4 font-medium">Next action</th>
          </tr>
        </thead>
        <tbody>
          {applications.map((item) => (
            <tr
              key={item.key}
              className="border-b border-neutral-100 dark:border-neutral-900"
            >
              <td className="py-2 pr-4">{item.company ?? item.key}</td>
              <td className="py-2 pr-4 text-neutral-500">{item.role ?? '-'}</td>
              <td className="py-2 pr-4">
                <StatusBadge value={item.stage} />
              </td>
              <td className="py-2 pr-4 text-neutral-500">
                {Math.round(item.days_since_contact)}d ago
              </td>
              <td className="py-2 pr-4">
                <StatusBadge value={item.loop_kind} />
              </td>
              <td className="py-2 pr-4 text-neutral-500">
                {item.next_action?.replace(/_/g, ' ') ?? '-'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
