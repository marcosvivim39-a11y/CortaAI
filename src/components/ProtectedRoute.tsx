import { Navigate, Outlet } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'

export default function ProtectedRoute() {
  const { user, loading } = useAuth()

  if (loading) {
    return <div className="auth-page"><div className="auth-card"><p>Carregando sessão...</p></div></div>
  }

  if (!user) {
    return <Navigate to="/login" replace />
  }

  return <Outlet />
}
