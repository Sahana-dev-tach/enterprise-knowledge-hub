import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { api, onUnauthorized } from '../api/client'

// Holds the logged-in user. Permissions come from the server (/auth/me);
// the frontend only uses them to show or hide buttons - the backend
// enforces every permission itself.

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    onUnauthorized(() => setUser(null))

    api.get('/auth/me')
      .then(setUser)
      .catch(() => setUser(null))
      .finally(() => setLoading(false))
  }, [])

  const login = useCallback(async (email, password) => {
    const data = await api.post('/auth/login', { email, password })
    setUser(data.user)
    return data.user
  }, [])

  const logout = useCallback(async () => {
    try {
      await api.post('/auth/logout')
    } finally {
      setUser(null)
    }
  }, [])

  const can = useCallback(
    (permission) => Boolean(user?.permissions?.includes(permission)),
    [user]
  )

  const value = useMemo(
    () => ({ user, loading, login, logout, can }),
    [user, loading, login, logout, can]
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  return useContext(AuthContext)
}

export const PERMISSIONS = {
  ASK: 'ask_questions',
  VIEW_DOCUMENTS: 'view_documents',
  UPLOAD: 'upload_documents',
  MANAGE_USERS: 'manage_users'
}
