import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Infinity as InfinityIcon, LoaderCircle, Plus, Trash2, X } from 'lucide-react'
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
    rendering: 'Preparando cortes',
    processing: 'Processando',
    completed: 'Concluído',
    failed: 'Falhou',
  }
  return labels[status] || status
}

function projectBusy(status: string) {
  return ['uploading', 'queued', 'preparing', 'transcribing', 'analyzing', 'rendering', 'processing'].includes(status)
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

  useEffect(() => {
    let stopped = false
    getProjects()
      .then(rows => { if (!stopped) setProjects(rows) })
      .catch(e => { if (!stopped) setError(e instanceof Error ? e.message : 'Não foi possível carregar seus projetos.') })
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
          ? 'Projeto excluído. Alguns arquivos já não estavam disponíveis, mas os dados do projeto foram removidos.'
          : 'Projeto excluído permanentemente e espaço liberado.'
      )
      setDeleteTarget(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Não foi possível excluir o projeto.')
    } finally {
      setDeletingId(null)
    }
  }

  return (
    <div className="page">
      <div className="page-top">
        <div>
          <span className="muted">Olá, {firstName}</span>
          <h1>Seus projetos</h1>
        </div>
        <Link to="/projects/new" className="btn-primary"><Plus size={17}/> Novo projeto</Link>
      </div>

      <div className="account-summary">
        <div>
          <span>Plano</span>
          <strong>{profile?.role === 'owner' ? 'Administrador' : (profile?.plan || 'Free')}</strong>
        </div>
        <div>
          <span>Créditos</span>
          <strong className="credits-value">
            {creditsUnlimited ? <><InfinityIcon size={22}/> Ilimitados</> : (profile?.credits_balance ?? 0)}
          </strong>
        </div>
        <div>
          <span>Status</span>
          <strong>{profile?.is_active === false ? 'Bloqueado' : 'Ativo'}</strong>
        </div>
      </div>

      {error && <div className="form-error">{error}</div>}
      {success && <div className="form-success">{success}</div>}
      {loading && <div className="panel"><p>Carregando projetos...</p></div>}

      {!loading && !projects.length && !error && (
        <div className="panel empty-state">
          <h2>Seu primeiro projeto começa aqui.</h2>
          <p className="muted">Envie um vídeo e deixe o CortaAI encontrar momentos fortes, completos e diferentes entre si.</p>
          <Link to="/projects/new" className="btn-primary"><Plus size={17}/> Criar projeto</Link>
        </div>
      )}

      <div className="project-grid">
        {projects.map(p => {
          const target = p.status === 'completed'
            ? `/projects/${p.id}/results`
            : `/projects/${p.id}/processing`
          const busy = projectBusy(p.status)

          return (
            <article className="project-card" key={p.id}>
              <div className="thumb-placeholder">CortaAI</div>
              <div className="project-info">
                <span className={`status-pill status-${p.status}`}>{statusLabel(p.status)}</span>
                <h3>{p.name}</h3>
                <p>Criado em {new Date(p.created_at).toLocaleString('pt-BR')}</p>

                <div className="project-card-actions">
                  <Link to={target}>Abrir projeto →</Link>

                  <button
                    type="button"
                    className="project-delete-btn"
                    disabled={busy || deletingId === p.id}
                    title={busy ? 'Aguarde o processamento terminar para excluir.' : 'Excluir projeto e liberar espaço'}
                    onClick={() => {
                      setError('')
                      setSuccess('')
                      setDeleteTarget(p)
                    }}
                  >
                    {deletingId === p.id
                      ? <LoaderCircle className="spin" size={16}/>
                      : <Trash2 size={16}/>}
                    {busy ? 'Em processamento' : 'Excluir'}
                  </button>
                </div>
              </div>
            </article>
          )
        })}
      </div>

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
            <p>
              Você está prestes a excluir <strong>{deleteTarget.name}</strong>.
            </p>

            <div className="delete-modal-warning">
              <strong>Esta ação é permanente.</strong>
              <span>
                O vídeo original, os cortes, as legendas, os previews, os dados do editor e os agendamentos deste projeto serão removidos.
              </span>
            </div>

            <div className="delete-modal-actions">
              <button
                type="button"
                className="btn-soft"
                disabled={Boolean(deletingId)}
                onClick={() => setDeleteTarget(null)}
              >
                Cancelar
              </button>
              <button
                type="button"
                className="btn-danger"
                disabled={Boolean(deletingId)}
                onClick={confirmDelete}
              >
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
