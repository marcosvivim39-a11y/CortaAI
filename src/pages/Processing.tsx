import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { getLatestJob, getProject } from '../services/projects'
import { getWorkerStatus, type WorkerStatus } from '../services/localApi'
import type { JobRow, ProjectRow } from '../types/project'

const steps = [
  { key: 'queued', label: 'Na fila' },
  { key: 'preparing', label: 'Preparando vídeo' },
  { key: 'transcribing', label: 'Transcrevendo' },
  { key: 'analyzing', label: 'Analisando conteúdo' },
  { key: 'rendering', label: 'Gerando cortes' },
  { key: 'completed', label: 'Finalizando' },
]

const order = ['queued', 'preparing', 'transcribing', 'analyzing', 'rendering', 'completed']

function currentStepText(job: JobRow | null) {
  if (!job) return 'Aguardando o início do processamento.'

  switch (job.status) {
    case 'queued':
      return 'Seu vídeo está aguardando na fila.'
    case 'preparing':
      return 'Preparando o trecho selecionado para análise.'
    case 'transcribing':
      return 'Transcrevendo o conteúdo do vídeo.'
    case 'analyzing':
      return 'Analisando contexto, ganchos, emoção e conclusão.'
    case 'rendering':
      return 'Gerando e finalizando seus cortes.'
    case 'completed':
      return 'Processamento concluído.'
    case 'failed':
      return 'Não foi possível concluir o processamento.'
    default:
      return 'Processando seu vídeo.'
  }
}

export default function Processing() {
  const { id } = useParams()
  const nav = useNavigate()
  const [project, setProject] = useState<ProjectRow | null>(null)
  const [job, setJob] = useState<JobRow | null>(null)
  const [error, setError] = useState('')
  const [worker, setWorker] = useState<WorkerStatus | null>(null)

  useEffect(() => {
    if (!id) return
    let stopped = false

    async function refresh() {
      try {
        const [p, j, workerState] = await Promise.all([
          getProject(id!),
          getLatestJob(id!),
          getWorkerStatus().catch(() => ({
            online: false,
            state: 'offline',
            busy: false,
            last_seen_seconds: null,
          } as WorkerStatus)),
        ])
        if (stopped) return
        setProject(p)
        setJob(j)
        setWorker(workerState)
        setError('')
        if (j?.status === 'completed') nav(`/projects/${id}/results`, { replace: true })
      } catch {
        if (!stopped) setError('Não foi possível consultar o processamento. Tente novamente em instantes.')
      }
    }

    refresh()
    const timer = window.setInterval(refresh, 1000)
    return () => {
      stopped = true
      window.clearInterval(timer)
    }
  }, [id, nav])

  const currentIndex = job ? order.indexOf(job.status) : -1
  const progress = Math.round(Number(job?.progress ?? 0))

  return (
    <div className="page narrow">
      <span className="muted">{project?.name || 'Processamento'}</span>
      <h1>O CortaAI está trabalhando no seu vídeo</h1>

      <div className="panel">
        <div className="big-progress">
          <div style={{ width: `${Math.max(0, Math.min(100, progress))}%` }}/>
        </div>

        <div className="progress-number">{progress}%</div>

        <div className="process-list">
          {steps.map((step, index) => {
            const done = job?.status === 'completed' || (currentIndex >= 0 && index < currentIndex)
            const active = index === currentIndex && job?.status !== 'failed'
            return (
              <div className={done ? 'done' : active ? 'active-step' : ''} key={step.key}>
                <span>{done ? '✓' : active ? '●' : '○'}</span>
                {step.label}
              </div>
            )
          })}
        </div>

        <p className="processing-current-step">
          {currentStepText(job)}
        </p>

        {job?.status === 'queued' && (
          <div className={`queue-note ${worker?.online ? 'worker-online' : 'worker-offline'}`}>
            {worker?.online
              ? worker.busy
                ? 'O mecanismo de processamento está ocupado. Seu vídeo está na fila e começará automaticamente assim que houver disponibilidade.'
                : 'O mecanismo de processamento está disponível. Seu vídeo será iniciado automaticamente.'
              : 'O mecanismo de processamento está desconectado. Seu vídeo permanecerá seguro na fila e será retomado quando o serviço voltar.'}
          </div>
        )}

        {job?.status === 'failed' && (
          <div className="form-error">Não foi possível concluir este vídeo. Tente novamente.</div>
        )}

        {error && <div className="form-error">{error}</div>}
        <Link to="/dashboard" className="btn-soft">Voltar aos projetos</Link>
      </div>
    </div>
  )
}
