import { useEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { Activity, ArrowRight, FileText, House, MessageCircle, Settings as SettingsIcon, ShieldCheck, Upload } from 'lucide-react'
import { BrowserRouter, Link, Navigate, NavLink, Outlet, Route, Routes, useLocation } from 'react-router-dom'
import { AccountAccess, Settings } from './Account'
import { Assistant } from './Assistant'
import { Records, ReportRoute } from './Records'
import { SessionProvider, useSession } from './session'
import { Brand, DocumentList, Empty, ErrorMessage, Loading, PageHeading, formatDate, useResource } from './ui'
import './styles.css'
import { HealthOverview } from './HealthOverview'
import { Biomarkers, Timeline, VisitPreparation, HealthInsights } from './HealthPages'

const navigation = [
  ['/', 'Overview', House], ['/records', 'My records', FileText],
  ['/biomarkers', 'Biomarkers', Activity], ['/timeline', 'Timeline', FileText],
  ['/assistant', 'AI Assistant', MessageCircle], ['/visit', 'Visit Preparation', FileText],
]

function Shell() {
  const { account } = useSession()
  const location = useLocation()
  if (!account) return <Navigate to="/signin" state={{ from: location.pathname + location.search }} replace />
  return <div className="shell">
    <a className="skip-link" href="#main">Skip to content</a>
    <aside className="sidebar">
      <Link to="/" aria-label="VitaAI overview"><Brand /></Link>
      <nav aria-label="Main navigation">{navigation.map(([path, label, Icon]) =>
        <NavLink end={path === '/'} key={path} to={path}><Icon size={19} aria-hidden="true" />{label}</NavLink>)}</nav>
      <Link className="account-link" to="/settings"><SettingsIcon size={17}/> Account & privacy</Link>
      <span className="demo-label"><ShieldCheck size={17} /> Synthetic data only</span>
    </aside>
    <main id="main" tabIndex={-1} className="content"><Outlet /></main>
  </div>
}

function Dashboard() {
  const overview = useResource('/overview')
  const health = useResource('/health-history')
  useEffect(() => { const refresh=()=>health.reload(); const timer=setInterval(refresh,15000); window.addEventListener('vitaai-health-refresh',refresh); return()=>{clearInterval(timer);window.removeEventListener('vitaai-health-refresh',refresh)} }, [])
  const reports = useResource('/documents?limit=4')
  const conversations = useResource('/conversations?limit=3')
  return <>
    <PageHeading title="Overview">Review your reports and pick up recent conversations.</PageHeading>
    <section className="hero">
      <div><h2>Bring your reports together</h2><p>Upload a synthetic PDF or image to review the original and its extracted results.</p>
        <Link className="button primary" to="/records#upload"><Upload size={17} /> Upload a report</Link>
      </div>
      <div className="hero-art" aria-hidden="true"><Activity size={110} strokeWidth={1.1} /></div>
    </section>
    {overview.pending && <Loading>Loading activity…</Loading>}
    <ErrorMessage error={overview.error} retry={overview.reload} />
    {health.data && <HealthInsights data={health.data}/>}
    {overview.data && <HealthOverview data={overview.data} />}
    <div className="dashboard-grid">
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
