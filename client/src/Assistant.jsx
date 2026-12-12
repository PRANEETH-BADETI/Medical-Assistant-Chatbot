import { useState } from 'react'
import { BookOpen, ExternalLink, MessageCircle, Plus, Send, Trash2 } from 'lucide-react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useSession } from './session'
import { Empty, ErrorMessage, Loading, PageHeading, useResource } from './ui'
import { ReplyText } from './ReplyText'
import { TrendChart } from './HealthPages'

const HISTORY_LIMIT = 20

function citationUrl(raw) {
  try {
    const url = new URL(raw)
    if (url.protocol === 'https:' && !url.username && !url.password) return url.href
  } catch {
    return null
  }
  return null
}

function Citation({ source }) {
  const url = citationUrl(source.url)
  return <li className="citation">
    {source.document_id
      ? <Link to={'/records/' + source.document_id + '?page=' + source.page + '#page-' + source.page}>
        <BookOpen size={16} /> {source.title} · Page {source.page}
      </Link>
      : url
        ? <a href={url} rel="noreferrer" target="_blank"><ExternalLink size={15} /> {source.title}</a>
        : <strong>{source.title}</strong>}
    {source.publisher && <small>{source.publisher}{source.version && ' · ' + source.version}</small>}
    {source.uncertain && <strong className="citation-note">Uncertain extraction</strong>}
    {source.corrected && <strong className="citation-note">Patient correction</strong>}
    <details><summary>View supporting excerpt</summary><p>{source.excerpt}</p></details>
  </li>
}

function Message({ message }) {
  const user = message.role === 'user'
  const grouped = [...new Map((message.citations || []).map(source => [source.document_id ? source.document_id + ':' + source.page : source.url || source.source_id, source])).values()]
  const actions = {verify_answer:'Revised details against report sources',get_patient_summary:'Read recorded history',search_medical_records:'Searched your records',get_latest_results:'Checked latest results',get_biomarker_history:'Read dated measurements',compare_biomarker_history:'Compared measurements over time',get_care_episodes:'Reviewed dated clinical records',get_medication_history:'Checked recorded medications',get_pending_followups:'Read clinician instructions',search_medical_knowledge:'Searched medical references'}
  return <li className={'message ' + (user ? 'message-user' : 'message-assistant')}>
    <h3>{user ? 'You' : 'VitaAI'}</h3>
    {user ? <p>{message.question}</p> : <ReplyText text={message.answer} />}
    {!user && message.answer_mode === 'extractive' && <small>Source excerpts · AI explanation is off</small>}
    {!!message.reports?.length && <ul className="citations" aria-label="Your reports">
      {message.reports.map(report => <li className="citation" key={report.id}>
        <Link to={'/records/' + report.id}>{report.filename}</Link>
      </li>)}
    </ul>}
    {!user && message.document_id && ['report_processing', 'report_failed', 'report_no_match', 'imaging_no_report'].includes(message.status) &&
      <Link className="text-button" to={'/records/' + message.document_id}>Open report</Link>}
    {message.trends?.map((series,i)=><details className="citation" key={i}><summary>{series.name} over time</summary><TrendChart series={series}/></details>)}
    {message.general_knowledge && <small className="notice">Includes general educational information without retrieved references</small>}
    {!!message.activity?.length && <details><summary>How this answer was prepared</summary><ul>{message.activity.map((a,i)=><li key={i}>{actions[a.tool] || 'Reviewed evidence'}</li>)}</ul></details>}
    {!!message.citations?.length && <ul className="citations" aria-label="Sources">
      {grouped.map((source, index) => <Citation key={source.source_id + ':' + index} source={source} />)}
    </ul>}
  </li>
}

export function Assistant() {
  const { api } = useSession()
  const { id } = useParams()
  const [params] = useSearchParams()
  const selected = params.get('document')
  const [offset, setOffset] = useState(0)
  const conversations = useResource('/conversations?limit=21&offset=' + offset)
  const navigate = useNavigate()
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState(null)

  async function create() {
    setCreating(true)
    setError(null)
    try {
      const thread = await api('/conversations', { method: 'POST' })
      navigate('/assistant/' + thread.id + (selected ? '?' + new URLSearchParams({ document: selected }) : ''))
      setOffset(0)
      conversations.reload()
    } catch (failure) {
      setError(failure)
    } finally {
      setCreating(false)
    }
  }

  return <>
    <PageHeading title="Assistant" action={<button className="button primary" onClick={create} disabled={creating}>
      <Plus size={18} /> {creating ? 'Creating…' : 'New conversation'}
    </button>}>Ask about your reports or look up general information. Replies link to their sources.</PageHeading>
    <ErrorMessage error={error} />
    <div className="chat-grid">
      <aside className="panel section history" aria-label="Conversation history">
        <h2>Conversations</h2>
        <ErrorMessage error={conversations.error} retry={conversations.reload} />
        {conversations.pending && <Loading />}
        {conversations.data?.length === 0 && <p>No conversations yet.</p>}
        <ul>{conversations.data?.slice(0, 20).map(thread => <li key={thread.id}>
          <Link aria-current={thread.id === id ? 'page' : undefined} to={'/assistant/' + thread.id}>
            <MessageCircle size={16} /> {thread.title || 'New conversation'}
          </Link>
        </li>)}</ul>
        {conversations.data && (offset > 0 || conversations.data.length > 20) && <div className="actions">
          <button className="button secondary" disabled={!offset} onClick={() => setOffset(offset - 20)}>Newer</button>
          <button className="button secondary" disabled={conversations.data.length <= 20} onClick={() => setOffset(offset + 20)}>Older</button>
        </div>}
      </aside>
      {id ? <Thread key={id + ':' + (selected || '')} id={id} selected={selected} onSent={conversations.reload} onDelete={() => {
        navigate('/assistant')
        setOffset(0)
        conversations.reload()
      }} /> : <section className="panel section">
        <Empty icon={MessageCircle} title={selected ? 'Start a conversation about this report' : 'Start a conversation'}>
          Create a new conversation or open one from your history.
        </Empty>
      </section>}
    </div>
  </>
}

function Thread({ id, selected, onDelete, onSent }) {
  const { api } = useSession()
  const path = '/conversations/' + id + '/messages'
  const history = useResource(path + '?limit=' + HISTORY_LIMIT)
  const report = useResource(selected ? '/documents/' + selected : null)
  const [added, setAdded] = useState([])
  const [older, setOlder] = useState([])
  const [hasOlder, setHasOlder] = useState(true)
  const [question, setQuestion] = useState('')
  const [scope, setScope] = useState(selected ? 'records' : 'auto')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState('')
  const [confirm, setConfirm] = useState(false)
  const messages = [...older, ...(history.data || []), ...added]
  const useReport = selected && scope === 'records'
  const canSend = !busy && Boolean(question.trim()) && (!useReport || Boolean(report.data))

  async function send(event) {
    event.preventDefault()
    if (!canSend) return
    setBusy('send')
    setError(null)
    try {
      const exchange = await api(path, { method: 'POST',
        body: { question: question.trim(), scope, document_id: useReport ? selected : null } })
      setAdded(current => [...current, exchange.user, exchange.assistant])
      setQuestion('')
      onSent()
    } catch (failure) {
      setError(failure)
      setOlder([])
      setAdded([])
      setHasOlder(true)
      history.reload()
    } finally {
      setBusy('')
    }
  }

  async function loadOlder() {
    setBusy('older')
    setError(null)
    try {
      const entries = await api(path + '?' + new URLSearchParams({ before: messages[0].sequence, limit: HISTORY_LIMIT }))
      setOlder(current => [...entries, ...current])
      setHasOlder(entries.length === HISTORY_LIMIT)
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy('')
    }
  }

  async function remove() {
    setBusy('delete')
    setError(null)
    try {
      await api('/conversations/' + id, { method: 'DELETE' })
      onDelete()
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy('')
    }
  }

  return <section className="panel section thread">
    <div className="section-head"><h2>Conversation</h2>
      <button className="button secondary danger" aria-expanded={confirm} disabled={!!busy} onClick={() => setConfirm(!confirm)}>
        <Trash2 size={16} /> Delete chat
      </button>
    </div>
    {confirm && <div className="notice"><p>Delete this conversation and its saved questions?</p>
      <button className="button danger-fill" disabled={!!busy} onClick={remove}>{busy === 'delete' ? 'Deleting…' : 'Confirm deletion'}</button>
    </div>}
    <ErrorMessage error={history.error} retry={history.reload} />
    {busy === 'send' && <p className="loading" role="status">Reading your question and checking the available sources...</p>}
    <ErrorMessage error={error} />
    {history.pending && <Loading>Loading conversation…</Loading>}
    {hasOlder && (history.data?.length === HISTORY_LIMIT || older.length > 0) && messages[0]?.sequence > 1 &&
      <button className="button secondary" disabled={!!busy} onClick={loadOlder}>Load older messages</button>}
    {history.data && messages.length === 0 && <Empty icon={MessageCircle} title="Ask your first question">
      Try “What is a CBC?” or ask about a result in your records.
    </Empty>}
    <ol className="messages" aria-live="polite" aria-label="Messages">{messages.map(message => <Message key={message.id} message={message} />)}</ol>
    {history.data && <form className="stack composer" onSubmit={send}>
      <label>Sources<select value={scope} onChange={event => setScope(event.target.value)} disabled={!!busy}>
        <option value="auto">Choose automatically</option>
        <option value="records">{report.data ? 'Report · ' + report.data.filename : 'My records'}</option>
        <option value="general">General information</option>
      </select></label>
      <ErrorMessage error={scope === 'records' && report.error} retry={report.reload} />
      <label>Your question<textarea maxLength={1200} rows={3} value={question}
        onChange={event => setQuestion(event.target.value)} disabled={!!busy} required /></label>
      <div className="actions"><button className="button primary"
        disabled={!canSend}>
        <Send size={16} /> {busy === 'send' ? 'Asking…' : 'Send'}
      </button><small>Educational information only.</small></div>
    </form>}
  </section>
}
