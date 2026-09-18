import { FormEvent, useEffect, useState } from 'react'
import { Sparkles } from 'lucide-react'
import { useAuth } from '../contexts/AuthContext'
import { supabase } from '../lib/supabase'

export default function Settings() {
  const { profile, refreshProfile, creditsUnlimited } = useAuth()
  const [name, setName] = useState(profile?.full_name || '')
  const [message, setMessage] = useState('')

  useEffect(() => {
    setName(profile?.full_name || '')
  }, [profile])

  async function save(e: FormEvent) {
    e.preventDefault()
    setMessage('')

    if (!profile) return

    const { error } = await supabase
      .from('profiles')
      .update({ full_name: name })
      .eq('id', profile.id)

    if (error) {
      setMessage(error.message)
      return
    }

    await refreshProfile()
    setMessage('Perfil salvo com sucesso.')
  }

  return (
    <div className="page narrow">
      <span className="muted">Conta</span>
      <h1>Configurações</h1>

      <section className="panel appearance-panel">
        <div className="appearance-head">
          <div>
            <span className="muted">Aparência</span>
            <h2>Identidade visual do CortaAI</h2>
          </div>
          <strong className="appearance-current">Neural Kinetic</strong>
        </div>

        <div className="smart-analysis-note">
          <Sparkles size={18}/>
          <span>O tema escuro com detalhes teal é o padrão visual do produto em todas as telas.</span>
        </div>
      </section>

      <form className="panel" onSubmit={save}>
        <h2>Perfil</h2>
        <input value={name} onChange={e => setName(e.target.value)} placeholder="Seu nome" />

        <div className="settings-meta">
          <div><span>Função</span><strong>{profile?.role === 'owner' ? 'Owner' : 'Usuário'}</strong></div>
          <div><span>Plano</span><strong>{profile?.plan || 'Free'}</strong></div>
          <div><span>Créditos</span><strong>{creditsUnlimited ? '∞' : (profile?.credits_balance ?? 0)}</strong></div>
        </div>

        {message && <div className="form-success">{message}</div>}
        <button className="btn-primary">Salvar alterações</button>
      </form>
    </div>
  )
}
