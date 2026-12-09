import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { request } from './api'

const Session = createContext(null)

export function SessionProvider({ children }) {
  const [session, setSession] = useState(null)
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

  const api = useCallback(async (path, options) => {
    try {
      return await request(path, options)
    } catch (error) {
      if (error.status === 401) {
        setSession(null)
        setNotice('Please sign in to continue.')
      }
      throw error
    }
  }, [])

  if (restoring) return <main><p role="status">Restoring your session…</p></main>
  return <Session.Provider value={{ account: session?.account, notice, signIn, signOut, api }}>
    {children}
  </Session.Provider>
}

export function useSession() {
  return useContext(Session)
}
