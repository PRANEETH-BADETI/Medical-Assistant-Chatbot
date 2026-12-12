import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { request } from './api'

const Session = createContext(null)

export function SessionProvider({ children }) {
  const [session, setSession] = useState(null)
  const [profiles, setProfiles] = useState([])
  const [profileId, setProfileId] = useState('')
  const [notice, setNotice] = useState('')
  const [restoring, setRestoring] = useState(true)

  const signOut = useCallback(async (message = '') => {
    await request('/auth/logout', { method: 'POST' })
    setSession(null)
    setNotice(message)
  }, [])

  useEffect(() => {
    let active = true
    request('/auth/me').then(account => { if (active) setSession({ account }) })
      .catch(() => {}).finally(() => { if (active) setRestoring(false) })
    return () => { active = false }
  }, [])

  async function signIn(email, password) {
    await request('/auth/browser-session', {
      method: 'POST', body: new URLSearchParams({ username: email, password }),
    })
    const account = await request('/auth/me')
    setNotice('')
    setSession({ account })
  }

  async function tryDemo() {
    await request('/auth/demo-session', { method: 'POST' })
    const account = await request('/auth/me')
    setNotice('')
    setSession({ account })
  }

  useEffect(() => {
    if (!session?.account) { setProfiles([]); setProfileId(''); return }
    let active = true
    request('/profiles').then(items => { if (active) { setProfiles(items); setProfileId(items.find(p => p.id === sessionStorage.getItem('vitaai-profile-' + session.account.id))?.id || items[0]?.id || '') } }).catch(error => setNotice(error.message))
    return () => { active = false }
  }, [session])

  useEffect(() => { if (profileId && session?.account) sessionStorage.setItem('vitaai-profile-' + session.account.id, profileId) }, [profileId, session])

  const api = useCallback(async (path, options) => {
    try {
      return await request(path, { ...options, profileId })
    } catch (error) {
      if (error.status === 401) {
        setSession(null)
        setNotice('Please sign in to continue.')
      }
      throw error
    }
  }, [profileId])

  async function refreshProfiles() {
    const items = await request('/profiles')
    setProfiles(items)
    setProfileId(current => items.some(p => p.id === current) ? current : items[0]?.id || '')
    return items
  }

  if (restoring) return <main><p role="status">Restoring your session…</p></main>
  return <Session.Provider value={{ account: session?.account, notice, signIn, tryDemo, signOut, api, profiles, profileId, setProfileId, refreshProfiles }}>
    {children}
  </Session.Provider>
}

export function useSession() {
  return useContext(Session)
}
