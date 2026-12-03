import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import Icon from '../components/Icon'
import { Alert, Button, Card, PageHeader, Spinner, TagBadge } from '../components/ui'
import { ACCESS_TAG_INFO, PERMISSION_LABELS, ROLE_INFO, formatDate, initials } from '../utils/format'

const EMPTY = { current: '', next: '', confirm: '' }

function ChangePasswordCard() {
  const [form, setForm] = useState(EMPTY)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [saving, setSaving] = useState(false)

  const update = (field) => (event) => setForm({ ...form, [field]: event.target.value })

  const submit = async (event) => {
    event.preventDefault()
    setError('')
    setSuccess('')

    if (form.next !== form.confirm) {
      setError('The new passwords do not match.')
      return
    }

    setSaving(true)
    try {
      await api.post('/auth/change-password', { current_password: form.current, new_password: form.next })
      setForm(EMPTY)
      setSuccess('Password changed. You have been signed out on your other devices.')
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Card className="mt-6 p-6">
      <h3 className="text-sm font-semibold text-slate-900">Change password</h3>
      <p className="mt-1 text-sm text-slate-500">At least 12 characters, mixing letters with numbers or symbols.</p>

      <form onSubmit={submit} className="mt-4 grid gap-4 sm:grid-cols-3">
        <div>
          <label className="label" htmlFor="current-password">Current password</label>
          <input id="current-password" type="password" autoComplete="current-password" required className="input" value={form.current} onChange={update('current')} />
        </div>
        <div>
          <label className="label" htmlFor="new-password">New password</label>
          <input id="new-password" type="password" autoComplete="new-password" required className="input" value={form.next} onChange={update('next')} />
        </div>
        <div>
          <label className="label" htmlFor="confirm-password">Repeat new password</label>
          <input id="confirm-password" type="password" autoComplete="new-password" required className="input" value={form.confirm} onChange={update('confirm')} />
        </div>
        <div className="space-y-3 sm:col-span-3">
          {error && <Alert onClose={() => setError('')}>{error}</Alert>}
          {success && <Alert type="success" onClose={() => setSuccess('')}>{success}</Alert>}
          <Button type="submit" disabled={saving}>
            {saving && <Spinner className="h-4 w-4" />} Update password
          </Button>
        </div>
      </form>
    </Card>
  )
}

export default function ProfilePage() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()

  const handleLogout = async () => {
    await logout()
    navigate('/login')
  }

  return (
    <div className="mx-auto max-w-4xl p-6 lg:p-8">
      <PageHeader title="Profile" description="Your account and what you can access." />

      <Card className="p-6">
        <div className="flex flex-col gap-5 sm:flex-row sm:items-center">
          <span className="flex h-16 w-16 items-center justify-center rounded-full bg-slate-800 text-xl font-semibold text-white">
            {initials(user.full_name)}
          </span>
          <div className="flex-1">
            <h2 className="text-lg font-semibold text-slate-900">{user.full_name}</h2>
            <p className="text-sm text-slate-500">{user.email}</p>
            <span className="mt-2 inline-flex items-center gap-1.5 rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
              <Icon name="shield" className="h-3.5 w-3.5" />
              {ROLE_INFO[user.role]?.label}
            </span>
          </div>
          <Button variant="secondary" icon="logout" onClick={handleLogout}>Sign out</Button>
        </div>

        <dl className="mt-6 grid gap-4 border-t border-slate-200 pt-6 sm:grid-cols-2">
          <div>
            <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">Last sign-in</dt>
            <dd className="mt-1 text-sm text-slate-900">{formatDate(user.last_login_at)}</dd>
          </div>
          <div>
            <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">Member since</dt>
            <dd className="mt-1 text-sm text-slate-900">{formatDate(user.created_at)}</dd>
          </div>
        </dl>
      </Card>

      <div className="mt-6 grid gap-6 md:grid-cols-2">
        <Card className="p-6">
          <h3 className="text-sm font-semibold text-slate-900">Document access</h3>
          <p className="mt-1 text-sm text-slate-500">You can see documents whose tags are all in this list.</p>
          <ul className="mt-4 space-y-3">
            {user.access_tags.map((tag) => (
              <li key={tag} className="flex items-start gap-3">
                <TagBadge tag={tag} />
                <span className="text-sm text-slate-600">{ACCESS_TAG_INFO[tag]?.description}</span>
              </li>
            ))}
          </ul>
        </Card>

        <Card className="p-6">
          <h3 className="text-sm font-semibold text-slate-900">What you can do</h3>
          <p className="mt-1 text-sm text-slate-500">{ROLE_INFO[user.role]?.description}.</p>
          <ul className="mt-4 space-y-2">
            {user.permissions.map((permission) => (
              <li key={permission} className="flex items-center gap-2 text-sm text-slate-700">
                <Icon name="check" className="h-4 w-4 text-emerald-600" />
                {PERMISSION_LABELS[permission] || permission}
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <ChangePasswordCard />

      <p className="mt-6 text-xs text-slate-400">
        To change your role or document access, contact an administrator.
      </p>
    </div>
  )
}
