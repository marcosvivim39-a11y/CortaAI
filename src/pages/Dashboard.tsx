import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  CheckCircle2,
  Clock3,
  Infinity as InfinityIcon,
  LoaderCircle,
  Plus,
  Scissors,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import { useAuth } from '../contexts/AuthContext'
import { getProjects } from '../services/projects'
import { deleteProjectCompletely } from '../services/localApi'
import type { ProjectRow } from '../types/project'

function statusLabel(status: string) {
  const labels: Record<string, string> = {
    uploading: 'Enviando',
    queued: 'Na fila',
    preparing: 'Preparando',
    transcribing: 'Transcrevendo',
    analyzing: 'Analisando',
    rendering: 'Gerando cortes',
    processing: 'Processando',
    completed: 'Pronto',
    failed: 'Falhou',
  }
  return labels[status] || 'Em andamento'
}

function projectBusy(status: string) {
  return ['uploading', 'queued', 'preparing', 'transcribing', 'analyzing', 'rendering', 'processing'].includes(status)
}

function projectResult(status: string) {
  if (status === 'completed') return 'Cortes disponíveis'
  if (status === 'failed') return 'Revisar erro'
  return 'Processando'
}

export default function Dashboard() {
  const { profile, user, creditsUnlimited } = useAuth()
  const [projects, setProjects] = useState<ProjectRow[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [deleteTarget, setDeleteTarget] = useState<ProjectRow | null>(null)
  const [deletingId, setDeletingId] = useState<string | null>(null)
  const firstName = profile?.full_name?.split(' ')[0] || user?.email?.split('@')[0] || 'Criador'
  const planLabel = profile?.role === 'owner' || profile?.role === 'admin'
    ? 'Administrador'
    : (profile?.plan === 'free' || !profile?.plan ? 'Grátis' : profile.plan)

  useEffect(() => {
    let stopped = false
    getProjects()
      .then(rows => { if (!stopped) setProjects(rows) })
      .catch(() => { if (!stopped) setError('Não foi possível carregar seus projetos. Tente novamente.') })
      .finally(() => { if (!stopped) setLoading(false) })
    return () => { stopped = true }
  }, [])

  async function confirmDelete() {
    if (!deleteTarget || deletingId) return
    setDeletingId(deleteTarget.id)
    setError('')
    setSuccess('')

    try {
      const result = await deleteProjectCompletely(deleteTarget.id)
      setProjects(current => current.filter(project => project.id !== deleteTarget.id))
      setSuccess(
        result.storage_warnings?.length
          ? 'Projeto excluído. Alguns arquivos remotos não foram encontrados, mas o projeto foi removido.'
          : 'Projeto excluído permanentemente e espaço liberado.'
      )
      setDeleteTarget(null)
    } catch {
      setError('Não foi possível excluir o projeto. Tente novamente.')
    } finally {
      setDeletingId(null)
    }
  }

  return (
    <div className="page">
      <section className="dashboard-premium-head">
        <div>
          <span className="premium-eyebrow"><Sparkles size={14}/> Seu espaço de criação</span>
          <h1>Projetos recentes</h1>
          <p>Olá, {firstName}. Seus vídeos, do conteúdo longo ao corte pronto.</p>
        </div>
        <Link to="/projects/new" className="btn-primary"><Plus size={17}/> Novo projeto</Link>
      </section>

      <div className="account-summary">
        <div><span>Plano</span><strong>{planLabel}</strong></div>
        <div>
          <span>Créditos</span>
          <strong className="credits-value">
            {creditsUnlimited ? <><InfinityIcon size={20}/> Ilimitados</> : (profile?.credits_balance ?? 0)}
          </strong>
        </div>
        <div><span>Status</span><strong>{profile?.is_active === false ? 'Bloqueado' : 'Ativo'}</strong></div>
      </div>

      {error && <div className="form-error">{error}</div>}
      {success && <div className="form-success">{success}</div>}
      {loading && <div className="panel"><p>Carregando projetos...</p></div>}

      {!loading && !projects.length && !error && (
        <div className="panel empty-state">
          <div className="premium-project-icon"><Scissors size={20}/></div>
          <h2>Seu primeiro projeto começa aqui.</h2>
          <p className="muted">Envie um vídeo e deixe o CortaAI encontrar os melhores momentos.</p>
          <Link to="/projects/new" className="btn-primary"><Plus size={17}/> Criar projeto</Link>
        </div>
      )}

      {!loading && projects.length > 0 && (
        <section className="premium-project-list" aria-label="Lista de projetos recentes">
          <div className="premium-project-table-head">
            <span>Projeto</span><span>Status</span><span>Resultado</span><span>Atualizado</span><span>Ações</span>
          </div>

          {projects.map(project => {
            const target = project.status === 'completed'
              ? `/projects/${project.id}/results`
              : `/projects/${project.id}/processing`
            const busy = projectBusy(project.status)

            return (
              <article className="premium-project-row" key={project.id}>
                <div className="premium-project-main">
                  <span className="premium-project-icon"><Scissors size={18}/></span>
                  <div>
                    <h3>{project.name}</h3>
                    <p>CortaAI • projeto de vídeo</p>
                  </div>
                </div>

                <span className={`premium-project-status ${busy ? 'busy' : ''}`}>
                  {busy ? <Clock3 size={13}/> : <CheckCircle2 size={13}/>}
                  {statusLabel(project.status)}
                </span>

                <span className="muted">{projectResult(project.status)}</span>
                <span className="muted">{new Date(project.updated_at || project.created_at).toLocaleString('pt-BR')}</span>

                <div className="premium-project-row-actions">
                  <Link className="premium-project-open" to={target}>Abrir →</Link>
                  <button
                    type="button"
                    className="premium-project-delete"
                    disabled={busy || deletingId === project.id}
                    title={busy ? 'Aguarde o processamento terminar para excluir.' : 'Excluir projeto e liberar espaço'}
                    onClick={() => {
                      setError('')
                      setSuccess('')
                      setDeleteTarget(project)
                    }}
                  >
                    {deletingId === project.id ? <LoaderCircle className="spin" size={14}/> : <Trash2 size={14}/>}
                  </button>
                </div>
              </article>
            )
          })}
        </section>
      )}

      {deleteTarget && (
        <div className="cortaai-modal-backdrop" role="presentation" onMouseDown={() => !deletingId && setDeleteTarget(null)}>
          <div
            className="cortaai-delete-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-project-title"
            onMouseDown={event => event.stopPropagation()}
          >
            <button
              type="button"
              className="cortaai-modal-close"
              aria-label="Fechar"
              disabled={Boolean(deletingId)}
              onClick={() => setDeleteTarget(null)}
            >
              <X size={19}/>
            </button>

            <div className="delete-modal-icon"><Trash2 size={24}/></div>
            <h2 id="delete-project-title">Excluir projeto?</h2>
            <p>Você está prestes a excluir <strong>{deleteTarget.name}</strong>.</p>

            <div className="delete-modal-warning">
              <strong>Esta ação é permanente.</strong>
              <span>
                Vídeo original, cortes, legendas, prévias, arquivos do editor,
                agendamentos e dados deste projeto serão removidos para liberar espaço.
              </span>
            </div>

            <div className="delete-modal-actions">
              <button type="button" className="btn-soft" disabled={Boolean(deletingId)} onClick={() => setDeleteTarget(null)}>
                Cancelar
              </button>
              <button type="button" className="btn-danger" disabled={Boolean(deletingId)} onClick={confirmDelete}>
                {deletingId
                  ? <><LoaderCircle className="spin" size={17}/> Excluindo...</>
                  : <><Trash2 size={17}/> Excluir definitivamente</>}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
