import { useState } from 'react'
import { ArrowRight, LockKeyhole, ShieldCheck } from 'lucide-react'
import { Link, Navigate, useLocation } from 'react-router-dom'
import { request } from './api'
import { useSession } from './session'
import { Brand, ErrorMessage, PageHeading } from './ui'

export function AccountAccess() {
  const { account, notice, signIn } = useSession()
  const { state } = useLocation()
  const [mode, setMode] = useState('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [noticeText, setNoticeText] = useState(notice)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  if (account) return <Navigate to={state?.from || '/'} replace />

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
      <small>Educational demo · Use synthetic documents only</small>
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
  const { account, signOut } = useSession()
  const [error, setError] = useState(null)
  return <>
    <PageHeading title="Settings">Manage your session and find your privacy controls.</PageHeading>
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
