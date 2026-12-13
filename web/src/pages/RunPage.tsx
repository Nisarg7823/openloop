import { useState } from 'react'
import { BriefSummary } from '../components/BriefSummary'
import { api, type DailyBrief, type DraftPayload, type ReviewDecisionInput, type Verdict } from '../lib/api'

type PendingReview = {
  runId: string
  drafts: DraftPayload[]
}

export function RunPage() {
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [pending, setPending] = useState<PendingReview | null>(null)
  const [decisions, setDecisions] = useState<Record<string, ReviewDecisionInput>>({})
  const [finishedBrief, setFinishedBrief] = useState<DailyBrief | null>(null)

  const reset = () => {
    setError(null)
    setMessage(null)
  }

  const trigger = async (mode: 'run' | 'outreach') => {
    reset()
    setBusy(mode)
    setFinishedBrief(null)
    try {
      const result = await api.startRun(mode)
      if (result.status === 'paused' && result.drafts) {
        setPending({ runId: result.run_id, drafts: result.drafts })
        const defaults: Record<string, ReviewDecisionInput> = {}
        for (const draft of result.drafts) defaults[draft.action_id] = { verdict: 'defer' }
        setDecisions(defaults)
      } else {
        setPending(null)
        setFinishedBrief(result.brief)
        setMessage('Run completed - nothing needed drafting.')
      }
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(null)
    }
  }

  const triggerDiscover = async () => {
    reset()
    setBusy('discover')
    try {
      const summary = await api.discover()
      setMessage(
        `Found ${summary.postings_found} postings, added ${summary.rows_added} new rows ` +
          `(${summary.skipped_duplicate} duplicate, ${summary.skipped_cap} over cap).`,
      )
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(null)
    }
  }

  const setVerdict = (actionId: string, verdict: Verdict) => {
    setDecisions((prev) => ({ ...prev, [actionId]: { ...prev[actionId], verdict } }))
  }

  const setEditedBody = (actionId: string, body: string) => {
    setDecisions((prev) => ({ ...prev, [actionId]: { ...prev[actionId], edited_body: body } }))
  }

  const submitReview = async () => {
    if (!pending) return
    reset()
    setBusy('resume')
    try {
      const result = await api.resumeRun(pending.runId, decisions)
      setPending(null)
      setFinishedBrief(result.brief)
      setMessage('Review submitted.')
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="space-y-6 p-6">
      <div className="flex flex-wrap gap-3">
        <button
          disabled={busy !== null}
          onClick={() => trigger('run')}
          className="rounded bg-neutral-900 px-4 py-2 text-sm text-white disabled:opacity-50 dark:bg-neutral-100 dark:text-neutral-900"
        >
          {busy === 'run' ? 'Running...' : 'Run (check mail + draft)'}
        </button>
        <button
          disabled={busy !== null}
          onClick={() => trigger('outreach')}
          className="rounded border border-neutral-300 px-4 py-2 text-sm disabled:opacity-50 dark:border-neutral-700"
        >
          {busy === 'outreach' ? 'Running...' : 'Outreach only (skip mail)'}
        </button>
        <button
          disabled={busy !== null}
          onClick={triggerDiscover}
          className="rounded border border-neutral-300 px-4 py-2 text-sm disabled:opacity-50 dark:border-neutral-700"
        >
          {busy === 'discover' ? 'Searching...' : 'Discover postings'}
        </button>
      </div>

      {error && <p className="text-red-600">{error}</p>}
      {message && !error && <p className="text-neutral-600 dark:text-neutral-400">{message}</p>}

      {pending && (
        <div className="space-y-4">
          <p className="font-medium text-neutral-900 dark:text-neutral-100">
            {pending.drafts.length} draft(s) awaiting review
          </p>
          {pending.drafts.map((draft) => (
            <div
              key={draft.action_id}
              className="space-y-2 rounded-lg border border-neutral-200 p-4 dark:border-neutral-800"
            >
              <p className="font-medium">
                {draft.company ?? '(unknown company)'}
                {draft.role ? ` - ${draft.role}` : ''}
              </p>
              <p className="text-sm text-neutral-500">Subject: {draft.subject}</p>
              <textarea
                className="w-full rounded border border-neutral-300 p-2 text-sm dark:border-neutral-700 dark:bg-neutral-900"
                rows={5}
                defaultValue={draft.body}
                onChange={(e) => setEditedBody(draft.action_id, e.target.value)}
              />
              {draft.rationale && (
                <p className="text-xs text-neutral-400">{draft.rationale}</p>
              )}
              <div className="flex gap-2">
                {(['approve', 'edit', 'reject', 'defer'] as Verdict[]).map((verdict) => (
                  <button
                    key={verdict}
                    onClick={() => setVerdict(draft.action_id, verdict)}
                    className={`rounded px-3 py-1 text-xs capitalize ${
                      decisions[draft.action_id]?.verdict === verdict
                        ? 'bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900'
                        : 'border border-neutral-300 dark:border-neutral-700'
                    }`}
                  >
                    {verdict}
                  </button>
                ))}
              </div>
            </div>
          ))}
          <button
            disabled={busy !== null}
            onClick={submitReview}
            className="rounded bg-neutral-900 px-4 py-2 text-sm text-white disabled:opacity-50 dark:bg-neutral-100 dark:text-neutral-900"
          >
            {busy === 'resume' ? 'Submitting...' : 'Submit review'}
          </button>
        </div>
      )}

      {finishedBrief && <BriefSummary brief={finishedBrief} />}
    </div>
  )
}
