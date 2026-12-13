import { NavLink } from 'react-router-dom'

const links = [
  { to: '/', label: 'Applications' },
  { to: '/tracker', label: 'Job Search Tracker' },
  { to: '/run', label: 'Run' },
  { to: '/log', label: 'Log & Brief' },
  { to: '/settings', label: 'Settings' },
]

export function Nav({ showLogout, onLogout }: { showLogout: boolean; onLogout: () => void }) {
  return (
    <nav className="border-b border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-950">
      <div className="mx-auto flex max-w-6xl items-center gap-6 px-6 py-4">
        <span className="font-semibold text-neutral-900 dark:text-neutral-100">OpenLoop</span>
        {links.map((link) => (
          <NavLink
            key={link.to}
            to={link.to}
            end={link.to === '/'}
            className={({ isActive }) =>
              `text-sm ${
                isActive
                  ? 'font-medium text-neutral-900 dark:text-neutral-100'
                  : 'text-neutral-500 hover:text-neutral-800 dark:text-neutral-400 dark:hover:text-neutral-200'
              }`
            }
          >
            {link.label}
          </NavLink>
        ))}
        {showLogout && (
          <button
            onClick={onLogout}
            className="ml-auto text-sm text-neutral-500 hover:text-neutral-800 dark:text-neutral-400 dark:hover:text-neutral-200"
          >
            Log out
          </button>
        )}
      </div>
    </nav>
  )
}
