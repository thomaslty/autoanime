import { createContext, useContext } from "react"

const AuthContext = createContext({ signinEnabled: false, user: null })

/** Who is signed in, read once from GET /api/auth/me before the first screen. */
export function AuthProvider({ me, children }) {
  return <AuthContext.Provider value={me}>{children}</AuthContext.Provider>
}

/** `isAdmin` is true for an admin, and for everyone while sign-in is off (the app as it was). */
export function useAuth() {
  const me = useContext(AuthContext)
  return { ...me, isAdmin: !me.signinEnabled || me.user?.role === "admin" }
}
