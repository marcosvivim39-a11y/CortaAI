import { FormEvent, useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { CalendarClock, Play, Trash2 } from 'lucide-react'
import { createSchedule, deleteSchedule, getProjectClipMetadata, getSchedules, runSchedule } from '../services/localApi'
import { getClips, getProjects } from '../services/projects'
import type { ClipExtraMetadata, ClipRow, ProjectRow, ScheduleItem } from '../types/project'

function statusLabel(status: ScheduleItem['status']) {
  const labels: Record<ScheduleItem['status'], string> = {
    scheduled: 'Agendado',
    publishing: 'Publicando',
    published: 'Publicado',
    waiting_connection: 'Aguardando conexão',
    failed: 'Erro',
    cancelled: 'Cancelado',
  }
  return labels[status]
}

export default function Scheduler() {
  const [params] = useSearchParams()
  const queryClip = params.get('clip') || ''
  const queryProject = params.get('project') || ''
  const [items, setItems] = useState<ScheduleItem[]>([])
  const [projects, setProjects] = useState<ProjectRow[]>([])
  const [clips, setClips] = useState<ClipRow[]>([])
  const [metadata, setMetadata] = useState<ClipExtraMetadata[]>([])
  const [clipId, setClipId] = useState(queryClip)
  const [projectId, setProjectId] = useState(queryProject)
  const [platform, setPlatform] = useState<'tiktok'|'instagram'|'youtube'>('tiktok')
  const [scheduledAt, setScheduledAt] = useState('')
  const [caption, setCaption] = useState('')
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  async function refresh() {
    try {
      setItems(await getSchedules())
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Não foi possível carregar os agendamentos.')
    }
  }

  useEffect(() => {
    refresh()
    getProjects()
      .then(rows => {
        const completed = rows.filter(row => row.status === 'completed')
        setProjects(completed.length ? completed : rows)
        if (!projectId && rows.length) setProjectId(rows[0].id)
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    if (!projectId) {
      setClips([])
      setMetadata([])
      return
    }

    Promise.all([
      getClips(projectId),
      getProjectClipMetadata(projectId).catch(() => [] as ClipExtraMetadata[]),
    ]).then(([clipRows, metaRows]) => {
      setClips(clipRows)
      setMetadata(metaRows)

      if (queryClip && clipRows.some(row => row.id === queryClip)) {
        setClipId(queryClip)
      } else if (!clipRows.some(row => row.id === clipId)) {
        setClipId(clipRows[0]?.id || '')
      }
    }).catch(e => setError(e instanceof Error ? e.message : 'Não foi possível carregar os cortes deste projeto.'))
  }, [projectId])

  const selectedMeta = useMemo(() => metadata.find(x => x.clip_id === clipId), [metadata, clipId])

  useEffect(() => {
    if (!selectedMeta) return
    setCaption([
      selectedMeta.description,
      selectedMeta.hashtags.join(' '),
    ].filter(Boolean).join('\n\n'))
  }, [selectedMeta])

  async function submit(e: FormEvent) {
    e.preventDefault()
    setError('')
    setMessage('')

    if (!projectId || !clipId || !scheduledAt) {
      setError('Escolha o projeto, o corte, a data e o horário.')
      return
    }

    const when = new Date(scheduledAt)
    if (Number.isNaN(when.getTime())) {
      setError('A data escolhida não é válida.')
      return
    }

    setBusy(true)
    try {
      await createSchedule({
        project_id: projectId,
        clip_id: clipId,
        platform,
        scheduled_at: when.toISOString(),
        caption,
      })
      setMessage('Publicação agendada com sucesso.')
      await refresh()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Não foi possível criar o agendamento.')
    } finally {
      setBusy(false)
    }
  }

  async function remove(id: string) {
    try {
      await deleteSchedule(id)
      await refresh()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Não foi possível remover o agendamento.')
    }
  }

  async function runNow(id: string) {
    setError('')
    try {
      await runSchedule(id)
      await refresh()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Não foi possível iniciar a publicação.')
    }
  }

  return (
    <div className="page">
      <span className="muted">Publicação</span>
      <h1>Agendamentos</h1>

      <div className="scheduler-grid">
        <form className="panel scheduler-form" onSubmit={submit}>
          <h2><CalendarClock size={20}/> Novo agendamento</h2>

          <label>Projeto
            <select value={projectId} onChange={e => setProjectId(e.target.value)}>
              <option value="">Selecione um projeto</option>
              {projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}
            </select>
          </label>

          <label>Corte
            <select value={clipId} onChange={e => setClipId(e.target.value)}>
              <option value="">Selecione um corte</option>
              {clips.map((clip, index) => (
                <option key={clip.id} value={clip.id}>
                  {clip.title || `Corte ${index + 1}`} • {Math.round(Number(clip.score || 0))} pts
                </option>
              ))}
            </select>
          </label>

          {selectedMeta && <div className="schedule-selected"><strong>{selectedMeta.title}</strong></div>}

          <label>Plataforma
            <select value={platform} onChange={e => setPlatform(e.target.value as 'tiktok'|'instagram'|'youtube')}>
              <option value="tiktok">TikTok</option>
              <option value="instagram">Instagram Reels</option>
              <option value="youtube">YouTube Shorts</option>
            </select>
          </label>

          <label>Data e horário
            <input type="datetime-local" value={scheduledAt} onChange={e => setScheduledAt(e.target.value)}/>
          </label>

          <label>Legenda da publicação
            <textarea rows={8} value={caption} onChange={e => setCaption(e.target.value)} placeholder="Descrição e hashtags"/>
          </label>

          <button className="btn-primary wide" disabled={busy || !clipId}>
            {busy ? 'Salvando...' : 'Agendar publicação'}
          </button>

          <p className="muted schedule-hint">
            A publicação automática depende da conexão da sua conta com a plataforma escolhida. Se a conexão não estiver disponível no horário marcado, o agendamento permanecerá aguardando.
          </p>

          {message && <div className="form-success">{message}</div>}
          {error && <div className="form-error">{error}</div>}
        </form>

        <section className="panel schedule-list">
          <h2>Próximas publicações</h2>
          {!items.length && <p className="muted">Nenhuma publicação agendada.</p>}

          {items.map(item => (
            <article className="schedule-item" key={item.id}>
              <div>
                <strong>{item.platform.toUpperCase()}</strong>
                <span>{new Date(item.scheduled_at).toLocaleString('pt-BR')}</span>
              </div>

              <span className={`schedule-status status-${item.status}`}>{statusLabel(item.status)}</span>

              {item.error && <p className="schedule-error">{item.error}</p>}

              <div className="schedule-actions">
                {item.status !== 'published' && (
                  <button className="btn-soft" onClick={() => runNow(item.id)}><Play size={14}/> Publicar agora</button>
                )}
                <button className="btn-soft" onClick={() => remove(item.id)}><Trash2 size={14}/> Remover</button>
              </div>
            </article>
          ))}
        </section>
      </div>
    </div>
  )
}
