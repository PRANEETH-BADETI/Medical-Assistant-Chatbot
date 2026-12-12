import { useState } from 'react'
import { ArrowRight, LockKeyhole, ShieldCheck } from 'lucide-react'
import { Link, Navigate, useLocation } from 'react-router-dom'
import { request } from './api'
import { useSession } from './session'
import { Brand, ErrorMessage, PageHeading } from './ui'

export function AccountAccess() {
  const { account, notice, signIn, tryDemo } = useSession()
  const { state } = useLocation()
  const [mode, setMode] = useState('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [noticeText, setNoticeText] = useState(notice)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  if (account) return <Navigate to={account.demo ? '/' : state?.from || '/'} replace />

  const title = { login: 'Sign in', register: 'Create your account', verify: 'Verify your email' }[mode]

  function changeMode(next, message = '') {
    setMode(next)
    setError(null)
    setPassword('')
    setNoticeText(message)
  }

  async function submit(event) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    setBusy(true)
    setError(null)
    setNoticeText('')
    try {
      if (mode === 'login') {
        await signIn(email.trim(), password)
      } else if (mode === 'register') {
        if (password !== fields.get('confirmPassword')) throw new Error('Passwords do not match.')
        await request('/auth/register', { method: 'POST', body: { email: email.trim(), password } })
        changeMode('verify')
      } else {
        await request('/auth/verify', { method: 'POST', body: { email: email.trim(), otp: fields.get('otp') } })
        changeMode('login', 'Email verified. Sign in to continue.')
      }
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }

  return <main className="auth-layout">
    <div className="auth-intro">
      <Brand />
      <div><span className="auth-symbol"><ShieldCheck size={40} strokeWidth={1.5} /></span>
        <p className="auth-statement">Your health records, in one place.</p>
        <p>Understand the story behind your numbers.</p><ol className="auth-steps"><li><span>01</span> Bring your reports together</li><li><span>02</span> Follow changes over time</li><li><span>03</span> Ask, with the source in view</li></ol>
      </div>
      <small>Educational demo · Use synthetic or approved demo documents</small>
    </div>
    <section className="auth-content">
      <div><h1>{title}</h1>
        {mode === 'verify' && <p>Enter the six-digit code sent to your email.</p>}
        {noticeText && <p className="notice" role="status">{noticeText}</p>}
        <ErrorMessage error={error} />
        <form className="stack" onSubmit={submit} key={mode}>
          <label>Email<input type="email" name="email" autoComplete="username" maxLength={254}
            value={email} onChange={event => setEmail(event.target.value)} required /></label>
          {mode === 'verify'
            ? <label>Verification code<input name="otp" autoComplete="one-time-code" inputMode="numeric"
              pattern="[0-9]{6}" maxLength={6} required /></label>
            : <label>Password<input type="password" name="password" maxLength={256} minLength={mode === 'register' ? 12 : undefined}
              autoComplete={mode === 'register' ? 'new-password' : 'current-password'}
              value={password} onChange={event => setPassword(event.target.value)} required />
              {mode === 'register' && <small>Use at least 12 characters.</small>}</label>}
          {mode === 'register' && <label>Confirm password<input type="password" name="confirmPassword"
            autoComplete="new-password" maxLength={256} minLength={12} required /></label>}
          <button className="button primary" disabled={busy}>{busy ? 'Please wait…' : title} <ArrowRight size={17} /></button>
        </form>
        {mode === 'login' && <div className="demo-entry">
          <button type="button" className="button secondary" disabled={busy} onClick={async () => {
            setBusy(true); setError(null)
            try { await tryDemo() } catch (failure) { setError(failure) } finally { setBusy(false) }
          }}>Try demo <ArrowRight size={17} /></button>
          <small>Explore sample reports, health trends and AI chat. No sign-up needed.</small>
        </div>}
        <div className="auth-options">
          {mode === 'login' ? <>
            <button className="text-button" disabled={busy} onClick={() => changeMode('register')}>Create an account</button>
            <button className="text-button" disabled={busy} onClick={() => changeMode('verify')}>Enter verification code</button>
          </> : <button className="text-button" disabled={busy} onClick={() => changeMode('login')}>Back to sign in</button>}
        </div>
      </div>
    </section>
  </main>
}

export function Settings() {
  const { account, signOut, api, profiles, profileId, setProfileId, refreshProfiles } = useSession()
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  async function manage(event, path, method) {
    event.preventDefault(); setBusy(true); setError(null)
    try {
      const body = method === 'DELETE' ? undefined : { display_name: new FormData(event.currentTarget).get('display_name') }
      const result = await api(path, {method, body})
      await refreshProfiles()
      if (method === 'POST') setProfileId(result.id)
    } catch (failure) { setError(failure) } finally { setBusy(false) }
  }
  if (account.demo) return <>
    <PageHeading title="Demo account">Explore the sample history and ask questions about its reports.</PageHeading>
    <section className="panel section"><h2>Your demo session</h2>
      <p>Sample reports are read-only. Your conversations are separate from other visitors and are removed when you exit or after 24 hours.</p>
      <ErrorMessage error={error}/><button className="button secondary" onClick={() => signOut().catch(setError)}>Exit demo</button>
    </section>
  </>
  return <>
    <PageHeading title="Settings">Manage your session and find your privacy controls.</PageHeading>
    <section className="panel section"><h2>Patient profiles</h2>
      <p>Each profile has separate reports, trends, conversations and summaries. Choose the right profile before uploading.</p>
      <ErrorMessage error={error}/>
      {profiles.map(profile => <form className="actions profile-editor" key={profile.id} onSubmit={event => manage(event, '/profiles/' + profile.id, 'PATCH')}>
        <label>Profile name<input name="display_name" defaultValue={profile.display_name} maxLength={80} required /></label>
        <button className="button secondary" disabled={busy}>Save name</button>
        <button type="button" className="button secondary" disabled={busy || profileId === profile.id} onClick={() => setProfileId(profile.id)}>{profileId === profile.id ? 'Current profile' : 'Use profile'}</button>
        <button type="button" className="button danger" disabled={busy || profiles.length <= 1} onClick={async () => {
          if (!window.confirm('Delete ' + profile.display_name + ' and its reports, chats and summaries? This cannot be undone.')) return
          setBusy(true); setError(null)
          try { await api('/profiles/' + profile.id, {method:'DELETE'}); await refreshProfiles() } catch (failure) { setError(failure) } finally { setBusy(false) }
        }}>Delete profile</button>
      </form>)}
      <form className="actions profile-editor" onSubmit={event => manage(event, '/profiles', 'POST')}>
        <label>New profile<input name="display_name" placeholder="e.g. Dad" maxLength={80} required /></label>
        <button className="button primary" disabled={busy || profiles.length >= 10}>Add profile</button>
      </form>
    </section>
    <section className="panel section"><h2><LockKeyhole size={19} /> Account</h2>
      <p>Signed in as <strong className="break-all">{account.email}</strong></p>
      <ErrorMessage error={error} />
      <button className="button secondary" onClick={() => signOut().catch(setError)}>Sign out</button>
    </section>
    <section className="panel section"><h2><ShieldCheck size={19} /> Your data</h2>
      <p>Delete an original and its extracted values from Records. Citations to a deleted report are removed from chat history. Delete a conversation to remove your questions from it.</p>
      <div className="actions"><Link className="button secondary" to="/records">Manage records</Link>
        <Link className="button secondary" to="/assistant">Manage conversations</Link></div>
    </section>
  </>
}
