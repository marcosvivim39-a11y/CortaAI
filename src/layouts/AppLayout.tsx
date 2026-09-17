import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import {
  CalendarClock,
  Flame,
  FolderClock,
  LogOut,
  Plus,
  Settings,
  Sparkles,
  Wrench,
} from 'lucide-react'
import { useAuth } from '../contexts/AuthContext'

export default function AppLayout() {
  const { profile, user, signOut, creditsUnlimited, isAdmin } = useAuth()
  const nav = useNavigate()

  async function logout() {
    await signOut()
    nav('/')
  }

  const accountLabel = profile?.role === 'owner'
    ? 'Administrador'
    : profile?.role === 'admin'
      ? 'Administrador'
      : (profile?.plan === 'free' || !profile?.plan ? 'Grátis' : profile.plan)

  return (
    <div className="app-shell premium-shell">
      <header className="premium-topbar">
        <div className="premium-topbar-inner">
          <button className="premium-brand" type="button" onClick={() => nav('/dashboard')} aria-label="CortaAI - início">
            <span className="premium-brand-mark">C</span>
            <span className="premium-brand-name">Corta<span>AI</span></span>
          </button>

          <nav className="premium-nav" aria-label="Navegação principal">
            <NavLink to="/dashboard"><FolderClock size={17}/> Projetos</NavLink>
            <NavLink to="/radar"><Flame size={17}/> Em Alta</NavLink>
            <NavLink to="/projects/new" className="premium-nav-create"><Plus size={17}/> Novo projeto</NavLink>
            <NavLink to="/schedule"><CalendarClock size={17}/> Agendamentos</NavLink>
            {isAdmin && <NavLink to="/maintenance"><Wrench size={17}/> Manutenção</NavLink>}
            <NavLink to="/settings"><Settings size={17}/> Configurações</NavLink>
          </nav>

          <div className="premium-account">
            <div className="premium-engine-live" title="CortaAI conectado">
              <span /> Online
            </div>
            <div className="premium-account-copy">
              <Sparkles size={15}/>
              <div>
                <strong>{accountLabel}</strong>
                <span>{creditsUnlimited ? 'Créditos ilimitados' : `${profile?.credits_balance ?? 0} créditos`}</span>
              </div>
            </div>
            <button className="premium-logout" type="button" onClick={logout} title={user?.email || 'Sair'}>
              <LogOut size={17}/>
            </button>
          </div>
        </div>
      </header>

      <main className="app-main premium-main"><Outlet/></main>
    </div>
  )
}
