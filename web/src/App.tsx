import { useEffect, useState } from 'react'
import { Route, Routes } from 'react-router-dom'
import { Nav } from './components/Nav'
import { api } from './lib/api'
import { ApplicationsPage } from './pages/ApplicationsPage'
import { LogPage } from './pages/LogPage'
import { LoginPage } from './pages/LoginPage'
import { RunPage } from './pages/RunPage'
import { SettingsPage } from './pages/SettingsPage'
import { TrackerPage } from './pages/TrackerPage'

function App() {
  const [authRequired, setAuthRequired] = useState(false)
  const [authenticated, setAuthenticated] = useState(false)
  const [checked, setChecked] = useState(false)

  const checkAuth = () => {
    api
      .authStatus()
      .then((status) => {
        setAuthRequired(status.auth_required)
        setAuthenticated(status.authenticated)
      })
      .finally(() => setChecked(true))
  }

  useEffect(checkAuth, [])

  if (!checked) return null

  if (authRequired && !authenticated) {
    return <LoginPage onLoggedIn={checkAuth} />
  }

  const logout = () => {
    api.logout().finally(checkAuth)
  }

  return (
    <div className="min-h-screen bg-white text-neutral-900 dark:bg-neutral-950 dark:text-neutral-100">
      <Nav showLogout={authRequired} onLogout={logout} />
      <main className="mx-auto max-w-6xl">
        <Routes>
          <Route path="/" element={<ApplicationsPage />} />
          <Route path="/tracker" element={<TrackerPage />} />
          <Route path="/run" element={<RunPage />} />
          <Route path="/log" element={<LogPage />} />
          <Route path="/settings" element={<SettingsPage />} />
        </Routes>
      </main>
    </div>
  )
}

export default App
