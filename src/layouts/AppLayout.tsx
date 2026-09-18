import { Outlet, NavLink, useNavigate } from 'react-router-dom'
import { CalendarClock, Flame, FolderOpen, LogOut, Plus, Settings, Wrench } from 'lucide-react'
import { useAuth } from '../contexts/AuthContext'

export default function AppLayout() {
  const { signOut, isAdmin } = useAuth()
  const nav = useNavigate()

  async function logout() {
    await signOut()
    nav('/')
  }

  return (
    <div className="app-shell neural-shell">
      <header className="neural-topbar">
        <div className="neural-topbar-inner">
          <NavLink className="neural-brand" to="/dashboard" aria-label="CortaAI">
            <span className="neural-brand-orb">C</span>
            <strong>Corta<span>AI</span></strong>
          </NavLink>

          <nav className="neural-nav" aria-label="Navegação principal">
            <NavLink to="/dashboard"><FolderOpen size={16}/> Projetos</NavLink>
            <NavLink to="/radar"><Flame size={16}/> Em Alta</NavLink>
            <NavLink className="neural-new-project" to="/projects/new"><Plus size={17}/> Novo projeto</NavLink>
            <NavLink to="/schedule"><CalendarClock size={16}/> Agendamentos</NavLink>
            <NavLink to="/settings"><Settings size={16}/> Configurações</NavLink>
            {isAdmin && <NavLink to="/maintenance"><Wrench size={16}/> Manutenção</NavLink>}
            <span className="neural-online"><i/> ONLINE</span>
            <button className="neural-logout" onClick={logout} title="Sair"><LogOut size={16}/></button>
          </nav>
        </div>
      </header>

      <main className="app-main neural-main"><Outlet/></main>
    </div>
  )
}
