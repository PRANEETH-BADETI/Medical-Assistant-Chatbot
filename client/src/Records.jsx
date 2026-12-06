import { useEffect, useState } from 'react'
import { ArrowLeft, ChevronLeft, ChevronRight, Download, FileText, MessageCircle, Search, Trash2, Upload } from 'lucide-react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useSession } from './session'
import { DocumentList, Empty, ErrorMessage, Loading, PageHeading, ReportStatus, statuses, useResource } from './ui'

const PAGE_SIZE = 20
const fileTypes = ['application/pdf', 'image/jpeg', 'image/png']

export function Records() {
  const { api } = useSession()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const [error, setError] = useState(null)
  const [uploading, setUploading] = useState(false)
  const q = params.get('q') || ''
  const status = params.get('status') || ''
  const offset = Math.max(0, Number.parseInt(params.get('offset'), 10) || 0)
  const query = new URLSearchParams({ q, limit: PAGE_SIZE + 1, offset })
  if (Object.hasOwn(statuses, status)) query.set('status', status)
  const records = useResource('/documents?' + query)

  async function upload(event) {
    event.preventDefault()
    setError(null)
    const body = new FormData(event.currentTarget)
    const file = body.get('file')
    if (file.size > 10 * 1024 * 1024) {
      setError('Choose a file no larger than 10 MiB.')
      return
    }
    setUploading(true)
    try {
      const { document } = await api('/documents', { method: 'POST', body })
      navigate('/records/' + document.id)
    } catch (failure) {
      setError(failure)
    } finally {
      setUploading(false)
    }
  }

  function filter(event) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const next = new URLSearchParams()
    for (const [name, value] of fields) if (value.trim()) next.set(name, value.trim())
    setParams(next)
  }

  function paginate(next) {
    const update = new URLSearchParams(params)
    update.set('offset', next)
    setParams(update)
  }

  return <>
    <PageHeading title="My records">Upload a report, track processing, and review extracted results.</PageHeading>
    <section className="panel section" id="upload">
      <h2><Upload size={20} /> Upload a report</h2>
      <form className="upload-form" onSubmit={upload}>
        <label>Choose a file <small>PDF, PNG, or JPEG · Up to 10 MiB</small>
          <input name="file" type="file" accept=".pdf,.png,.jpg,.jpeg" required disabled={uploading} />
        </label>
        <button className="button primary" disabled={uploading}><Upload size={16} /> {uploading ? 'Uploading…' : 'Upload report'}</button>
      </form>
      <ErrorMessage error={error} />
    </section>
    <section className="panel section">
      <h2>Reports</h2>
      <form className="filters" key={q + ':' + status} onSubmit={filter}>
        <label>Filename<input name="q" type="search" placeholder="Search reports" maxLength={255} defaultValue={q} /></label>
        <label>Status<select name="status" defaultValue={status}>
          <option value="">All statuses</option>
          {Object.entries(statuses).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
        </select></label>
        <button className="button secondary"><Search size={16} /> Search</button>
        {(q || status) && <Link className="button secondary" to="/records">Clear</Link>}
      </form>
      {records.pending && <Loading />}
      <ErrorMessage error={records.error} retry={records.reload} />
      {records.data && (records.data.length ? <DocumentList documents={records.data.slice(0, PAGE_SIZE)} />
        : <Empty title={q || status ? 'No matching reports' : 'No reports yet'} />)}
      {records.data && (offset > 0 || records.data.length > PAGE_SIZE) && <div className="actions">
        <button className="button secondary" onClick={() => paginate(offset - PAGE_SIZE)} disabled={offset === 0}><ChevronLeft size={16} /> Previous</button>
        <button className="button secondary" onClick={() => paginate(offset + PAGE_SIZE)} disabled={records.data.length <= PAGE_SIZE}>Next <ChevronRight size={16} /></button>
      </div>}
    </section>
  </>
}

function useDocument(id) {
  const { api } = useSession()
  const [state, setState] = useState({})
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    let timer
    async function refresh() {
      try {
        const data = await api('/documents/' + id, { signal: controller.signal })
        if (controller.signal.aborted) return
        setState({ data })
        if (['queued', 'processing'].includes(data.status)) timer = setTimeout(refresh, 2500)
      } catch (error) {
        if (!controller.signal.aborted) setState(current => ({ ...current, error }))
      }
    }
    refresh()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [api, id, revision])
  return { ...state, refresh: () => { setState(current => ({ data: current.data })); setRevision(value => value + 1) } }
}

function Original({ document, page }) {
  const [open, setOpen] = useState(false)
  const [error, setError] = useState(null)
  const [url, setUrl] = useState(null)
  const { api } = useSession()
  const path = '/documents/' + document.id + '/download'
  const canPreview = fileTypes.includes(document.media_type)

  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    let created
    api(path, { signal: controller.signal, file: true }).then(blob => {
      if (!controller.signal.aborted) {
        created = URL.createObjectURL(new Blob([blob], { type: document.media_type }))
        setUrl(created)
      }
    }).catch(failure => {
      if (!controller.signal.aborted) { setError(failure); setOpen(false) }
    })
    return () => { controller.abort(); if (created) URL.revokeObjectURL(created) }
  }, [api, path, open, document.media_type])

  async function download() {
    setError(null)
    try {
      const blob = await api(path, { file: true })
      const downloadUrl = URL.createObjectURL(blob)
      const link = window.document.createElement('a')
      link.href = downloadUrl
      link.download = document.filename
      link.click()
      setTimeout(() => URL.revokeObjectURL(downloadUrl), 1000)
    } catch (failure) {
      setError(failure)
    }
  }

  return <section className="panel section">
    <h2><FileText size={19} /> Original report</h2>
    <div className="actions">
      {canPreview && <button className="button secondary" aria-expanded={open} onClick={() => {
        setError(null); setUrl(null); setOpen(!open)
      }}>{open ? 'Hide original' : 'View original'}</button>}
      <button className="button secondary" onClick={download}><Download size={17} /> Download</button>
    </div>
    <ErrorMessage error={error} />
    {open && !url && <Loading>Opening original…</Loading>}
    {open && url && (document.media_type === 'application/pdf'
      ? <iframe key={page} className="pdf-viewer" title="Original PDF report" src={url + '#page=' + (page || 1)} />
      : <img className="image-viewer" src={url} alt="Original uploaded report" />)}
  </section>
}

function Result({ row, documentId, update, reload }) {
  const { api } = useSession()
  const [edit, setEdit] = useState(false)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const values = row.correction || row.extracted

  async function save(event) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    const fields = new FormData(event.currentTarget)
    const body = Object.fromEntries([...fields].map(([key, value]) => [key, value.trim()]))
    try {
      const result = await api('/documents/' + documentId + '/results/' + row.id,
        { method: 'PATCH', body: { ...body, version: row.version } })
      update(result)
      setEdit(false)
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }

  return <li className="result">
    <div className="result-head"><div><h3>{values.name}</h3><strong>{values.value} {values.unit}</strong></div>
      <div className="actions">
        {row.uncertain && !row.correction && <span className="badge badge-needs_review">Uncertain extraction</span>}
        {row.correction && <span className="badge badge-ready">Corrected</span>}
        <Link to={'?page=' + row.page + '#page-' + row.page}>Page {row.page}</Link>
      </div>
    </div>
    <p>Printed reference: {values.reference || 'Unavailable'}</p>
    {['below', 'above', 'within'].includes(values.range_flag) && <p>Compared with printed range: {values.range_flag}</p>}
    <blockquote>{row.source_text}</blockquote>
    {row.correction && <p>Original extraction: {row.extracted.name} · {row.extracted.value} {row.extracted.unit}
      {row.extracted.reference && ' · Reference ' + row.extracted.reference}</p>}
    {edit ? <form className="stack" onSubmit={save}>
      <div className="field-grid">
        {Object.entries({ name: 'Test name', value: 'Value', unit: 'Unit', reference: 'Printed reference' }).map(([key, name]) =>
          <label key={key}>{name}<input name={key} defaultValue={values[key] ?? ''} maxLength={160}
            required={key === 'name' || key === 'value'} /></label>)}
      </div>
      <ErrorMessage error={error} />
      <div className="actions">
        {error?.status === 409
          ? <button type="button" className="button secondary" onClick={() => { setEdit(false); reload() }}>Reload current result</button>
          : <button className="button primary" disabled={busy}>{busy ? 'Saving…' : 'Save correction'}</button>}
        <button type="button" className="button secondary" disabled={busy} onClick={() => setEdit(false)}>Cancel</button>
      </div>
    </form> : <button className="button secondary" onClick={() => { setError(null); setEdit(true) }}>Edit extracted value</button>}
  </li>
}

export function ReportRoute() {
  const { id } = useParams()
  return <Report key={id} id={id} />
}

function Report({ id }) {
  const { api } = useSession()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const page = Math.max(1, Number.parseInt(params.get('page'), 10) || 1)
  const document = useDocument(id)
  const record = document.data
  const done = ['ready', 'needs_review'].includes(record?.status)
  const extraction = useResource(done ? '/documents/' + id + '/extraction' : null)
  const [updated, setUpdated] = useState({})
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)

  useEffect(() => {
    if (params.has('page') && extraction.data) {
      window.document.getElementById('page-' + page)?.scrollIntoView({ block: 'nearest' })
    }
  }, [params, page, extraction.data])

  async function act(remove) {
    setBusy(true)
    setError(null)
    try {
      if (remove) {
        await api('/documents/' + id, { method: 'DELETE' })
        navigate('/records')
      } else {
        await api('/jobs/' + record.job.id + '/retry', { method: 'POST' })
        document.refresh()
      }
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }

  return <>
    <Link className="back-link" to="/records"><ArrowLeft size={16} /> My records</Link>
    <ErrorMessage error={document.error} retry={document.refresh} />
    {!record && !document.error && <Loading />}
    {record && <>
      <PageHeading title={record.filename} action={<ReportStatus report={record} />}>
        {[record.kind?.replaceAll('_', ' '), record.report_date].filter(Boolean).join(' · ')}
      </PageHeading>
      <div className="actions report-actions">
        {done && <Link className="button primary" to={'/assistant?document=' + id}><MessageCircle size={17} /> Ask about this report</Link>}
        <button className="button secondary danger" aria-expanded={confirm} onClick={() => setConfirm(!confirm)}>
          <Trash2 size={16} /> Delete report
        </button>
      </div>
      <ErrorMessage error={error} />
      {confirm && <section className="panel section"><h2>Delete this report?</h2>
        <p>The original, extracted results and related citations will be removed.</p>
        <button className="button danger-fill" disabled={busy} onClick={() => act(true)}>{busy ? 'Deleting…' : 'Confirm deletion'}</button>
      </section>}
      {['queued', 'processing'].includes(record.status) && <Loading>Processing your report. This page updates automatically.</Loading>}
      {record.status === 'failed' && <section className="panel section">
        <h2>Processing failed</h2><p>{record.job?.error === 'invalid_document'
          ? 'The worker could not read this document.' : 'VitaAI could not process this report.'}</p>
        {record.job && <button className="button secondary" disabled={busy} onClick={() => act(false)}>Retry processing</button>}
      </section>}
      <div className="report-grid">
        <div>
          {extraction.pending && <Loading>Loading extracted results…</Loading>}
          <ErrorMessage error={extraction.error} retry={extraction.reload} />
          {extraction.data && <>
            {extraction.data.analysis?.status === 'written_report_required' && <p className="notice">
              This upload appears to be a scan image. A radiologist’s written findings help explain its clinical meaning. The image alone does not support a reliable diagnosis here.
            </p>}
            {extraction.data.analysis?.status === 'unreadable' && <p className="notice">
              The document was unreadable. Try uploading a sharper photo or a PDF copy.
            </p>}
            {extraction.data.analysis?.note && <p className="notice">{extraction.data.analysis.note}</p>}
            {record.job && extraction.data.can_retry_analysis &&
              <button className="button secondary" disabled={busy} onClick={() => act(false)}>Retry analysis</button>}
            {extraction.data.analysis?.summary && <section className="panel section">
              <h2>AI report explanation</h2>
              <p className="report-summary">{extraction.data.analysis.summary}</p>
            </section>}
            {extraction.data.analysis?.findings?.length > 0 && <section className="panel section">
              <h2>Recorded information</h2>
              <ul className="result-list">{extraction.data.analysis.findings.map((item, index) =>
                <li className="result" key={item.page + ':' + index}>
                  <strong>{item.label}</strong><p>{item.value}</p>
                  {item.uncertain && <small>Uncertain extraction</small>}
                  <Link to={'?page=' + item.page + '#page-' + item.page}>Page {item.page}</Link>
                </li>)}</ul>
            </section>}
            {record.status === 'needs_review' && <p className="notice">
              Extracted text may be incomplete. You can ask about the report now and correct any result you spot.
            </p>}
            <section className="panel section">
              <h2>Lab results</h2>
              {extraction.data.results.length ? <ul className="result-list">
                {extraction.data.results.map(row => <Result key={row.id} row={updated[row.id] || row} documentId={id}
                  update={result => setUpdated(current => ({ ...current, [row.id]: result }))}
                  reload={() => { setUpdated({}); extraction.reload() }} />)}
              </ul> : <Empty title="No structured lab results" />}
            </section>
            <section className="panel section"><h2>Source pages</h2>
              {extraction.data.pages.map(source => <details key={source.number} id={'page-' + source.number}
                open={source.number === page || undefined}>
                <summary>Page {source.number} · {source.method === 'ocr' ? 'OCR' : 'Extracted text'}
                  {source.uncertain && ' · Uncertain extraction'}</summary>
                <pre>{source.text || 'No text detected.'}</pre>
              </details>)}
              {!extraction.data.pages.length && <p>No page text is available.</p>}
            </section>
          </>}
        </div>
        <Original document={record} page={page} />
      </div>
    </>}
  </>
}
