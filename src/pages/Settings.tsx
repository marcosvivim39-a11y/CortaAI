import { FormEvent, useEffect, useState } from 'react'
import { Monitor, Moon, Sun } from 'lucide-react'
import { useAuth } from '../contexts/AuthContext'
import { supabase } from '../lib/supabase'
import { applyTheme, getThemePreference, saveThemePreference, type ThemePreference } from '../services/theme'

export default function Settings() {
  const { profile, refreshProfile, creditsUnlimited } = useAuth()
  const [name, setName] = useState(profile?.full_name || '')
  const [message, setMessage] = useState('')
  const [theme, setTheme] = useState<ThemePreference>(() => getThemePreference())

  useEffect(() => {
    setName(profile?.full_name || '')
  }, [profile])

  useEffect(() => {
    applyTheme(theme)
    if (theme !== 'system') return

    const media = window.matchMedia('(prefers-color-scheme: dark)')
    const refresh = () => applyTheme('system')
    media.addEventListener?.('change', refresh)
    return () => media.removeEventListener?.('change', refresh)
  }, [theme])

  function chooseTheme(value: ThemePreference) {
    setTheme(value)
    saveThemePreference(value)
  }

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
    setMessage('Perfil salvo.')
  }

  return (
    <div className="page narrow">
      <span className="muted">Conta</span>
      <h1>Configurações</h1>

      <section className="panel appearance-panel">
        <div className="appearance-head">
          <div>
            <span className="muted">Aparência</span>
            <h2>Tema do CortaAI</h2>
          </div>
          <strong className="appearance-current">
            {theme === 'system' ? 'Sistema' : theme === 'dark' ? 'Escuro' : 'Claro'}
          </strong>
        </div>

        <div className="theme-choice-grid">
          <button
            type="button"
            className={`theme-choice ${theme === 'system' ? 'active' : ''}`}
            onClick={() => chooseTheme('system')}
          >
            <Monitor size={21}/>
            <strong>Sistema</strong>
            <span>Segue o tema do Windows.</span>
          </button>

          <button
            type="button"
            className={`theme-choice ${theme === 'light' ? 'active' : ''}`}
            onClick={() => chooseTheme('light')}
          >
            <Sun size={21}/>
            <strong>Claro</strong>
            <span>Interface clara do CortaAI.</span>
          </button>

          <button
            type="button"
            className={`theme-choice ${theme === 'dark' ? 'active' : ''}`}
            onClick={() => chooseTheme('dark')}
          >
            <Moon size={21}/>
            <strong>Escuro</strong>
            <span>Interface escura para editar à noite.</span>
          </button>
        </div>
        <p className="muted appearance-note">A troca é instantânea e fica salva neste navegador.</p>
      </section>

      <form className="panel" onSubmit={save}>
        <h2>Perfil</h2>
        <input value={name} onChange={e => setName(e.target.value)} placeholder="Nome" />

        <div className="settings-meta">
          <div><span>Função</span><strong>{profile?.role || 'user'}</strong></div>
          <div><span>Plano</span><strong>{profile?.plan || 'free'}</strong></div>
          <div><span>Créditos</span><strong>{creditsUnlimited ? '∞' : (profile?.credits_balance ?? 0)}</strong></div>
        </div>

        {message && <div className="form-success">{message}</div>}
        <button className="btn-dark">Salvar</button>
      </form>
    </div>
  )
}
