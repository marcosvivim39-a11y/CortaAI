import { FormEvent, useState } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import { supabase } from '../lib/supabase'
import { useAuth } from '../contexts/AuthContext'

export default function Login() {
  const nav = useNavigate()
  const { user, loading } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  if (!loading && user) return <Navigate to="/dashboard" replace />

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')

    const { error } = await supabase.auth.signInWithPassword({ email, password })

    setBusy(false)

    if (error) {
      setError(error.message)
      return
    }

    nav('/dashboard')
  }

  return (
    <div className="auth-page">
      <form className="auth-card" onSubmit={submit}>
        <div className="brand center auth-brand">
          <div className="brand-dot">C</div>
          <span>Corta<strong>AI</strong></span>
        </div>
        <h1>Bem-vindo de volta</h1>
        <p>Entre para continuar seus projetos e acessar seus cortes.</p>

        <input
          type="email"
          placeholder="Seu e-mail"
          value={email}
          onChange={e => setEmail(e.target.value)}
          required
        />

        <input
          type="password"
          placeholder="Sua senha"
          value={password}
          onChange={e => setPassword(e.target.value)}
          required
        />

        {error && <div className="form-error">{error}</div>}

        <button className="btn-primary wide" disabled={busy}>
          {busy ? 'Entrando...' : 'Entrar'}
        </button>

        <div className="auth-link">Ainda não tem conta? <Link to="/signup">Criar conta</Link></div>
      </form>
    </div>
  )
}
