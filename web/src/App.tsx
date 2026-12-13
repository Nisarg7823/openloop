import { Route, Routes } from 'react-router-dom'
import { Nav } from './components/Nav'
import { ApplicationsPage } from './pages/ApplicationsPage'
import { LogPage } from './pages/LogPage'
import { RunPage } from './pages/RunPage'
import { TrackerPage } from './pages/TrackerPage'

function App() {
  return (
    <div className="min-h-screen bg-white text-neutral-900 dark:bg-neutral-950 dark:text-neutral-100">
      <Nav />
      <main className="mx-auto max-w-6xl">
        <Routes>
          <Route path="/" element={<ApplicationsPage />} />
          <Route path="/tracker" element={<TrackerPage />} />
          <Route path="/run" element={<RunPage />} />
          <Route path="/log" element={<LogPage />} />
        </Routes>
      </main>
    </div>
  )
}

export default App
