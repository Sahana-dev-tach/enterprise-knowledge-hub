// Formatting helpers shared by all pages.

export function formatBytes(bytes) {
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1)
  const value = bytes / 1024 ** index
  return `${value.toFixed(value >= 10 || index === 0 ? 0 : 1)} ${units[index]}`
}

export function formatDate(value) {
  if (!value) return '—'
  return new Date(value).toLocaleString(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit'
  })
}

export function timeAgo(value) {
  if (!value) return ''
  const seconds = Math.round((Date.now() - new Date(value).getTime()) / 1000)
  if (seconds < 60) return 'just now'
  const minutes = Math.round(seconds / 60)
  if (minutes < 60) return `${minutes} min ago`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours} h ago`
  const days = Math.round(hours / 24)
  if (days < 30) return `${days} d ago`
  return formatDate(value)
}

export function initials(name) {
  return (name || '?')
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join('')
}

export const ACCESS_TAG_INFO = {
  internal: { label: 'Internal', description: 'Company-internal documents', className: 'bg-sky-50 text-sky-700 ring-sky-200' },
  external: { label: 'External', description: 'Documents that can be shared externally', className: 'bg-emerald-50 text-emerald-700 ring-emerald-200' },
  pii: { label: 'PII', description: 'Documents with personal data', className: 'bg-rose-50 text-rose-700 ring-rose-200' }
}

export const ALL_ACCESS_TAGS = ['internal', 'external', 'pii']

export const ROLE_INFO = {
  viewer: { label: 'Viewer', description: 'Ask questions and view documents' },
  editor: { label: 'Editor', description: 'Viewer + upload and manage own documents' },
  admin: { label: 'Admin', description: 'Editor + manage users and all documents' }
}

export const PERMISSION_LABELS = {
  ask_questions: 'Ask the Knowledge Assistant',
  view_documents: 'View documents',
  upload_documents: 'Upload documents',
  manage_own_documents: 'Replace and delete own documents',
  manage_all_documents: 'Replace and delete any accessible document',
  manage_users: 'Manage users'
}
