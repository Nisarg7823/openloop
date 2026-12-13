// Typed client for the OpenLoop API (src/openloop/api/app.py). Shapes here mirror
// the backend's Pydantic models field-for-field - keep them in sync by hand, same
// way JobSearchSettings and the candidate profile markdown are kept in sync.

export type Stage =
  | 'discovered'
  | 'applied'
  | 'screen'
  | 'assessment'
  | 'technical'
  | 'onsite'
  | 'offer'
  | 'rejected'
  | 'ghosted'
  | 'withdrawn'

export type LoopKind =
  | 'owed_by_me'
  | 'awaiting_their_reply'
  | 'deadline_approaching'
  | 'going_cold'
  | 'cold_outreach_ready'

export type ActionKind =
  | 'draft_reply'
  | 'draft_follow_up'
  | 'draft_outreach'
  | 'escalate_to_human'
  | 'mark_ghosted'
  | 'log_only'

export type Fit = 'strong' | 'good' | 'check'
export type Verdict = 'approve' | 'edit' | 'reject' | 'defer'

export interface ApplicationOverview {
  key: string
  company: string | null
  role: string | null
  stage: Stage
  days_since_contact: number
  loop_kind: LoopKind | null
  priority: number
  next_action: ActionKind | null
}

export interface JobSearchRow {
  company: string
  role: string | null
  location: string | null
  fit: Fit
  why_it_fits: string
  source: string
  link: string
  date_added: string
  contact_email: string | null
  status: string
}

export interface DraftPayload {
  action_id: string
  company: string | null
  role: string | null
  subject: string
  body: string
  rationale: string
  why: string
}

export interface StageChange {
  application_key: string
  from_stage: Stage | null
  to_stage: Stage
}

export interface BriefItem {
  application_key: string
  company: string | null
  role: string | null
  stage: Stage
  loop_kind: LoopKind | null
  priority: number
  action: ActionKind | null
  detail: string
}

export interface ExecutionResult {
  action_id: string
  application_key: string
  disposition: string
  detail: string
  provider_ref: string | null
}

export interface DailyBrief {
  run_id: string
  messages_seen: number
  new_applications: string[]
  stage_changes: StageChange[]
  items: BriefItem[]
  actions_taken: ExecutionResult[]
  errors: string[]
}

export interface RunResult {
  run_id: string
  status: 'completed' | 'paused'
  brief: DailyBrief | null
  drafts: DraftPayload[] | null
}

export interface DiscoverSummary {
  postings_found: number
  rows_added: number
  skipped_duplicate: number
  skipped_cap: number
}

export interface LogEntry {
  action_id: string
  run_id: string
  application_key: string
  kind: string
  verdict: string | null
  disposition: string | null
  created_at: string
  detail: string
}

export interface ReviewDecisionInput {
  verdict: Verdict
  edited_body?: string
  comment?: string
}

export interface AuthStatus {
  auth_required: boolean
  authenticated: boolean
}

export interface Settings {
  candidate_name: string
  candidate_email: string
  candidate_pitch: string
  llm_provider: string
  mail_provider: string
  jobs_provider: string
  sheets_provider: string
  embedding_provider: string
  target_roles: string[]
  target_locations: string[]
  target_companies: string[]
  avoid_companies: string[]
  anthropic_api_key_set: boolean
  firecrawl_api_key_set: boolean
}

export interface SettingsUpdate {
  candidate_name?: string
  candidate_email?: string
  candidate_pitch?: string
  anthropic_api_key?: string
  firecrawl_api_key?: string
}

class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!response.ok) {
    const body = await response.json().catch(() => ({ detail: response.statusText }))
    throw new ApiError(response.status, body.detail ?? response.statusText)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export const api = {
  listApplications: () => request<ApplicationOverview[]>('/applications'),
  latestBrief: () => request<{ text: string }>('/brief/latest'),
  recentLog: (limit = 20) => request<LogEntry[]>(`/log?limit=${limit}`),
  listJobSearchEntries: () => request<JobSearchRow[]>('/job-search-entries'),
  updateJobSearchEntry: (link: string, update: { contact_email?: string; status?: string }) =>
    request<{ link: string }>(`/job-search-entries/${encodeURIComponent(link)}`, {
      method: 'PATCH',
      body: JSON.stringify(update),
    }),
  discover: () => request<DiscoverSummary>('/discover', { method: 'POST' }),
  startRun: (mode: 'run' | 'outreach', opts?: { once?: boolean; yes?: boolean }) =>
    request<RunResult>('/runs', {
      method: 'POST',
      body: JSON.stringify({ mode, once: opts?.once ?? false, yes: opts?.yes ?? false }),
    }),
  resumeRun: (runId: string, decisions: Record<string, ReviewDecisionInput>) =>
    request<RunResult>(`/runs/${encodeURIComponent(runId)}/resume`, {
      method: 'POST',
      body: JSON.stringify({ decisions }),
    }),
  authStatus: () => request<AuthStatus>('/auth/me'),
  login: (username: string, password: string) =>
    request<{ status: string }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  logout: () => request<{ status: string }>('/auth/logout', { method: 'POST' }),
  getSettings: () => request<Settings>('/settings'),
  updateSettings: (update: SettingsUpdate) =>
    request<Settings>('/settings', { method: 'PATCH', body: JSON.stringify(update) }),
  getProfile: () => request<{ text: string }>('/settings/profile'),
  putProfile: (text: string) =>
    request<{ text: string }>('/settings/profile', { method: 'PUT', body: JSON.stringify({ text }) }),
}

export { ApiError }
