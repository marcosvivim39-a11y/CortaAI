import { useEffect, useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  HardDrive,
  RefreshCw,
  Server,
} from 'lucide-react'
import { useAuth } from '../contexts/AuthContext'
import {
  getMaintenanceOverview,
  type MaintenanceOverview,
} from '../services/localApi'

function statusText(online: boolean) {
  return online ? 'Conectado' : 'Desconectado'
}

function workerStateText(state: string) {
  const labels: Record<string, string> = {
    online: 'Conectado',
    offline: 'Desconectado',
    idle: 'Disponível',
    busy: 'Ocupado',
    processing: 'Processando',
    running: 'Em execução',
    error: 'Com erro',
  }
  return labels[state] || state
}

export default function Maintenance() {
  const { isAdmin } = useAuth()
  const [data, setData] = useState<MaintenanceOverview | null>(null)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState('')

  async function refresh(silent = false) {
    if (!silent) setRefreshing(true)

    try {
      const result = await getMaintenanceOverview()
      setData(result)
      setError('')
    } catch (e) {
      setError(
        e instanceof Error
          ? e.message
          : 'Não foi possível carregar o painel de manutenção.'
      )
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }

  useEffect(() => {
    if (!isAdmin) {
      setLoading(false)
      return
    }

    refresh()

    const timer = window.setInterval(() => {
      refresh(true)
    }, 5000)

    return () => window.clearInterval(timer)
  }, [isAdmin])

  if (!isAdmin) {
    return (
      <div className="page">
        <section className="panel">
          <h1>Acesso restrito</h1>
          <p className="muted">
            O Painel de Manutenção está disponível apenas para administradores.
          </p>
        </section>
      </div>
    )
  }

  if (loading) {
    return (
      <div className="page">
        <p>Carregando manutenção...</p>
      </div>
    )
  }

  return (
    <div className="page">
      <div className="page-top">
        <div>
          <span className="muted">Administração</span>
          <h1>Painel de Manutenção</h1>
          <p className="muted">
            Estado técnico do CortaAI atualizado automaticamente.
          </p>
        </div>

        <button
          className="btn-soft"
          onClick={() => refresh()}
          disabled={refreshing}
        >
          <RefreshCw
            size={17}
            className={refreshing ? 'spin' : ''}
          />
          {refreshing ? 'Atualizando...' : 'Atualizar'}
        </button>
      </div>

      {error && (
        <div className="form-error">
          {error}
        </div>
      )}

      {data && (
        <>
          <div className="maintenance-grid">

            <section className="panel maintenance-card">
              <div className="maintenance-title">
                <Server size={20}/>
                <span>API</span>
              </div>

              <strong className={
                data.api.online
                  ? 'maintenance-ok'
                  : 'maintenance-error'
              }>
                {statusText(data.api.online)}
              </strong>

              <small className="muted">
                {data.api.service}
              </small>
            </section>

            <section className="panel maintenance-card">
              <div className="maintenance-title">
                <Cpu size={20}/>
                <span>Processador de vídeos</span>
              </div>

              <strong className={
                data.worker.online
                  ? 'maintenance-ok'
                  : 'maintenance-error'
              }>
                {statusText(data.worker.online)}
              </strong>

              <small className="muted">
                Estado: {workerStateText(data.worker.state)}
              </small>

              <small className="muted">
                Última comunicação: {
                  data.worker.last_seen_seconds == null
                    ? 'indisponível'
                    : `${Math.round(data.worker.last_seen_seconds)}s atrás`
                }
              </small>
            </section>

            <section className="panel maintenance-card">
              <div className="maintenance-title">
                <RefreshCw size={20}/>
                <span>Fila</span>
              </div>

              <strong>
                {data.jobs.active} em processamento
              </strong>

              <small className="muted">
                {data.jobs.queued} aguardando
              </small>

              <small className="muted">
                {data.jobs.failed} com falha
              </small>
            </section>

            <section className="panel maintenance-card">
              <div className="maintenance-title">
                <HardDrive size={20}/>
                <span>Disco D:</span>
              </div>

              <strong>
                {data.disk.free_gb.toFixed(1)} GB livres
              </strong>

              <small className="muted">
                {data.disk.used_percent.toFixed(1)}% utilizado
              </small>
            </section>

          </div>

          <section className="panel maintenance-jobs">
            <h2>Resumo da fila</h2>

            <div className="maintenance-job-grid">
              <div>
                <span>Total</span>
                <strong>{data.jobs.total}</strong>
              </div>

              <div>
                <span>Na fila</span>
                <strong>{data.jobs.queued}</strong>
              </div>

              <div>
                <span>Processando</span>
                <strong>{data.jobs.active}</strong>
              </div>

              <div>
                <span>Concluídos</span>
                <strong>{data.jobs.completed}</strong>
              </div>

              <div>
                <span>Falhas</span>
                <strong>{data.jobs.failed}</strong>
              </div>
            </div>
          </section>

          <section className="panel">
            <div className="maintenance-section-title">
              <div>
                <h2>Erros recentes</h2>
                <p className="muted">
                  Últimos processamentos que terminaram com falha.
                </p>
              </div>

              {data.recent_errors.length === 0
                ? <CheckCircle2 size={24}/>
                : <AlertTriangle size={24}/>
              }
            </div>

            {!data.recent_errors.length ? (
              <div className="maintenance-empty">
                Nenhuma falha recente encontrada.
              </div>
            ) : (
              <div className="maintenance-errors">
                {data.recent_errors.map(item => (
                  <article
                    className="maintenance-error-row"
                    key={item.id}
                  >
                    <div>
                      <strong>
                        {item.current_step || 'Falha no processamento'}
                      </strong>

                      <small className="muted">
                        Processo {item.id.slice(0, 8)}
                        {item.progress != null
                          ? ` • ${Math.round(item.progress)}%`
                          : ''
                        }
                      </small>
                    </div>

                    <p>
                      {item.error_message || 'Erro sem detalhes.'}
                    </p>
                  </article>
                ))}
              </div>
            )}
          </section>

          <p className="muted maintenance-updated">
            Última atualização: {
              new Date(data.generated_at).toLocaleTimeString('pt-BR')
            }
          </p>
        </>
      )}
    </div>
  )
}