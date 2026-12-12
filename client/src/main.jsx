import { useEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { Activity, ArrowRight, FileText, House, MessageCircle, Settings as SettingsIcon, ShieldCheck, Upload, ChartNoAxesCombined, History, NotebookPen } from 'lucide-react'
import { BrowserRouter, Link, Navigate, NavLink, Outlet, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { AccountAccess, Settings } from './Account'
import { Assistant } from './Assistant'
import { Records, ReportRoute } from './Records'
import { SessionProvider, useSession } from './session'
import { Brand, DocumentList, Empty, ErrorMessage, Loading, PageHeading, formatDate, useResource } from './ui'
import './styles.css'
import { HealthOverview, HealthMetrics } from './HealthOverview'
import { Biomarkers, Timeline, VisitPreparation, HealthInsights, FeaturedMeasurements } from './HealthPages'

const navigation = [
  ['/', 'Overview', House], ['/records', 'My records', FileText],
  ['/biomarkers', 'Biomarkers', ChartNoAxesCombined], ['/timeline', 'Timeline', History],
  ['/assistant', 'AI Assistant', MessageCircle], ['/visit', 'Visit Preparation', NotebookPen],
]

function Shell() {
  const { account, profiles, profileId, setProfileId } = useSession()
  const location = useLocation()
  const navigate = useNavigate()
  const runtime = useResource(account ? '/runtime' : null)
  const section = navigation.find(([path]) => path === '/' ? location.pathname === '/' : location.pathname.startsWith(path))?.[1] || 'Account'
  if (!account) return <Navigate to="/signin" state={{ from: location.pathname + location.search }} replace />
  return <div className="shell">
    <a className="skip-link" href="#main">Skip to content</a>
    <aside className="sidebar">
      <Link to="/" aria-label="VitaAI overview"><Brand /></Link>
      <p className="nav-caption">PERSONAL WORKSPACE</p><nav aria-label="Main navigation">{navigation.map(([path, label, Icon]) =>
        <NavLink end={path === '/'} key={path} to={path}><Icon size={19} aria-hidden="true" />{label}</NavLink>)}</nav>
      <Link className="account-link" to="/settings"><SettingsIcon size={17}/> Account & privacy</Link>
      <span className="demo-label"><ShieldCheck size={17} /> Educational demo</span>
    </aside>
    <div className="workspace"><header className="workspace-bar"><span>My health <span aria-hidden="true">/</span> <strong>{section}</strong></span><div className="workspace-tools"><label className="profile-switch">Profile<select aria-label="Active patient profile" value={profileId} onChange={e => { setProfileId(e.target.value); navigate('/') }}>{profiles.map(p => <option key={p.id} value={p.id}>{p.display_name}</option>)}</select></label>{runtime.data?.provider && <span className="runtime-label"><i/>{runtime.data.provider==='ollama'?'Local AI':['gemini','groq'].includes(runtime.data.provider)?'Cloud AI':'AI disabled'}</span>}<Link to="/settings" className="profile-link" aria-label="Account and privacy">{(account.email||'V').slice(0,1).toUpperCase()}</Link></div></header><main id="main" tabIndex={-1} className="content">{profileId ? <Outlet key={profileId} /> : <Loading>Loading profile…</Loading>}</main></div>
  </div>
}

function Dashboard() {
  const { account, profiles, profileId } = useSession()
  const activeProfile = profiles.find(profile => profile.id === profileId)
  const overview = useResource('/overview')
  const health = useResource('/health-history')
  useEffect(() => { const refresh=()=>health.reload(); const timer=setInterval(refresh,15000); window.addEventListener('vitaai-health-refresh',refresh); return()=>{clearInterval(timer);window.removeEventListener('vitaai-health-refresh',refresh)} }, [])
  const reports = useResource('/documents?limit=4')
  const conversations = useResource('/conversations?limit=3')
  return <>
    <p className="eyebrow page-kicker">THE BIGGER PICTURE</p>
    <PageHeading title="Your health, over time." action={<Link className="button primary" to={account.demo ? "/records" : "/records#upload"}><Upload size={16}/> {account.demo ? "Explore reports" : "Upload reports"}</Link>}>A clearer view of your reports, changes, and what to discuss next.</PageHeading>
    {activeProfile?.data_source === 'mimic-iv-demo/2.2' && <p className="dataset-note">Sample data: <a href="https://physionet.org/content/mimic-iv-demo/2.2/" target="_blank" rel="noreferrer">MIMIC-IV Demo v2.2 · PhysioNet</a>. Deidentified records from one patient; dates are shifted and reports are reformatted extracts. Educational use.</p>}
    {overview.data && <HealthMetrics data={overview.data}/>}
    {overview.pending && <Loading>Loading activity…</Loading>}
    <ErrorMessage error={overview.error} retry={overview.reload} />
    <ErrorMessage error={health.error} retry={health.reload} />
    {health.data && <HealthInsights data={health.data}/>}
    {health.data && <FeaturedMeasurements series={health.data.trends.series}/> }
    <div className="dashboard-grid recent-grid">
      <section className="panel section">
        <div className="section-head"><h2>Recent reports</h2><Link to="/records">View records <ArrowRight size={15} /></Link></div>
        <ErrorMessage error={reports.error} retry={reports.reload} />
        {reports.pending && <Loading />}
        {reports.data && (reports.data.length ? <DocumentList documents={reports.data} /> : <Empty title="No reports yet" />)}
      </section>
      <section className="panel section">
        <div className="section-head"><h2>Recent conversations</h2><Link to="/assistant">Open assistant <ArrowRight size={15} /></Link></div>
        <ErrorMessage error={conversations.error} retry={conversations.reload} />
        {conversations.pending && <Loading />}
        {conversations.data && (conversations.data.length ? <ul className="row-list">
          {conversations.data.map(item => <li key={item.id}>
            <Link to={'/assistant/' + item.id} className="list-row"><span className="tile"><MessageCircle size={18} /></span>
              <strong className="row-name">{item.title || formatDate(item.created_at)}</strong><ArrowRight size={16} className="row-arrow" /></Link>
          </li>)}
        </ul> : <Empty icon={MessageCircle} title="No conversations yet" />)}
      </section>
    </div>
    {overview.data && <HealthOverview data={overview.data} />}
  </>
}

createRoot(document.getElementById('root')).render(
  <BrowserRouter><SessionProvider><Routes>
    <Route path="/signin" element={<AccountAccess />} />
    <Route element={<Shell />}>
      <Route index element={<Dashboard />} />
      <Route path="/records" element={<Records />} />
      <Route path="/records/:id" element={<ReportRoute />} />
      <Route path="/biomarkers" element={<Biomarkers />} />
      <Route path="/timeline" element={<Timeline />} />
      <Route path="/visit" element={<VisitPreparation />} />
      <Route path="/assistant/:id?" element={<Assistant />} />
      <Route path="/settings" element={<Settings />} />
      <Route path="*" element={<><PageHeading title="Page unavailable" /><Link to="/">Back to overview</Link></>} />
    </Route>
  </Routes></SessionProvider></BrowserRouter>,
)
