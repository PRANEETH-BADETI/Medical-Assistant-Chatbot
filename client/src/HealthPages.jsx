import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useSession } from './session'
import { PageHeading, useResource, Loading, ErrorMessage } from './ui'

export function EvidenceLink({ source }) {
  return <Link to={'/records/' + (source.document_id || source.id) + (source.page ? '?page=' + source.page : '')}>{source.filename || 'Open report'}{source.date ? ` · ${source.date}` : ''}</Link>
}

export function TrendChart({ series }) {
  const points = series.points
  const times = points.map(p => Date.parse(p.date)), values = points.map(p => p.numeric)
  const left = Math.min(...times), duration = Math.max(...times) - left || 1
  const low = Math.min(...values), span = Math.max(...values) - low || 1
  const x = p => 40 + 520 * (Date.parse(p.date) - left) / duration
  const y = p => 145 - 115 * (p.numeric - low) / span
  return <>
    <svg className="trend-chart" viewBox="0 0 600 190" role="img" aria-label={`${series.name}, ${points.length} dated readings. Exact values are in the table below.`}>
      <line x1="40" x2="560" y1="150" y2="150" stroke="#ccdcd3" />
      <polyline fill="none" stroke="#278b75" strokeWidth="3" points={points.map(p => `${x(p)},${y(p)}`).join(' ')} />
      {points.map((p,i) => <circle key={i} cx={x(p)} cy={y(p)} r="5" fill="#205b48"><title>{p.date}: {p.canonical_value} {series.unit}</title></circle>)}
      <text x="40" y="177" fontSize="12" fill="currentColor">{points[0].date}</text>
      {points.length > 1 && <text x="560" y="177" textAnchor="end" fontSize="12" fill="currentColor">{points.at(-1).date}</text>}
    </svg>
    <div className="table-scroll"><table className="reading-table"><thead><tr><th>Date</th><th>Comparable value</th><th>Original / printed range</th><th>Source</th></tr></thead>
      <tbody>{points.map((p,i) => <tr key={i}><td>{p.date}</td><td>{p.canonical_value} {series.unit}</td>
        <td>{p.value} {p.original_unit}<small>{p.reference || 'No range printed'} · {p.flag || 'Unclassified'}</small></td><td><EvidenceLink source={p} /></td></tr>)}</tbody>
    </table></div>
  </>
}

export function Biomarkers() {
  const data = useResource('/health-history')
  const [search,setSearch] = useState('')
  const [selected,setSelected] = useState('')
  const all = data.data?.trends?.series || []
  const list = all.filter(s => s.name.toLowerCase().includes(search.toLowerCase()))
  const active = list.find(s => s.name + s.unit + s.context + s.specimen === selected) || list[0]
  return <>
    <PageHeading title="Biomarkers">Understand your measurements and how they have changed.</PageHeading>
    {data.pending && <Loading />}<ErrorMessage error={data.error} retry={data.reload} />
    <div className="biomarker-layout">
      <aside className="panel section"><label>Find a measurement<input value={search} onChange={e=>setSearch(e.target.value)} placeholder="Platelets, glucose…" /></label>
        <div className="biomarker-list">{list.map(s => {const key=s.name+s.unit+s.context+s.specimen;return <button className={active===s?'selected':''} key={key} onClick={()=>setSelected(key)}>
          <strong>{s.name}</strong><span>{s.points.at(-1).canonical_value} {s.unit}</span><small>{s.points.at(-1).date}</small></button>})}</div>
        {!list.length && <p>No comparable readings yet. Upload a dated report to begin.</p>}
      </aside>
      {active && <section className="panel section">
        <p className="eyebrow">YOUR MEASUREMENT HISTORY</p><h2>{active.name}</h2>
        <p>{active.points.length} readings · {active.unit} · {active.context} · {active.specimen}</p>
        {active.points.length>1 && <p className="notice">{active.direction} by {Math.abs(active.change).toLocaleString(undefined,{maximumFractionDigits:3})} {active.unit} since {active.points[0].date}. A change alone does not identify its cause.</p>}
        <TrendChart series={active} /><Link className="button secondary" to="/assistant">Discuss these changes with the assistant</Link>
      </section>}
    </div>
  </>
}

function EpisodeReview({episode,digest,onSaved}) {
  const {api}=useSession();const [title,setTitle]=useState(episode.title)
  const [ids,setIds]=useState(episode.records.map(r=>r.id));const [error,setError]=useState(null);const [busy,setBusy]=useState(false)
  async function save(e){e.preventDefault();setBusy(true);try{await api('/episodes',{method:'POST',body:{title,document_ids:ids,source_digest:digest}});onSaved()}catch(e){setError(e)}finally{setBusy(false)}}
  return <details className="panel section"><summary>AI-proposed group: {episode.title}</summary><p>Review the title and included reports. This association is a proposal, not a diagnosis.</p>
    <form onSubmit={save}><label>Group title<input value={title} maxLength={120} onChange={e=>setTitle(e.target.value)}/></label>
      {episode.records.map(r=><label key={r.id}><input type="checkbox" checked={ids.includes(r.id)} onChange={e=>setIds(e.target.checked?[...ids,r.id]:ids.filter(id=>id!==r.id))}/>{r.filename} ? {r.date}</label>)}
      <ErrorMessage error={error}/><button className="button secondary" disabled={busy||ids.length<2}>{busy?'Saving?':'Keep this reviewed group'}</button></form>
  </details>
}

export function Timeline() {
  const data=useResource('/health-history')
  const {api}=useSession();const [error,setError]=useState(null);const [busy,setBusy]=useState('')
  async function confirm(record,index) {
    setBusy(record.id+index);setError(null)
    try {await api('/followups',{method:'POST',body:{document_id:record.id,event_index:index}});data.reload()}
    catch(e){setError(e)}finally{setBusy('')}
  }
  return <><PageHeading title="Medical timeline">Your recorded history, in report-date order. Related records can be reviewed together.</PageHeading>
    {data.pending&&<Loading/>}<ErrorMessage error={data.error||error} retry={data.reload}/>
    {!data.pending&&!data.data?.records.length&&<section className="panel section"><p>Your timeline begins when you upload reports.</p><Link to="/records">Upload records</Link></section>}
    {data.data?.episodes?.map(group=><section className="panel section" key={group.id}><h2>{group.status==='stale'?'Group needs another review':group.payload.title}</h2>
      {group.payload.records?.map(r=><p key={r.id}><EvidenceLink source={r}/></p>)}
      <button className="button secondary" onClick={async()=>{try{await api('/episodes/'+group.id,{method:'PATCH'});data.reload()}catch(e){setError(e)}}}>Remove grouping</button></section>)}
    {data.data?.insight?.status==='ready' && data.data.insight.payload.episodes?.map((episode,i)=><EpisodeReview key={data.data.insight.id+':'+i} episode={episode} digest={data.data.digest} onSaved={data.reload}/>)}
    {data.data?.records.map(record=>{
      const events=data.data.events.filter(e=>e.document_id===record.id)
      return <article className="panel section timeline-entry" key={record.id}>
        <p className="eyebrow">{record.date||'Report date unavailable'} · {record.kind?.replaceAll('_',' ')||'Medical record'}</p>
        <h2><EvidenceLink source={record}/></h2><p>{record.summary||'Open the report to see its available extraction.'}</p>
        {!!events.length&&<ul className="recorded-events">{events.map((event,i)=><li key={i}>
          <strong>{event.category} · </strong>{event.label}: {event.value}{event.uncertain&&<small>Uncertain transcription</small>}
          {event.category==='followup'&&<button className="button secondary" disabled={!!busy} onClick={()=>confirm(record,i)}>Confirm recorded follow-up</button>}
        </li>)}</ul>}
      </article>
    })}
  </>
}

export function HealthInsights({ data }) {
  const payload=data.insight?.status==='ready'?data.insight.payload:null
  const conditions=[...new Map(data.events.filter(e=>e.category==='condition').map(e=>[(e.label + e.value).toLowerCase(),e])).values()]
  const {api}=useSession();const [error,setError]=useState(null)
  async function update(id,status){try{await api('/followups/'+id,{method:'PATCH',body:{status}});window.dispatchEvent(new Event('vitaai-health-refresh'))}catch(e){setError(e)}}
  return <div className="dashboard-grid">
    <section className="panel section"><p className="eyebrow">YOUR HEALTH CONTEXT</p><h2>Recorded history</h2>
      {conditions.length?<ul>{conditions.map((e,i)=><li key={i}>{e.label}: {e.value} <EvidenceLink source={e}/></li>)}</ul>:<p>No conditions have been explicitly recorded in the analyzed reports yet.</p>}
    </section>
    <section className="panel section"><p className="eyebrow">SOURCE-GROUNDED UPDATE</p><h2>What has changed?</h2>
      {payload?<><p>{payload.summary}</p><ul>{payload.changes?.map((text,i)=><li key={i}>{text}</li>)}</ul><details><summary>Supporting reports</summary>{payload.sources?.map(s=><p key={s.id}><EvidenceLink source={s}/></p>)}</details></>:
        <p>{data.insight?.status==='pending'||data.insight?.status==='processing'?'Preparing an update from your analyzed reports…':'An AI update will appear after new reports are analyzed. Your dated readings are available in Biomarkers.'}</p>}
    </section>
    <section className="panel section"><h2>Confirmed follow-ups</h2><ErrorMessage error={error}/>
      {data.followups?.filter(f=>f.status==='confirmed').map(f=><div key={f.id}><p>{f.payload.text}</p><button className="button secondary" onClick={()=>update(f.id,'completed')}>Mark completed</button></div>)}
      {!data.followups?.some(f=>f.status==='confirmed')&&<p>Review clinician instructions in your Timeline and confirm the follow-ups you want to track.</p>}
    </section>
  </div>
}

export function VisitPreparation(){
  const {api}=useSession();const data=useResource('/visit-briefs');const [questions,setQuestions]=useState('');const [busy,setBusy]=useState(false);const [error,setError]=useState(null)
  async function create(e){e.preventDefault();setBusy(true);setError(null);try{await api('/visit-briefs',{method:'POST',body:{questions}});data.reload()}catch(e){setError(e)}finally{setBusy(false)}}
  async function download(id){try{const blob=await api('/visit-briefs/'+id+'/pdf',{file:true});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='vitaai-visit-brief.pdf';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}catch(e){setError(e)}}
  return <><PageHeading title="Visit preparation">Bring your history, recent changes and questions together for your doctor.</PageHeading>
    <form className="panel section" onSubmit={create}><label>Questions you want to discuss<textarea maxLength={1500} value={questions} onChange={e=>setQuestions(e.target.value)} placeholder="What should I ask about my recent results?"/></label>
      <p>Review the AI-assisted summary before sharing it. It is prepared from your records and is not a clinician-authored report.</p><button className="button primary" disabled={busy}>{busy?'Preparing brief…':'Prepare a visit brief'}</button></form>
    <ErrorMessage error={error||data.error}/>{data.pending&&<Loading/>}
    {data.data?.map(item=><section className="panel section" key={item.id}><h2>AI-assisted patient summary</h2>
      {item.status==='stale'?<p>Records have changed. Prepare a new brief to include the latest information.</p>:<>
        <p>{item.payload.summary}</p><h3>Important changes</h3><ul>{item.payload.changes?.map((s,i)=><li key={i}>{s}</li>)}</ul>
        <h3>Questions for your doctor</h3><ul>{item.payload.questions?.map((s,i)=><li key={i}>{s}</li>)}</ul><p>{item.payload.patient_questions}</p>
        <details><summary>Supporting reports</summary>{item.payload.sources?.map(s=><p key={s.id}><EvidenceLink source={s}/></p>)}</details>
        <button className="button secondary" onClick={()=>download(item.id)}>Download reviewed brief as PDF</button>
      </>}
    </section>)}
  </>
}
