import { FormEvent, useState } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import { supabase } from '../lib/supabase'
import { useAuth } from '../contexts/AuthContext'

export default function Signup() {
  const nav = useNavigate()
  const { user, loading } = useAuth()
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')

  if (!loading && user) return <Navigate to="/dashboard" replace />

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    setMessage('')

    const { data, error } = await supabase.auth.signUp({
      email,
      password,
      options: {
        data: {
          full_name: name,
        },
      },
    })

    setBusy(false)

    if (error) {
      setError('Não foi possível criar sua conta. Confira os dados e tente novamente.')
      return
    }

    if (data.session) {
      nav('/dashboard')
      return
    }

    setMessage('Conta criada. Confira seu e-mail para confirmar o cadastro.')
  }

  return (
    <div className="auth-page">
      <form className="auth-card" onSubmit={submit}>
        <div className="brand center"><div className="brand-dot">C</div><span>CortaAI</span></div>
        <h1>Crie sua conta</h1>
        <p>Comece seu primeiro projeto no CortaAI.</p>

        <input
          placeholder="Seu nome"
          value={name}
          onChange={e => setName(e.target.value)}
          required
        />

        <input
          type="email"
          placeholder="Seu e-mail"
          value={email}
          onChange={e => setEmail(e.target.value)}
          required
        />

        <input
          type="password"
          placeholder="Crie uma senha"
          minLength={6}
          value={password}
          onChange={e => setPassword(e.target.value)}
          required
        />

        {error && <div className="form-error">{error}</div>}
        {message && <div className="form-success">{message}</div>}

        <button className="btn-primary wide" disabled={busy}>
          {busy ? 'Criando conta...' : 'Criar conta'}
        </button>

        <div className="auth-link">Já tem uma conta? <Link to="/login">Entrar</Link></div>
      </form>
    </div>
  )
}
