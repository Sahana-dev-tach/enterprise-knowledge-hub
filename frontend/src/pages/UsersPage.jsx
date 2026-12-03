import { useCallback, useEffect, useState } from 'react'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import Icon from '../components/Icon'
import { Alert, Button, Card, Modal, PageHeader, PageLoader, Spinner } from '../components/ui'
import { ACCESS_TAG_INFO, ALL_ACCESS_TAGS, ROLE_INFO, initials, timeAgo } from '../utils/format'

function TagToggles({ value, onChange, disabled }) {
  const toggle = (tag) => onChange(value.includes(tag) ? value.filter((t) => t !== tag) : [...value, tag])
  return (
    <div className="flex flex-wrap gap-1.5">
      {ALL_ACCESS_TAGS.map((tag) => (
        <button
          key={tag}
          type="button"
          disabled={disabled}
          onClick={() => toggle(tag)}
          aria-pressed={value.includes(tag)}
          className={`rounded-md px-2 py-1 text-xs font-medium ring-1 ring-inset transition-colors disabled:opacity-50 ${
            value.includes(tag) ? ACCESS_TAG_INFO[tag].className : 'bg-white text-slate-400 ring-slate-200 hover:text-slate-600'
          }`}
        >
          {ACCESS_TAG_INFO[tag].label}
        </button>
      ))}
    </div>
  )
}

const EMPTY_FORM = { email: '', full_name: '', password: '', role: 'viewer', access_tags: ['internal'] }

function CreateUserModal({ open, onClose, onCreated }) {
  const [form, setForm] = useState(EMPTY_FORM)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => { if (open) { setForm(EMPTY_FORM); setError('') } }, [open])

  const update = (field) => (event) => setForm({ ...form, [field]: event.target.value })

  const submit = async (event) => {
    event.preventDefault()
    setSaving(true)
    setError('')
    try {
      await api.post('/users', form)
      onCreated()
      onClose()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      open={open}
      title="Add user"
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" form="create-user" disabled={saving || form.access_tags.length === 0}>
            {saving && <Spinner className="h-4 w-4" />} Create user
          </Button>
        </>
      }
    >
      <form id="create-user" onSubmit={submit} className="space-y-4">
        {error && <Alert>{error}</Alert>}
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="label" htmlFor="new-name">Full name</label>
            <input id="new-name" className="input" required value={form.full_name} onChange={update('full_name')} />
          </div>
          <div>
            <label className="label" htmlFor="new-email">Email</label>
            <input id="new-email" type="email" className="input" required value={form.email} onChange={update('email')} />
          </div>
        </div>
        <div>
          <label className="label" htmlFor="new-password">Initial password</label>
          <input id="new-password" type="password" autoComplete="new-password" className="input" required value={form.password} onChange={update('password')} />
          <p className="mt-1 text-xs text-slate-500">At least 12 characters, mixing letters with numbers or symbols.</p>
        </div>
        <div>
          <label className="label" htmlFor="new-role">Role</label>
          <select id="new-role" className="input" value={form.role} onChange={update('role')}>
            {Object.entries(ROLE_INFO).map(([role, info]) => (
              <option key={role} value={role}>{info.label} — {info.description}</option>
            ))}
          </select>
        </div>
        <div>
          <span className="label">Document access</span>
          <TagToggles value={form.access_tags} onChange={(tags) => setForm({ ...form, access_tags: tags })} />
        </div>
      </form>
    </Modal>
  )
}

function ResetPasswordModal({ user, onClose, onDone }) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => { setPassword(''); setError('') }, [user])

  const submit = async (event) => {
    event.preventDefault()
    setSaving(true)
    setError('')
    try {
      await api.post(`/users/${user.id}/reset-password`, { new_password: password })
      onDone(`Password reset for ${user.full_name}. They have been signed out everywhere.`)
      onClose()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      open={Boolean(user)}
      title={`Reset password — ${user?.full_name || ''}`}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" form="reset-password" disabled={saving || !password}>
            {saving && <Spinner className="h-4 w-4" />} Reset password
          </Button>
        </>
      }
    >
      <form id="reset-password" onSubmit={submit} className="space-y-4">
        {error && <Alert>{error}</Alert>}
        <p className="text-sm text-slate-600">
          Give the new password to the user securely. They are signed out on all devices and any lockout is cleared.
        </p>
        <div>
          <label className="label" htmlFor="reset-password-input">New password</label>
          <input id="reset-password-input" type="password" autoComplete="new-password" className="input" required value={password} onChange={(e) => setPassword(e.target.value)} />
          <p className="mt-1 text-xs text-slate-500">At least 12 characters, mixing letters with numbers or symbols.</p>
        </div>
      </form>
    </Modal>
  )
}

export default function UsersPage() {
  const { user: me } = useAuth()
  const [users, setUsers] = useState(null)
  const [error, setError] = useState('')
  const [savingId, setSavingId] = useState(null)
  const [creating, setCreating] = useState(false)
  const [resetting, setResetting] = useState(null)
  const [notice, setNotice] = useState('')

  const load = useCallback(() => api.get('/users').then(setUsers).catch((err) => setError(err.message)), [])
  useEffect(() => { load() }, [load])

  const updateUser = async (user, changes) => {
    if (changes.access_tags?.length === 0) {
      setError('A user needs at least one access tag.')
      return
    }
    setSavingId(user.id)
    setError('')
    try {
      const updated = await api.patch(`/users/${user.id}`, changes)
      setUsers((current) => current.map((u) => (u.id === updated.id ? updated : u)))
    } catch (err) {
      setError(err.message)
    } finally {
      setSavingId(null)
    }
  }

  return (
    <div className="mx-auto max-w-7xl p-6 lg:p-8">
      <PageHeader
        title="Users"
        description="Roles decide what people can do; access tags decide which documents they can see. Changes sign the user out so they apply immediately."
        actions={<Button icon="plus" onClick={() => setCreating(true)}>Add user</Button>}
      />

      {error && <div className="mb-4"><Alert onClose={() => setError('')}>{error}</Alert></div>}
      {notice && <div className="mb-4"><Alert type="success" onClose={() => setNotice('')}>{notice}</Alert></div>}

      <Card>
        {users === null ? (
          <PageLoader />
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead>
                <tr className="border-b border-slate-200 text-left text-xs font-medium uppercase tracking-wide text-slate-500">
                  <th className="px-4 py-3">User</th>
                  <th className="px-4 py-3">Role</th>
                  <th className="px-4 py-3">Document access</th>
                  <th className="px-4 py-3">Last sign-in</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {users.map((user) => {
                  const isMe = user.id === me.id
                  const busy = savingId === user.id
                  return (
                    <tr key={user.id} className={user.is_active ? '' : 'bg-slate-50/70 text-slate-400'}>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-3">
                          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-slate-200 text-xs font-semibold text-slate-700">
                            {initials(user.full_name)}
                          </span>
                          <div className="min-w-0">
                            <div className="font-medium text-slate-900">{user.full_name}{isMe && <span className="ml-1.5 text-xs font-normal text-slate-500">(you)</span>}</div>
                            <div className="text-xs text-slate-500">{user.email}</div>
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <select
                          className="input h-8 w-32 py-0"
                          value={user.role}
                          disabled={isMe || busy}
                          onChange={(e) => updateUser(user, { role: e.target.value })}
                          aria-label={`Role of ${user.full_name}`}
                        >
                          {Object.entries(ROLE_INFO).map(([role, info]) => <option key={role} value={role}>{info.label}</option>)}
                        </select>
                      </td>
                      <td className="px-4 py-3">
                        <TagToggles value={user.access_tags} disabled={busy} onChange={(tags) => updateUser(user, { access_tags: tags })} />
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-slate-500">{user.last_login_at ? timeAgo(user.last_login_at) : 'Never'}</td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            role="switch"
                            aria-checked={user.is_active}
                            aria-label={`${user.is_active ? 'Disable' : 'Enable'} ${user.full_name}`}
                            disabled={isMe || busy}
                            onClick={() => updateUser(user, { is_active: !user.is_active })}
                            className={`relative inline-flex h-5 w-9 shrink-0 rounded-full transition-colors disabled:opacity-50 ${
                              user.is_active ? 'bg-emerald-500' : 'bg-slate-300'
                            }`}
                          >
                            <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform ${user.is_active ? 'translate-x-4' : 'translate-x-0.5'}`} />
                          </button>
                          <span className="text-xs">{user.is_active ? 'Active' : 'Disabled'}</span>
                          {busy && <Spinner className="h-4 w-4 text-brand-600" />}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-right">
                        {!isMe && (
                          <Button variant="ghost" size="sm" onClick={() => setResetting(user)}>
                            Reset password
                          </Button>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <p className="mt-4 flex items-center gap-1.5 text-xs text-slate-500">
        <Icon name="shield" className="h-4 w-4" />
        You cannot change your own role or disable your own account.
      </p>

      <CreateUserModal open={creating} onClose={() => setCreating(false)} onCreated={load} />
      <ResetPasswordModal user={resetting} onClose={() => setResetting(null)} onDone={setNotice} />
    </div>
  )
}
