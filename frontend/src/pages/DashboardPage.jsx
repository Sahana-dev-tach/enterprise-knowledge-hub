import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth, PERMISSIONS } from '../auth/AuthContext'
import Icon from '../components/Icon'
import { Alert, Card, EmptyState, FileTypeIcon, PageHeader, PageLoader, StatusBadge, TagBadge } from '../components/ui'
import { timeAgo } from '../utils/format'

function StatCard({ icon, label, value, hint, tone = 'brand' }) {
  const tones = {
    brand: 'bg-brand-50 text-brand-600',
    green: 'bg-emerald-50 text-emerald-600',
    amber: 'bg-amber-50 text-amber-600',
    slate: 'bg-slate-100 text-slate-600'
  }
  return (
    <Card className="p-5">
      <div className="flex items-center gap-4">
        <span className={`flex h-11 w-11 items-center justify-center rounded-lg ${tones[tone]}`}>
          <Icon name={icon} className="h-5 w-5" />
        </span>
        <div>
          <div className="text-sm text-slate-500">{label}</div>
          <div className="text-2xl font-semibold tabular-nums text-slate-900">{value}</div>
        </div>
      </div>
      {hint && <div className="mt-3 text-xs text-slate-500">{hint}</div>}
    </Card>
  )
}

function greeting() {
  const hour = new Date().getHours()
  if (hour < 12) return 'Good morning'
  if (hour < 18) return 'Good afternoon'
  return 'Good evening'
}

export default function DashboardPage() {
  const { user, can } = useAuth()
  const [stats, setStats] = useState(null)
  const [documents, setDocuments] = useState([])
  const [error, setError] = useState('')

  useEffect(() => {
    Promise.all([api.get('/documents/stats'), api.get('/documents')])
      .then(([statsData, documentsData]) => {
        setStats(statsData)
        setDocuments(documentsData)
      })
      .catch((err) => setError(err.message))
  }, [])

  if (error) return <div className="p-6 lg:p-8"><Alert>{error}</Alert></div>
  if (!stats) return <PageLoader />

  const inProgress = (stats.by_status.queued || 0) + (stats.by_status.processing || 0)
  const fileTypes = Object.entries(stats.by_file_type).sort((a, b) => b[1] - a[1])
  const maxTypeCount = Math.max(1, ...fileTypes.map(([, count]) => count))
  const recent = documents.slice(0, 6)

  return (
    <div className="mx-auto max-w-7xl p-6 lg:p-8">
      <PageHeader
        title={`${greeting()}, ${user.full_name.split(' ')[0]}`}
        description="An overview of the knowledge base you can access."
        actions={
          <>
            {can(PERMISSIONS.UPLOAD) && (
              <Link to="/documents" className="inline-flex h-10 items-center gap-2 rounded-lg bg-white px-4 text-sm font-medium text-slate-700 ring-1 ring-inset ring-slate-300 hover:bg-slate-50">
                <Icon name="upload" className="h-[18px] w-[18px]" /> Upload documents
              </Link>
            )}
            <Link to="/assistant" className="inline-flex h-10 items-center gap-2 rounded-lg bg-brand-600 px-4 text-sm font-medium text-white hover:bg-brand-700">
              <Icon name="chat" className="h-[18px] w-[18px]" /> Ask a question
            </Link>
          </>
        }
      />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard icon="document" label="Documents" value={stats.total_documents} hint="Visible to you" />
        <StatCard icon="check" label="Ready to search" value={stats.ready_documents} tone="green" />
        <StatCard icon="layers" label="Searchable sections" value={stats.total_chunks.toLocaleString()} tone="slate" hint="Text chunks in the index" />
        <StatCard icon="clock" label="Processing" value={inProgress} tone="amber" hint={inProgress ? 'Updating in the background' : 'Nothing waiting'} />
      </div>

      <div className="mt-6 grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
            <h2 className="text-sm font-semibold text-slate-900">Recent documents</h2>
            <Link to="/documents" className="text-sm font-medium text-brand-600 hover:text-brand-700">View all</Link>
          </div>
          {recent.length === 0 ? (
            <EmptyState title="No documents yet">
              {can(PERMISSIONS.UPLOAD) ? 'Upload your first documents to start asking questions.' : 'Documents shared with you will appear here.'}
            </EmptyState>
          ) : (
            <ul className="divide-y divide-slate-100">
              {recent.map((doc) => (
                <li key={doc.id} className="flex items-center gap-3 px-5 py-3">
                  <FileTypeIcon type={doc.file_type} />
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-medium text-slate-900">{doc.filename}</div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
                      {doc.access_tags.map((tag) => <TagBadge key={tag} tag={tag} />)}
                      <span>· {timeAgo(doc.updated_at)}</span>
                    </div>
                  </div>
                  <StatusBadge status={doc.status} />
                </li>
              ))}
            </ul>
          )}
        </Card>

        <div className="space-y-6">
          <Card className="p-5">
            <h2 className="text-sm font-semibold text-slate-900">Ready documents by type</h2>
            {fileTypes.length === 0 ? (
              <p className="mt-3 text-sm text-slate-500">No ready documents yet.</p>
            ) : (
              <ul className="mt-4 space-y-3">
                {fileTypes.map(([type, count]) => (
                  <li key={type}>
                    <div className="mb-1 flex justify-between text-sm">
                      <span className="font-medium uppercase text-slate-700">{type}</span>
                      <span className="tabular-nums text-slate-500">{count}</span>
                    </div>
                    <div className="h-2 rounded-full bg-slate-100">
                      <div className="h-2 rounded-full bg-brand-500" style={{ width: `${(count / maxTypeCount) * 100}%` }} />
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card className="p-5">
            <h2 className="text-sm font-semibold text-slate-900">Your access</h2>
            <p className="mt-1 text-sm text-slate-500">You can search documents with these tags:</p>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {user.access_tags.map((tag) => <TagBadge key={tag} tag={tag} />)}
            </div>
          </Card>
        </div>
      </div>
    </div>
  )
}
