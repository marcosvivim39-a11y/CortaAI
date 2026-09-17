import { Outlet, NavLink, useNavigate } from 'react-router-dom'
import { CalendarClock, Flame, Home, Plus, Settings, Sparkles, LogOut, Wrench } from 'lucide-react'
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
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-dot">C</div><span>CortaAI</span></div>

        <NavLink to="/dashboard"><Home size={18}/>Projetos</NavLink>
        <NavLink to="/radar"><Flame size={18}/>Em Alta</NavLink>
        <NavLink to="/projects/new"><Plus size={18}/>Novo projeto</NavLink>
        <NavLink to="/schedule"><CalendarClock size={18}/>Agendamentos</NavLink>
        {isAdmin && (
          <NavLink to="/maintenance">
            <Wrench size={18}/>Manutenção
          </NavLink>
        )}
        <NavLink to="/settings"><Settings size={18}/>Configurações</NavLink>

        <div className="sidebar-spacer" />

        <div className="engine-card account-card">
          <Sparkles size={18}/>
          <div>
            <strong>{accountLabel}</strong>
            <small>
              {creditsUnlimited
                ? 'Créditos ilimitados'
                : `${profile?.credits_balance ?? 0} créditos`}
            </small>
            <small className="account-email">{user?.email}</small>
          </div>
        </div>

        <button className="sidebar-logout" onClick={logout}>
          <LogOut size={17}/> Sair
        </button>
      </aside>

      <main className="app-main"><Outlet/></main>
    </div>
  )
}
