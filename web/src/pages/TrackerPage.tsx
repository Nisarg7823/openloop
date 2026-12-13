import { useEffect, useState } from 'react'
import { StatusBadge } from '../components/StatusBadge'
import { api, type JobSearchRow } from '../lib/api'

export function TrackerPage() {
  const [entries, setEntries] = useState<JobSearchRow[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [editingLink, setEditingLink] = useState<string | null>(null)
  const [draftEmail, setDraftEmail] = useState('')
  const [saving, setSaving] = useState(false)

  const load = () => {
    api
      .listJobSearchEntries()
      .then(setEntries)
      .catch((err) => setError(String(err)))
  }

  useEffect(load, [])

  const startEdit = (entry: JobSearchRow) => {
    setEditingLink(entry.link)
    setDraftEmail(entry.contact_email ?? '')
  }

  const save = async (link: string) => {
    setSaving(true)
    try {
      await api.updateJobSearchEntry(link, { contact_email: draftEmail })
      setEditingLink(null)
      load()
    } catch (err) {
      setError(String(err))
    } finally {
      setSaving(false)
    }
  }

  if (error) return <p className="p-6 text-red-600">{error}</p>
  if (entries === null) return <p className="p-6 text-neutral-500">Loading...</p>

  if (entries.length === 0) {
    return (
      <p className="p-6 text-neutral-500">
        No postings yet. Trigger `discover` from the Run page to find some.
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
            <th className="py-2 pr-4 font-medium">Fit</th>
            <th className="py-2 pr-4 font-medium">Why it fits</th>
            <th className="py-2 pr-4 font-medium">Contact email</th>
            <th className="py-2 pr-4 font-medium">Status</th>
            <th className="py-2 pr-4 font-medium">Link</th>
          </tr>
        </thead>
        <tbody>
          {entries.map((entry) => (
            <tr
              key={entry.link}
              className="border-b border-neutral-100 align-top dark:border-neutral-900"
            >
              <td className="py-2 pr-4">{entry.company}</td>
              <td className="py-2 pr-4 text-neutral-500">{entry.role ?? '-'}</td>
              <td className="py-2 pr-4">
                <StatusBadge value={entry.fit} />
              </td>
              <td className="max-w-xs py-2 pr-4 text-neutral-500">{entry.why_it_fits}</td>
              <td className="py-2 pr-4">
                {editingLink === entry.link ? (
                  <div className="flex items-center gap-2">
                    <input
                      autoFocus
                      type="email"
                      value={draftEmail}
                      onChange={(e) => setDraftEmail(e.target.value)}
                      className="w-44 rounded border border-neutral-300 px-2 py-1 text-sm dark:border-neutral-700 dark:bg-neutral-900"
                      placeholder="hr@company.com"
                    />
                    <button
                      disabled={saving}
                      onClick={() => save(entry.link)}
                      className="rounded bg-neutral-900 px-2 py-1 text-xs text-white disabled:opacity-50 dark:bg-neutral-100 dark:text-neutral-900"
                    >
                      Save
                    </button>
                    <button
                      onClick={() => setEditingLink(null)}
                      className="text-xs text-neutral-500"
                    >
                      Cancel
                    </button>
                  </div>
                ) : (
                  <button
                    onClick={() => startEdit(entry)}
                    className="text-left text-sm hover:underline"
                  >
                    {entry.contact_email ?? (
                      <span className="text-neutral-400">+ add contact</span>
                    )}
                  </button>
                )}
              </td>
              <td className="py-2 pr-4">
                <StatusBadge value={entry.status} />
              </td>
              <td className="py-2 pr-4">
                <a
                  href={entry.link}
                  target="_blank"
                  rel="noreferrer"
                  className="text-blue-600 hover:underline dark:text-blue-400"
                >
                  view
                </a>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
