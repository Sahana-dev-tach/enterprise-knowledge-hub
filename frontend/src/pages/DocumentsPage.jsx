import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth, PERMISSIONS } from '../auth/AuthContext'
import Icon from '../components/Icon'
import {
  Alert, Button, Card, ConfirmDialog, EmptyState, FileTypeIcon,
  PageHeader, PageLoader, Spinner, StatusBadge, TagBadge
} from '../components/ui'
import { ACCESS_TAG_INFO, formatBytes, timeAgo } from '../utils/format'

const SUPPORTED = ['.pdf', '.docx', '.xlsx', '.csv', '.txt']
const MAX_FILES = 20
const MAX_SIZE_MB = 50
const IN_PROGRESS = ['queued', 'processing']
const POLL_INTERVAL_MS = 2500

function fileExtension(name) {
  const index = name.lastIndexOf('.')
  return index >= 0 ? name.slice(index).toLowerCase() : ''
}

// Checks done in the browser for quick feedback; the server checks again.
function checkFile(file) {
  if (!SUPPORTED.includes(fileExtension(file.name))) return `Unsupported type (${fileExtension(file.name) || 'none'})`
  if (file.size === 0) return 'File is empty'
  if (file.size > MAX_SIZE_MB * 1024 * 1024) return `Larger than ${MAX_SIZE_MB} MB`
  return null
}

// --------------------------------
// UPLOAD PANEL
// --------------------------------

function UploadPanel({ onUploaded }) {
  const { user } = useAuth()
  const inputRef = useRef(null)
  const [files, setFiles] = useState([])
  const [tags, setTags] = useState(() => (user.access_tags.includes('internal') ? ['internal'] : [user.access_tags[0]]))
  const [dragging, setDragging] = useState(false)
  const [progress, setProgress] = useState(null)
  const [results, setResults] = useState(null)
  const [error, setError] = useState('')

  const addFiles = (fileList) => {
    // Copy the files now: the browser empties the list when the file
    // input is reset straight after choosing, before React reads it.
    const picked = Array.from(fileList)
    setResults(null)
    setError('')
    setFiles((current) => {
      const known = new Set(current.map((f) => `${f.file.name}:${f.file.size}`))
      const added = picked
        .filter((file) => !known.has(`${file.name}:${file.size}`))
        .map((file) => ({ file, problem: checkFile(file) }))
      return [...current, ...added].slice(0, MAX_FILES)
    })
  }

  const toggleTag = (tag) =>
    setTags((current) => (current.includes(tag) ? current.filter((t) => t !== tag) : [...current, tag]))

  const validFiles = files.filter((f) => !f.problem)

  const handleUpload = async () => {
    setError('')
    const form = new FormData()
    validFiles.forEach(({ file }) => form.append('files', file))
    tags.forEach((tag) => form.append('access_tags', tag))

    setProgress(0)
    try {
      const response = await api.upload('/documents', form, setProgress)
      setResults(response)
      setFiles([])
      onUploaded()
    } catch (err) {
      setError(err.message)
    } finally {
      setProgress(null)
    }
  }

  const uploading = progress !== null

  return (
    <Card className="mb-6 p-5">
      <div className="flex flex-col gap-5 lg:flex-row">
        {/* Drop zone */}
        <div
          onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => { e.preventDefault(); setDragging(false); addFiles(e.dataTransfer.files) }}
          onClick={() => !uploading && inputRef.current?.click()}
          onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && inputRef.current?.click()}
          role="button"
          tabIndex={0}
          className={`flex flex-1 cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-8 text-center transition-colors ${
            dragging ? 'border-brand-500 bg-brand-50' : 'border-slate-300 hover:border-brand-400 hover:bg-slate-50'
          }`}
        >
          <span className="flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600">
            <Icon name="upload" className="h-6 w-6" />
          </span>
          <p className="mt-3 text-sm font-medium text-slate-900">
            Drop files here or <span className="text-brand-600">browse</span>
          </p>
          <p className="mt-1 text-xs text-slate-500">
            PDF, Word, Excel, CSV or text · up to {MAX_FILES} files · {MAX_SIZE_MB} MB each
          </p>
          <input
            ref={inputRef}
            type="file"
            multiple
            accept={SUPPORTED.join(',')}
            className="hidden"
            onChange={(e) => { addFiles(e.target.files); e.target.value = '' }}
          />
        </div>

        {/* Selected files and options */}
        <div className="flex w-full flex-col lg:w-96">
          <div className="mb-3">
            <span className="label">Who can access these documents?</span>
            <div className="flex flex-wrap gap-2">
              {user.access_tags.map((tag) => (
                <label
                  key={tag}
                  className={`flex cursor-pointer items-center gap-2 rounded-lg px-3 py-1.5 text-sm ring-1 ring-inset ${
                    tags.includes(tag) ? 'bg-brand-50 text-brand-700 ring-brand-300' : 'bg-white text-slate-600 ring-slate-300'
                  }`}
                >
                  <input type="checkbox" className="sr-only" checked={tags.includes(tag)} onChange={() => toggleTag(tag)} />
                  {tags.includes(tag) && <Icon name="check" className="h-4 w-4" />}
                  {ACCESS_TAG_INFO[tag]?.label || tag}
                </label>
              ))}
            </div>
            <p className="mt-1.5 text-xs text-slate-500">Users need every selected tag to see a document.</p>
          </div>

          {files.length > 0 && (
            <ul className="mb-3 max-h-48 space-y-1.5 overflow-y-auto">
              {files.map(({ file, problem }, index) => (
                <li key={`${file.name}-${index}`} className="flex items-center gap-2 rounded-lg bg-slate-50 px-3 py-2 text-sm">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium text-slate-800">{file.name}</span>
                    <span className={`text-xs ${problem ? 'text-rose-600' : 'text-slate-500'}`}>
                      {problem || formatBytes(file.size)}
                    </span>
                  </span>
                  <button
                    onClick={() => setFiles((current) => current.filter((_, i) => i !== index))}
                    className="rounded p-1 text-slate-400 hover:bg-slate-200 hover:text-slate-600"
                    aria-label={`Remove ${file.name}`}
                    disabled={uploading}
                  >
                    <Icon name="x" className="h-4 w-4" />
                  </button>
                </li>
              ))}
            </ul>
          )}

          {uploading && (
            <div className="mb-3">
              <div className="mb-1 flex justify-between text-xs text-slate-600">
                <span>{progress < 100 ? 'Uploading…' : 'Saving…'}</span>
                <span className="tabular-nums">{progress}%</span>
              </div>
              <div className="h-2 rounded-full bg-slate-100">
                <div className="h-2 rounded-full bg-brand-500 transition-all" style={{ width: `${progress}%` }} />
              </div>
            </div>
          )}

          {error && <div className="mb-3"><Alert onClose={() => setError('')}>{error}</Alert></div>}

          <Button
            icon="upload"
            className="mt-auto w-full"
            disabled={uploading || validFiles.length === 0 || tags.length === 0}
            onClick={handleUpload}
          >
            {uploading ? 'Uploading…' : `Upload ${validFiles.length || ''} file${validFiles.length === 1 ? '' : 's'}`}
          </Button>
        </div>
      </div>

      {results && (
        <div className="mt-5 border-t border-slate-200 pt-4">
          <div className="mb-2 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-900">Upload results</h3>
            <button onClick={() => setResults(null)} className="text-xs text-slate-500 hover:text-slate-700">Dismiss</button>
          </div>
          <ul className="space-y-1.5">
            {results.map((result, index) => (
              <li key={index} className="flex flex-wrap items-center gap-2 text-sm">
                <StatusBadge status={result.status} />
                <span className="font-medium text-slate-800">{result.filename}</span>
                {result.reason && <span className="text-slate-500">— {result.reason}</span>}
                {result.status === 'queued' && <span className="text-slate-500">— processing in the background</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  )
}

// --------------------------------
// DOCUMENT ACTIONS
// --------------------------------

function DocumentActions({ doc, onAsk, onReplace, onDelete, busy }) {
  const replaceInput = useRef(null)
  const ready = doc.status === 'ready'
  const inProgress = IN_PROGRESS.includes(doc.status)

  return (
    <div className="flex items-center justify-end gap-1">
      {ready && (
        <>
          <Button variant="ghost" size="sm" icon="chat" onClick={() => onAsk(doc)} title="Ask about this document">
            <span className="hidden xl:inline">Ask</span>
          </Button>
          <a
            href={api.downloadUrl(doc.id)}
            className="inline-flex h-8 items-center rounded-lg px-2 text-slate-600 hover:bg-slate-100 hover:text-slate-900"
            title="Download"
            aria-label={`Download ${doc.filename}`}
          >
            <Icon name="download" className="h-4 w-4" />
          </a>
        </>
      )}
      {doc.can_manage && !inProgress && (
        <>
          <button
            onClick={() => replaceInput.current?.click()}
            className="inline-flex h-8 items-center rounded-lg px-2 text-slate-600 hover:bg-slate-100 hover:text-slate-900 disabled:opacity-40"
            title="Upload a new version"
            aria-label={`Replace ${doc.filename}`}
            disabled={busy}
          >
            {busy ? <Spinner className="h-4 w-4" /> : <Icon name="swap" className="h-4 w-4" />}
          </button>
          <input
            ref={replaceInput}
            type="file"
            accept={SUPPORTED.join(',')}
            className="hidden"
            onChange={(e) => { if (e.target.files[0]) onReplace(doc, e.target.files[0]); e.target.value = '' }}
          />
          <button
            onClick={() => onDelete(doc)}
            className="inline-flex h-8 items-center rounded-lg px-2 text-slate-600 hover:bg-rose-50 hover:text-rose-600"
            title="Delete"
            aria-label={`Delete ${doc.filename}`}
          >
            <Icon name="trash" className="h-4 w-4" />
          </button>
        </>
      )}
    </div>
  )
}

// --------------------------------
// PAGE
// --------------------------------

export default function DocumentsPage() {
  const { can } = useAuth()
  const navigate = useNavigate()

  const [documents, setDocuments] = useState(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const [toDelete, setToDelete] = useState(null)
  const [deleting, setDeleting] = useState(false)
  const [replacingId, setReplacingId] = useState(null)

  const load = useCallback(() => {
    return api.get('/documents')
      .then((data) => { setDocuments(data); setError('') })
      .catch((err) => setError(err.message))
  }, [])

  useEffect(() => { load() }, [load])

  // Refresh automatically while documents are being processed.
  const hasActiveDocuments = documents?.some((doc) => IN_PROGRESS.includes(doc.status))
  useEffect(() => {
    if (!hasActiveDocuments) return
    const timer = setInterval(load, POLL_INTERVAL_MS)
    return () => clearInterval(timer)
  }, [hasActiveDocuments, load])

  const filtered = useMemo(() => {
    if (!documents) return []
    const term = search.trim().toLowerCase()
    return documents.filter((doc) =>
      (statusFilter === 'all' || doc.status === statusFilter ||
        (statusFilter === 'in_progress' && IN_PROGRESS.includes(doc.status))) &&
      (!term || doc.filename.toLowerCase().includes(term))
    )
  }, [documents, search, statusFilter])

  const handleAsk = (doc) => navigate('/assistant', { state: { attach: [doc.id] } })

  const handleReplace = async (doc, file) => {
    setReplacingId(doc.id)
    setError('')
    const form = new FormData()
    form.append('file', file)
    try {
      const result = await api.replace(`/documents/${doc.id}/file`, form)
      setNotice(result.reason || `A new version of "${doc.filename}" is being processed. The current version stays available until it is ready.`)
      load()
    } catch (err) {
      setError(err.message)
    } finally {
      setReplacingId(null)
    }
  }

  const confirmDelete = async () => {
    setDeleting(true)
    try {
      await api.delete(`/documents/${toDelete.id}`)
      setNotice(`"${toDelete.filename}" was deleted.`)
      setToDelete(null)
      load()
    } catch (err) {
      setError(err.message)
      setToDelete(null)
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="mx-auto max-w-7xl p-6 lg:p-8">
      <PageHeader
        title="Documents"
        description="Documents you have access to. Ready documents can be searched by the Knowledge Assistant."
        actions={<Button variant="secondary" icon="refresh" onClick={load}>Refresh</Button>}
      />

      {can(PERMISSIONS.UPLOAD) && <UploadPanel onUploaded={load} />}

      <div className="mb-4 space-y-3">
        {error && <Alert onClose={() => setError('')}>{error}</Alert>}
        {notice && <Alert type="success" onClose={() => setNotice('')}>{notice}</Alert>}
      </div>

      <Card>
        <div className="flex flex-col gap-3 border-b border-slate-200 p-4 sm:flex-row sm:items-center">
          <div className="relative flex-1">
            <Icon name="search" className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="search"
              placeholder="Search by file name"
              className="input pl-9"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label="Search documents"
            />
          </div>
          <select
            className="input sm:w-48"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            aria-label="Filter by status"
          >
            <option value="all">All statuses</option>
            <option value="ready">Ready</option>
            <option value="in_progress">Queued / processing</option>
            <option value="failed">Failed</option>
            <option value="rejected">Rejected</option>
            <option value="duplicate">Duplicate</option>
          </select>
        </div>

        {documents === null ? (
          <PageLoader />
        ) : filtered.length === 0 ? (
          <EmptyState title={documents.length ? 'No matching documents' : 'No documents yet'}>
            {documents.length
              ? 'Try a different search or filter.'
              : can(PERMISSIONS.UPLOAD) ? 'Drop files above to add them to the knowledge base.' : 'Documents shared with you will appear here.'}
          </EmptyState>
        ) : (
          <>
            {/* Table on larger screens */}
            <div className="hidden overflow-x-auto md:block">
              <table className="min-w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-200 text-left text-xs font-medium uppercase tracking-wide text-slate-500">
                    <th className="px-4 py-3">Document</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3">Access</th>
                    <th className="px-4 py-3 text-right">Sections</th>
                    <th className="px-4 py-3">Updated</th>
                    <th className="px-4 py-3"><span className="sr-only">Actions</span></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filtered.map((doc) => (
                    <tr key={doc.id} className="hover:bg-slate-50/60">
                      <td className="max-w-xs px-4 py-3">
                        <div className="flex items-center gap-3">
                          <FileTypeIcon type={doc.file_type} />
                          <div className="min-w-0">
                            <div className="truncate font-medium text-slate-900" title={doc.filename}>{doc.filename}</div>
                            <div className="text-xs text-slate-500">
                              {formatBytes(doc.file_size)}{doc.uploaded_by && ` · ${doc.uploaded_by}`}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge status={doc.status} />
                        {doc.status_reason && <div className="mt-1 max-w-[16rem] text-xs text-slate-500">{doc.status_reason}</div>}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap gap-1">{doc.access_tags.map((tag) => <TagBadge key={tag} tag={tag} />)}</div>
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums text-slate-600">{doc.status === 'ready' ? doc.chunk_count : '—'}</td>
                      <td className="whitespace-nowrap px-4 py-3 text-slate-500">{timeAgo(doc.updated_at)}</td>
                      <td className="px-4 py-3">
                        <DocumentActions doc={doc} onAsk={handleAsk} onReplace={handleReplace} onDelete={setToDelete} busy={replacingId === doc.id} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Cards on small screens */}
            <ul className="divide-y divide-slate-100 md:hidden">
              {filtered.map((doc) => (
                <li key={doc.id} className="p-4">
                  <div className="flex items-start gap-3">
                    <FileTypeIcon type={doc.file_type} />
                    <div className="min-w-0 flex-1">
                      <div className="truncate font-medium text-slate-900">{doc.filename}</div>
                      <div className="mt-1 flex flex-wrap items-center gap-1.5">
                        <StatusBadge status={doc.status} />
                        {doc.access_tags.map((tag) => <TagBadge key={tag} tag={tag} />)}
                      </div>
                      {doc.status_reason && <p className="mt-1 text-xs text-slate-500">{doc.status_reason}</p>}
                      <p className="mt-1 text-xs text-slate-500">{formatBytes(doc.file_size)} · {timeAgo(doc.updated_at)}</p>
                    </div>
                  </div>
                  <div className="mt-2">
                    <DocumentActions doc={doc} onAsk={handleAsk} onReplace={handleReplace} onDelete={setToDelete} busy={replacingId === doc.id} />
                  </div>
                </li>
              ))}
            </ul>
          </>
        )}
      </Card>

      <ConfirmDialog
        open={Boolean(toDelete)}
        title="Delete document?"
        message={`"${toDelete?.filename}" will be removed from the knowledge base and can no longer be searched. This cannot be undone.`}
        confirmLabel="Delete"
        danger
        busy={deleting}
        onConfirm={confirmDelete}
        onCancel={() => setToDelete(null)}
      />
    </div>
  )
}
