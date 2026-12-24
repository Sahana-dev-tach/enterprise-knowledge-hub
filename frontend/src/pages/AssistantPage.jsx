import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import Icon from '../components/Icon'
import Markdown from '../components/Markdown'
import { Alert, Button, FileTypeIcon, Modal, Spinner } from '../components/ui'
import { timeAgo } from '../utils/format'

const SUGGESTIONS = [
  'How many days of annual leave do employees get?',
  'Summarise the remote working policy.',
  'What is the process for customer refunds?',
  'Which products cost more than £500?'
]

// --------------------------------
// CITATIONS
// --------------------------------

function Citation({ citation, index }) {
  const [open, setOpen] = useState(false)
  const location = [
    citation.page_number && `Page ${citation.page_number}`,
    citation.section && `Section: ${citation.section}`,
    citation.content_type && citation.content_type !== 'text' && citation.content_type
  ].filter(Boolean).join(' · ')

  return (
    <li className="rounded-lg bg-white ring-1 ring-slate-200">
      <button
        onClick={() => setOpen(!open)}
        className="flex w-full items-center gap-3 px-3 py-2 text-left"
        aria-expanded={open}
      >
        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-brand-50 text-xs font-semibold text-brand-700">
          {index + 1}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium text-slate-800">{citation.document_name || 'Document'}</span>
          {location && <span className="block truncate text-xs capitalize text-slate-500">{location}</span>}
        </span>
        <Icon name={open ? 'chevronDown' : 'chevronRight'} className="h-4 w-4 text-slate-400" />
      </button>
      {open && (
        <div className="border-t border-slate-100 px-3 py-2">
          <p className="whitespace-pre-wrap text-xs leading-relaxed text-slate-600">{citation.excerpt}…</p>
          {citation.document_id && (
            <a
              href={api.downloadUrl(citation.document_id)}
              className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-brand-600 hover:text-brand-700"
            >
              <Icon name="download" className="h-3.5 w-3.5" /> Open document
            </a>
          )}
        </div>
      )}
    </li>
  )
}

// --------------------------------
// MESSAGES
// --------------------------------

function Message({ message, documentNames }) {
  if (message.role === 'user') {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] sm:max-w-[75%]">
          <div className="rounded-2xl rounded-br-md bg-brand-600 px-4 py-2.5 text-sm text-white">
            <p className="whitespace-pre-wrap">{message.content}</p>
          </div>
          {message.attached_document_ids?.length > 0 && (
            <div className="mt-1.5 flex flex-wrap justify-end gap-1">
              {message.attached_document_ids.map((id) => (
                <span key={id} className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
                  <Icon name="paperclip" className="h-3 w-3" />
                  {documentNames[id] || 'Document'}
                </span>
              ))}
            </div>
          )}
        </div>
      </div>
    )
  }

  const blocked = message.blocked
  return (
    <div className="flex gap-3">
      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-600 text-white">
        <Icon name="sparkles" className="h-4 w-4" />
      </span>
      <div className="min-w-0 flex-1">
        <div className={`rounded-2xl rounded-tl-md px-4 py-3 text-sm ring-1 ${
          blocked ? 'bg-amber-50 text-amber-900 ring-amber-200' : 'bg-white text-slate-800 ring-slate-200'
        }`}>
          <div className="answer leading-relaxed">
            <Markdown
              text={message.content}
              streaming={message.streaming}
              after={message.streaming && (
                <span className="ml-0.5 inline-block h-4 w-1.5 animate-pulse rounded-sm bg-slate-400 align-text-bottom" aria-hidden="true" />
              )}
            />
          </div>
        </div>
        {message.citations?.length > 0 && (
          <div className="mt-3">
            <div className="mb-1.5 text-xs font-medium uppercase tracking-wide text-slate-500">Sources</div>
            <ul className="grid gap-1.5 sm:grid-cols-2">
              {message.citations.map((citation, index) => (
                <Citation key={index} citation={citation} index={index} />
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  )
}

// --------------------------------
// DOCUMENT PICKER
// --------------------------------

function DocumentPicker({ open, documents, selected, onClose, onChange }) {
  const [search, setSearch] = useState('')
  const [choice, setChoice] = useState(selected)

  useEffect(() => { if (open) { setChoice(selected); setSearch('') } }, [open, selected])

  const visible = documents.filter((doc) => doc.filename.toLowerCase().includes(search.trim().toLowerCase()))
  const toggle = (id) => setChoice((current) => (current.includes(id) ? current.filter((x) => x !== id) : [...current, id]))

  return (
    <Modal
      open={open}
      title="Search specific documents"
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={() => setChoice([])}>Clear</Button>
          <Button onClick={() => { onChange(choice); onClose() }}>
            {choice.length ? `Use ${choice.length} document${choice.length === 1 ? '' : 's'}` : 'Search all documents'}
          </Button>
        </>
      }
    >
      <p className="mb-3 text-sm text-slate-500">
        Only the selected documents will be searched. Leave empty to search everything you can access.
      </p>
      <input
        type="search"
        className="input mb-3"
        placeholder="Filter documents"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        aria-label="Filter documents"
      />
      {visible.length === 0 ? (
        <p className="py-6 text-center text-sm text-slate-500">No ready documents found.</p>
      ) : (
        <ul className="space-y-1">
          {visible.map((doc) => (
            <li key={doc.id}>
              <label className="flex cursor-pointer items-center gap-3 rounded-lg px-2 py-2 hover:bg-slate-50">
                <input
                  type="checkbox"
                  className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500"
                  checked={choice.includes(doc.id)}
                  onChange={() => toggle(doc.id)}
                />
                <FileTypeIcon type={doc.file_type} />
                <span className="min-w-0 flex-1 truncate text-sm text-slate-800">{doc.filename}</span>
              </label>
            </li>
          ))}
        </ul>
      )}
    </Modal>
  )
}

// --------------------------------
// PAGE
// --------------------------------

export default function AssistantPage() {
  const location = useLocation()
  const navigate = useNavigate()

  const [sessions, setSessions] = useState([])
  const [activeSessionId, setActiveSessionId] = useState(null)
  const [messages, setMessages] = useState([])
  const [documents, setDocuments] = useState([])
  const [attached, setAttached] = useState(location.state?.attach || [])
  const [question, setQuestion] = useState('')
  const [asking, setAsking] = useState(false)
  const [loadingSession, setLoadingSession] = useState(false)
  const [pickerOpen, setPickerOpen] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [error, setError] = useState('')
  const bottomRef = useRef(null)
  const inputRef = useRef(null)
  const streamRef = useRef(null) // AbortController of the answer being streamed

  // Stop a running answer (switching conversation, leaving the page).
  const stopStreaming = () => streamRef.current?.abort()
  useEffect(() => stopStreaming, [])

  const readyDocuments = useMemo(() => documents.filter((doc) => doc.status === 'ready'), [documents])
  const documentNames = useMemo(() => Object.fromEntries(documents.map((doc) => [doc.id, doc.filename])), [documents])

  const loadSessions = useCallback(() => api.get('/chat/sessions').then(setSessions).catch(() => {}), [])

  useEffect(() => {
    loadSessions()
    api.get('/documents').then(setDocuments).catch((err) => setError(err.message))
    // Clear the "attach" hint from the URL state after reading it.
    if (location.state?.attach) navigate(location.pathname, { replace: true })
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: asking ? 'auto' : 'smooth' })
  }, [messages, asking])

  const openSession = async (id) => {
    stopStreaming()
    setHistoryOpen(false)
    setError('')
    setLoadingSession(true)
    try {
      const detail = await api.get(`/chat/sessions/${id}`)
      setActiveSessionId(id)
      setMessages(detail.messages)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoadingSession(false)
    }
  }

  const newChat = () => {
    stopStreaming()
    setActiveSessionId(null)
    setMessages([])
    setAttached([])
    setError('')
    setHistoryOpen(false)
    inputRef.current?.focus()
  }

  const deleteSession = async (id) => {
    try {
      await api.delete(`/chat/sessions/${id}`)
      if (id === activeSessionId) newChat()
      loadSessions()
    } catch (err) {
      setError(err.message)
    }
  }

  const ask = async (text) => {
    const trimmed = (text ?? question).trim()
    if (!trimmed || asking) return

    setError('')
    setQuestion('')
    setAsking(true)

    const answerId = `local-${Date.now()}-answer`
    const updateAnswer = (change) => setMessages((current) => current.map(
      (message) => (message.id === answerId ? { ...message, ...change(message) } : message)
    ))

    setMessages((current) => [
      ...current,
      { id: `local-${Date.now()}`, role: 'user', content: trimmed, attached_document_ids: attached },
      { id: answerId, role: 'assistant', content: '', streaming: true }
    ])

    const controller = new AbortController()
    streamRef.current = controller
    let finished = false

    try {
      await api.stream('/chat/ask/stream', {
        question: trimmed,
        document_ids: attached,
        chat_session_id: activeSessionId
      }, (event, data) => {
        if (event === 'delta') {
          updateAnswer((message) => ({ content: message.content + data.text }))
        } else if (event === 'done') {
          finished = true
          updateAnswer(() => ({
            content: data.answer, citations: data.citations, blocked: data.blocked, streaming: false
          }))
          if (!activeSessionId) {
            setActiveSessionId(data.chat_session_id)
            loadSessions()
          }
        } else if (event === 'error') {
          throw new Error(data.message)
        }
      }, controller.signal)

      if (!finished) throw new Error('The answer was interrupted. Please try again.')
    } catch (err) {
      if (err.name !== 'AbortError') {
        // Nothing was saved: remove the question and partial answer, and
        // put the question back so it can be sent again.
        setError(err.message)
        setMessages((current) => current.filter((message) => message.id !== answerId).slice(0, -1))
        setQuestion(trimmed)
      }
    } finally {
      controller.abort() // releases the connection if it is still open
      if (streamRef.current === controller) streamRef.current = null
      setAsking(false)
      inputRef.current?.focus()
    }
  }

  const handleKeyDown = (event) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      ask()
    }
  }

  const history = (
    <div className="flex h-full flex-col">
      <div className="p-3">
        <Button icon="plus" className="w-full" onClick={newChat}>New conversation</Button>
      </div>
      <div className="px-4 pb-2 text-xs font-medium uppercase tracking-wide text-slate-500">History</div>
      <ul className="flex-1 space-y-0.5 overflow-y-auto px-2 pb-3">
        {sessions.length === 0 && <li className="px-2 py-2 text-sm text-slate-400">No conversations yet</li>}
        {sessions.map((session) => (
          <li key={session.id} className="group flex items-center">
            <button
              onClick={() => openSession(session.id)}
              className={`min-w-0 flex-1 rounded-lg px-2 py-2 text-left ${
                session.id === activeSessionId ? 'bg-brand-50 text-brand-700' : 'text-slate-700 hover:bg-slate-100'
              }`}
            >
              <span className="block truncate text-sm">{session.title}</span>
              <span className="block text-xs text-slate-400">{timeAgo(session.created_at)}</span>
            </button>
            <button
              onClick={() => deleteSession(session.id)}
              className="ml-1 rounded p-1.5 text-slate-400 opacity-0 hover:bg-rose-50 hover:text-rose-600 focus:opacity-100 group-hover:opacity-100"
              aria-label={`Delete conversation ${session.title}`}
            >
              <Icon name="trash" className="h-4 w-4" />
            </button>
          </li>
        ))}
      </ul>
    </div>
  )

  return (
    <div className="flex h-[calc(100vh-61px)] lg:h-screen">
      {/* Conversation history */}
      <aside className="hidden w-72 shrink-0 border-r border-slate-200 bg-white md:block">{history}</aside>

      {historyOpen && (
        <div className="fixed inset-0 z-40 md:hidden">
          <div className="absolute inset-0 bg-slate-900/40" onClick={() => setHistoryOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-72 bg-white shadow-xl">{history}</aside>
        </div>
      )}

      {/* Conversation */}
      <section className="flex min-w-0 flex-1 flex-col">
        <div className="flex items-center gap-3 border-b border-slate-200 bg-white px-4 py-3">
          <div className="min-w-0 flex-1">
            <h1 className="truncate text-sm font-semibold text-slate-900">
              {sessions.find((s) => s.id === activeSessionId)?.title || 'Knowledge Assistant'}
            </h1>
            <p className="truncate text-xs text-slate-500">Answers come only from documents you are allowed to access.</p>
          </div>
          <Button variant="secondary" size="sm" icon="clock" onClick={() => setHistoryOpen(true)} className="md:hidden">
            History
          </Button>
        </div>

        <div className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-3xl space-y-6 px-4 py-6">
            {loadingSession ? (
              <div className="flex justify-center py-20 text-brand-600"><Spinner className="h-7 w-7" /></div>
            ) : messages.length === 0 ? (
              <div className="py-12 text-center">
                <span className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-brand-600 text-white shadow-lg shadow-brand-600/20">
                  <Icon name="sparkles" className="h-7 w-7" />
                </span>
                <h2 className="mt-5 text-xl font-semibold text-slate-900">How can I help?</h2>
                <p className="mx-auto mt-2 max-w-md text-sm text-slate-500">
                  Ask about policies, procedures, products or people. I search your company documents and show where each answer comes from.
                </p>
                <div className="mx-auto mt-8 grid max-w-2xl gap-2 sm:grid-cols-2">
                  {SUGGESTIONS.map((suggestion) => (
                    <button
                      key={suggestion}
                      onClick={() => ask(suggestion)}
                      className="rounded-xl bg-white px-4 py-3 text-left text-sm text-slate-700 ring-1 ring-slate-200 hover:bg-slate-50 hover:ring-brand-300"
                    >
                      {suggestion}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              messages
                .filter((message) => !(message.streaming && !message.content))
                .map((message) => (
                  <Message key={message.id} message={message} documentNames={documentNames} />
                ))
            )}

            {asking && !messages.some((message) => message.streaming && message.content) && (
              <div className="flex items-center gap-3 text-sm text-slate-500">
                <span className="flex h-8 w-8 items-center justify-center rounded-full bg-brand-50 text-brand-600">
                  <Spinner className="h-4 w-4" />
                </span>
                Searching your documents…
              </div>
            )}
            <div ref={bottomRef} />
          </div>
        </div>

        {/* Question input */}
        <div className="border-t border-slate-200 bg-white px-4 py-3">
          <div className="mx-auto max-w-3xl">
            {error && <div className="mb-2"><Alert onClose={() => setError('')}>{error}</Alert></div>}

            {attached.length > 0 && (
              <div className="mb-2 flex flex-wrap items-center gap-1.5">
                <span className="text-xs text-slate-500">Searching only:</span>
                {attached.map((id) => (
                  <span key={id} className="inline-flex items-center gap-1 rounded-md bg-brand-50 py-0.5 pl-2 pr-1 text-xs font-medium text-brand-700">
                    {documentNames[id] || 'Document'}
                    <button
                      onClick={() => setAttached((current) => current.filter((x) => x !== id))}
                      className="rounded p-0.5 hover:bg-brand-100"
                      aria-label={`Remove ${documentNames[id] || 'document'}`}
                    >
                      <Icon name="x" className="h-3 w-3" />
                    </button>
                  </span>
                ))}
              </div>
            )}

            <div className="flex items-end gap-2 rounded-xl bg-white p-2 ring-1 ring-slate-300 focus-within:ring-2 focus-within:ring-brand-500">
              <button
                onClick={() => setPickerOpen(true)}
                className={`rounded-lg p-2 hover:bg-slate-100 ${attached.length ? 'text-brand-600' : 'text-slate-500'}`}
                title="Search specific documents"
                aria-label="Choose documents to search"
              >
                <Icon name="paperclip" className="h-5 w-5" />
              </button>
              <textarea
                ref={inputRef}
                rows={1}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={handleKeyDown}
                placeholder="Ask a question…"
                className="max-h-40 min-h-[40px] flex-1 resize-none border-0 bg-transparent px-1 py-2 text-sm placeholder:text-slate-400 focus:outline-none focus:ring-0"
                aria-label="Your question"
                maxLength={5000}
              />
              <Button onClick={() => ask()} disabled={asking || !question.trim()} className="shrink-0" aria-label="Send question">
                <Icon name="send" className="h-[18px] w-[18px]" />
              </Button>
            </div>
            <p className="mt-1.5 text-center text-xs text-slate-400">
              Press Enter to send, Shift+Enter for a new line. Check important answers against the cited sources.
            </p>
          </div>
        </div>
      </section>

      <DocumentPicker
        open={pickerOpen}
        documents={readyDocuments}
        selected={attached}
        onClose={() => setPickerOpen(false)}
        onChange={setAttached}
      />
    </div>
  )
}
