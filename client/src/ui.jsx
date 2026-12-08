import { useEffect, useState } from 'react'
import { Activity, ArrowRight, CircleAlert, FileText } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useSession } from './session'

export const statuses = {
  queued: 'Queued', processing: 'Processing', ready: 'Ready', needs_review: 'Extraction has limitations', failed: 'Failed',
}

export function formatDate(seconds) {
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(seconds * 1000)
}

export function Brand() {
  return <div className="brand"><span><Activity size={21} /></span> VitaAI</div>
}

export function PageHeading({ title, children, action }) {
  return <header className="page-heading">
    <div><h1>{title}</h1>{children && <p>{children}</p>}</div>{action}
  </header>
}

export function ErrorMessage({ error, retry }) {
  return error && <div className="notice error" role="alert">
    <CircleAlert size={18} aria-hidden="true" />
    <div>{error.message || error}{retry && <button type="button" className="text-button" onClick={retry}>Try again</button>}</div>
  </div>
}

export function Status({ value }) {
  return <span className={'badge badge-' + value}>{statuses[value] || value}</span>
}

export function ReportStatus({ report }) {
  const analysis = {
    analyzed: 'Analyzed', partially_analyzed: 'Some fields uncertain', needs_review: 'Some fields uncertain',
    ai_unavailable: 'AI analysis unavailable',
    written_report_required: 'Scan image · limited interpretation', unreadable: 'Unreadable',
  }[report.analysis_status]
  return analysis ? <span className={'badge badge-' + report.status}>{analysis}</span> : <Status value={report.status} />
}

export function Empty({ icon: Icon = FileText, title, children }) {
  return <div className="empty"><span className="tile"><Icon size={22} aria-hidden="true" /></span>
    <h3>{title}</h3>{children && <p>{children}</p>}
  </div>
}

export function DocumentList({ documents }) {
  return <ul className="row-list">
    {documents.map(item => <li key={item.id}>
      <Link to={'/records/' + item.id} className="list-row">
        <span className="tile"><FileText size={19} aria-hidden="true" /></span>
        <span className="row-name"><strong>{item.filename}</strong>
          <small>{item.uploaded_at ? formatDate(item.uploaded_at) : 'Upload date unavailable'}</small>
        </span>
        <ReportStatus report={item} /><ArrowRight className="row-arrow" size={17} aria-hidden="true" />
      </Link>
    </li>)}
  </ul>
}

export function useResource(path) {
  const { api } = useSession()
  const [state, setState] = useState(null)
  const [revision, setRevision] = useState(0)

  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    api(path, { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) setState({ path, revision, data })
    }).catch(error => {
      if (!controller.signal.aborted) setState(previous => ({ path, revision, error,
        data: previous?.path === path ? previous.data : undefined }))
    })
    return () => controller.abort()
  }, [api, path, revision])

  const current = state?.path === path ? state : null
  return { data: current?.data, error: current?.error, pending: Boolean(path && !current),
    refreshing: Boolean(current && current.revision !== revision),
    reload: () => setRevision(value => value + 1) }
}

export function Loading({ children = 'Loading…' }) {
  return <p className="loading" role="status">{children}</p>
}
