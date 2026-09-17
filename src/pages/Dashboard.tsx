import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  CheckCircle2,
  Clock3,
  LoaderCircle,
  MoreHorizontal,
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
  return '—'
}

function projectDetail(project: ProjectRow) {
  const status = String(project.status || '')
  if (status === 'completed') return 'Vídeo analisado • cortes prontos'
  if (status === 'failed') return 'Processamento interrompido'
  return 'Vídeo em processamento pelo CortaAI'
}

export default function Dashboard() {
  const { profile, user } = useAuth()
  const [projects, setProjects] = useState<ProjectRow[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [deleteTarget, setDeleteTarget] = useState<ProjectRow | null>(null)
  const [deletingId, setDeletingId] = useState<string | null>(null)
  const firstName = profile?.full_name?.split(' ')[0] || user?.email?.split('@')[0] || 'Criador'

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
    <div className="page lovable-dashboard">
      <section className="lovable-page-heading">
        <div>
          <span className="premium-eyebrow"><Sparkles size={14}/> Seu espaço de criação</span>
          <h1>Projetos recentes</h1>
          <p>Olá, {firstName}. Seus vídeos, do conteúdo longo ao corte pronto.</p>
        </div>
        <Link to="/projects/new" className="btn-primary lovable-new-project"><Plus size={18}/> Novo projeto</Link>
      </section>

      {error && <div className="form-error">{error}</div>}
      {success && <div className="form-success">{success}</div>}
      {loading && <div className="lovable-loading-card"><LoaderCircle className="spin" size={18}/> Carregando projetos...</div>}

      {!loading && !projects.length && !error && (
        <section className="lovable-empty-card">
          <span className="lovable-empty-icon"><Scissors size={24}/></span>
          <h2>Seu primeiro projeto começa aqui.</h2>
          <p>Envie um vídeo e deixe o CortaAI encontrar os melhores momentos.</p>
          <Link to="/projects/new" className="btn-primary"><Plus size={17}/> Criar projeto</Link>
        </section>
      )}

      {!loading && projects.length > 0 && (
        <section className="lovable-project-table" aria-label="Lista de projetos recentes">
          <div className="lovable-project-table-head">
            <span>Projeto</span>
            <span>Status</span>
            <span>Resultado</span>
            <span>Atualizado</span>
            <span />
          </div>

          <div className="lovable-project-table-body">
            {projects.map(project => {
              const target = project.status === 'completed'
                ? `/projects/${project.id}/results`
                : `/projects/${project.id}/processing`
              const busy = projectBusy(project.status)

              return (
                <article className="lovable-project-row" key={project.id}>
                  <div className="lovable-project-main">
                    <span className="lovable-project-icon"><Scissors size={20}/></span>
                    <div>
                      <h2>{project.name}</h2>
                      <p>{projectDetail(project)}</p>
                    </div>
                  </div>

                  <div>
                    <span className={busy ? 'lovable-status lovable-status-processing' : 'lovable-status lovable-status-ready'}>
                      {busy ? <Clock3 size={12}/> : <CheckCircle2 size={12}/>}
                      {statusLabel(project.status)}
                    </span>
                  </div>

                  <strong className="lovable-result">{projectResult(project.status)}</strong>
                  <span className="lovable-date">{new Date(project.updated_at || project.created_at).toLocaleString('pt-BR')}</span>

                  <div className="lovable-row-actions">
                    <Link to={target} className="lovable-open-project">Abrir</Link>
                    <button
                      type="button"
                      className="lovable-more"
                      title={busy ? 'Projeto em processamento' : 'Excluir projeto'}
                      disabled={busy || deletingId === project.id}
                      onClick={() => {
                        if (busy) return
                        setError('')
                        setSuccess('')
                        setDeleteTarget(project)
                      }}
                    >
                      {deletingId === project.id ? <LoaderCircle className="spin" size={16}/> : <MoreHorizontal size={19}/>}
                    </button>
                  </div>
                </article>
              )
            })}
          </div>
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
