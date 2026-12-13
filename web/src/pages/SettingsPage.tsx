import { useEffect, useState } from 'react'
import { api, type Settings } from '../lib/api'

export function SettingsPage() {
  const [settings, setSettings] = useState<Settings | null>(null)
  const [profile, setProfile] = useState('')
  const [anthropicKey, setAnthropicKey] = useState('')
  const [firecrawlKey, setFirecrawlKey] = useState('')
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api.getSettings().then(setSettings).catch((err) => setError(String(err)))
    api
      .getProfile()
      .then((res) => setProfile(res.text))
      .catch((err) => setError(String(err)))
  }, [])

  if (error) return <p className="p-6 text-red-600">{error}</p>
  if (settings === null) return <p className="p-6 text-neutral-500">Loading...</p>

  const field = (key: 'candidate_name' | 'candidate_email' | 'candidate_pitch') => ({
    value: settings[key],
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      setSettings({ ...settings, [key]: e.target.value }),
  })

  const saveCandidate = async () => {
    setBusy(true)
    setMessage(null)
    setError(null)
    try {
      const updated = await api.updateSettings({
        candidate_name: settings.candidate_name,
        candidate_email: settings.candidate_email,
        candidate_pitch: settings.candidate_pitch,
      })
      setSettings(updated)
      setMessage('Saved.')
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(false)
    }
  }

  const saveKeys = async () => {
    setBusy(true)
    setMessage(null)
    setError(null)
    try {
      const update: Record<string, string> = {}
      if (anthropicKey) update.anthropic_api_key = anthropicKey
      if (firecrawlKey) update.firecrawl_api_key = firecrawlKey
      const updated = await api.updateSettings(update)
      setSettings(updated)
      setAnthropicKey('')
      setFirecrawlKey('')
      setMessage('Keys saved.')
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(false)
    }
  }

  const saveProfile = async () => {
    setBusy(true)
    setMessage(null)
    setError(null)
    try {
      await api.putProfile(profile)
      setMessage('Profile saved.')
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="max-w-2xl space-y-8 p-6">
      {message && <p className="text-sm text-green-600">{message}</p>}

      <section className="space-y-3">
        <h2 className="font-medium text-neutral-900 dark:text-neutral-100">Candidate</h2>
        <input
          {...field('candidate_name')}
          placeholder="Your name"
          className="w-full rounded border border-neutral-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-900"
        />
        <input
          {...field('candidate_email')}
          placeholder="you@example.com"
          className="w-full rounded border border-neutral-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-900"
        />
        <textarea
          {...field('candidate_pitch')}
          rows={3}
          placeholder="Two or three lines about what you build and what you're looking for."
          className="w-full rounded border border-neutral-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-900"
        />
        <button
          disabled={busy}
          onClick={saveCandidate}
          className="rounded bg-neutral-900 px-4 py-2 text-sm text-white disabled:opacity-50 dark:bg-neutral-100 dark:text-neutral-900"
        >
          Save
        </button>
      </section>

      <section className="space-y-3">
        <h2 className="font-medium text-neutral-900 dark:text-neutral-100">API keys</h2>
        <p className="text-sm text-neutral-500">
          Providers in use: LLM = {settings.llm_provider}, mail = {settings.mail_provider}, jobs
          = {settings.jobs_provider}, sheets = {settings.sheets_provider}, embeddings ={' '}
          {settings.embedding_provider}.
        </p>
        <label className="block text-sm text-neutral-500">
          Anthropic API key {settings.anthropic_api_key_set ? '(set)' : '(not set)'}
        </label>
        <input
          type="password"
          value={anthropicKey}
          onChange={(e) => setAnthropicKey(e.target.value)}
          placeholder={settings.anthropic_api_key_set ? 'Enter a new key to replace it' : 'sk-ant-...'}
          className="w-full rounded border border-neutral-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-900"
        />
        <label className="block text-sm text-neutral-500">
          Firecrawl API key {settings.firecrawl_api_key_set ? '(set)' : '(not set)'}
        </label>
        <input
          type="password"
          value={firecrawlKey}
          onChange={(e) => setFirecrawlKey(e.target.value)}
          placeholder={settings.firecrawl_api_key_set ? 'Enter a new key to replace it' : 'fc-...'}
          className="w-full rounded border border-neutral-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-900"
        />
        <button
          disabled={busy || (!anthropicKey && !firecrawlKey)}
          onClick={saveKeys}
          className="rounded bg-neutral-900 px-4 py-2 text-sm text-white disabled:opacity-50 dark:bg-neutral-100 dark:text-neutral-900"
        >
          Save keys
        </button>
      </section>

      <section className="space-y-3">
        <h2 className="font-medium text-neutral-900 dark:text-neutral-100">Candidate profile</h2>
        <p className="text-sm text-neutral-500">
          The free-form markdown `discover` judges fit against (retrieval picks the relevant
          sections per posting - see docs/job-discovery.md).
        </p>
        <textarea
          value={profile}
          onChange={(e) => setProfile(e.target.value)}
          rows={16}
          className="w-full rounded border border-neutral-300 p-3 font-mono text-xs dark:border-neutral-700 dark:bg-neutral-900"
        />
        <button
          disabled={busy}
          onClick={saveProfile}
          className="rounded bg-neutral-900 px-4 py-2 text-sm text-white disabled:opacity-50 dark:bg-neutral-100 dark:text-neutral-900"
        >
          Save profile
        </button>
      </section>
    </div>
  )
}
