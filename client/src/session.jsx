import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { request } from './api'

const Session = createContext(null)

export function SessionProvider({ children }) {
  const [session, setSession] = useState(null)
  const [notice, setNotice] = useState('')

  const signOut = useCallback((message = '') => {
    setSession(null)
    setNotice(message)
  }, [])

  useEffect(() => {
    if (!session) return
    const expiry = setTimeout(() => signOut('Your session expired. Sign in again.'), 30 * 60 * 1000)
    return () => clearTimeout(expiry)
  }, [session, signOut])

  async function signIn(email, password) {
    const { access_token: token } = await request('/auth/login', {
      method: 'POST', body: new URLSearchParams({ username: email, password }),
    })
    const account = await request('/auth/me', { token })
    setNotice('')
    setSession({ account, token })
  }

  const token = session?.token
  const api = useCallback(async (path, options) => {
    try {
      return await request(path, { ...options, token })
    } catch (error) {
      if (token && error.status === 401) {
        setSession(current => current?.token === token ? null : current)
        setNotice('Your session expired. Sign in again.')
      }
      throw error
    }
  }, [token])

  return <Session.Provider value={{ account: session?.account, notice, signIn, signOut, api }}>
    {children}
  </Session.Provider>
}

export function useSession() {
  return useContext(Session)
}
