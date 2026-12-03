import { useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import Icon from './Icon'
import { useAuth, PERMISSIONS } from '../auth/AuthContext'
import { initials, ROLE_INFO } from '../utils/format'

function Brand() {
  return (
    <div className="flex items-center gap-2.5 px-2">
      <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand-600 text-white shadow-sm">
        <Icon name="sparkles" className="h-5 w-5" />
      </div>
      <div className="leading-tight">
        <div className="text-sm font-semibold text-slate-900">Knowledge Hub</div>
        <div className="text-xs text-slate-500">Enterprise RAG</div>
      </div>
    </div>
  )
}

function NavItem({ to, icon, children, onClick }) {
  return (
    <NavLink
      to={to}
      end={to === '/'}
      onClick={onClick}
      className={({ isActive }) =>
        `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
          isActive ? 'bg-brand-50 text-brand-700' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
        }`
      }
    >
      <Icon name={icon} className="h-5 w-5" />
      {children}
    </NavLink>
  )
}

function Navigation({ onNavigate }) {
  const { can } = useAuth()
  return (
    <nav className="flex flex-1 flex-col gap-1" aria-label="Main">
      <NavItem to="/" icon="home" onClick={onNavigate}>Dashboard</NavItem>
      <NavItem to="/assistant" icon="chat" onClick={onNavigate}>Knowledge Assistant</NavItem>
      <NavItem to="/documents" icon="document" onClick={onNavigate}>Documents</NavItem>
      {can(PERMISSIONS.MANAGE_USERS) && (
        <NavItem to="/users" icon="users" onClick={onNavigate}>Users</NavItem>
      )}
    </nav>
  )
}

function UserMenu({ onNavigate }) {
  const { user, logout } = useAuth()
  const navigate = useNavigate()

  const handleLogout = async () => {
    await logout()
    navigate('/login')
  }

  return (
    <div className="border-t border-slate-200 pt-4">
      <NavLink
        to="/profile"
        onClick={onNavigate}
        className="flex items-center gap-3 rounded-lg px-2 py-2 hover:bg-slate-100"
      >
        <span className="flex h-9 w-9 items-center justify-center rounded-full bg-slate-800 text-xs font-semibold text-white">
          {initials(user?.full_name)}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium text-slate-900">{user?.full_name}</span>
          <span className="block truncate text-xs text-slate-500">{ROLE_INFO[user?.role]?.label} · {user?.email}</span>
        </span>
      </NavLink>
      <button
        onClick={handleLogout}
        className="mt-1 flex w-full items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-900"
      >
        <Icon name="logout" className="h-5 w-5" />
        Sign out
      </button>
    </div>
  )
}

export default function Layout() {
  const [menuOpen, setMenuOpen] = useState(false)
  const close = () => setMenuOpen(false)

  return (
    <div className="min-h-screen lg:flex">
      {/* Desktop sidebar */}
      <aside className="hidden w-64 shrink-0 flex-col gap-6 border-r border-slate-200 bg-white px-4 py-5 lg:sticky lg:top-0 lg:flex lg:h-screen">
        <Brand />
        <Navigation />
        <UserMenu />
      </aside>

      {/* Mobile top bar */}
      <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 lg:hidden">
        <Brand />
        <button
          onClick={() => setMenuOpen(true)}
          className="rounded-lg p-2 text-slate-600 hover:bg-slate-100"
          aria-label="Open menu"
        >
          <Icon name="menu" className="h-6 w-6" />
        </button>
      </header>

      {/* Mobile menu */}
      {menuOpen && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-slate-900/40" onClick={close} />
          <aside className="absolute inset-y-0 left-0 flex w-72 flex-col gap-6 bg-white px-4 py-5 shadow-xl">
            <div className="flex items-center justify-between">
              <Brand />
              <button onClick={close} className="rounded-lg p-2 text-slate-500 hover:bg-slate-100" aria-label="Close menu">
                <Icon name="x" className="h-5 w-5" />
              </button>
            </div>
            <Navigation onNavigate={close} />
            <UserMenu onNavigate={close} />
          </aside>
        </div>
      )}

      <main className="min-w-0 flex-1">
        <Outlet />
      </main>
    </div>
  )
}
