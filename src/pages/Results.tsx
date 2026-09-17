import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import {
  CalendarClock,
  Check,
  Copy,
  Download,
  SlidersHorizontal,
  Sparkles,
} from 'lucide-react'
import { getClips, getSignedClipUrl } from '../services/projects'
import { getProjectClipMetadata } from '../services/localApi'
import type { ClipExtraMetadata, ClipRow } from '../types/project'

type ClipWithUrl = ClipRow & { signedUrl?: string }

function cortaScoreLabel(score: number) {
  if (score >= 90) return 'Excelente'
  if (score >= 80) return 'Muito forte'
  if (score >= 70) return 'Forte'
  if (score >= 60) return 'Bom'
  return 'Pode melhorar'
}

function trendStatusLabel(status?: string | null) {
  if (!status) return ''
  const labels: Record<string, string> = {
    trending: 'Em alta',
    rising: 'Crescendo',
    hot: 'Em alta',
    stable: 'Estável',
    neutral: 'Neutro',
    low: 'Baixo',
    weak: 'Fraco',
    strong: 'Forte',
  }
  return labels[status.toLowerCase()] || status
}

export default function Results() {
  const { id } = useParams()
  const [clips, setClips] = useState<ClipWithUrl[]>([])
  const [extras, setExtras] = useState<ClipExtraMetadata[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [copied, setCopied] = useState('')

  useEffect(() => {
    if (!id) return
    let stopped = false

    ;(async () => {
      try {
        const rows = await getClips(id)
        const withUrls = await Promise.all(rows.map(async clip => ({
          ...clip,
          signedUrl: clip.storage_path ? await getSignedClipUrl(clip.storage_path) : undefined,
        })))

        let metadata: ClipExtraMetadata[] = []
        try { metadata = await getProjectClipMetadata(id) } catch { /* o serviço pode estar reiniciando */ }

        if (!stopped) {
          setClips(withUrls)
          setExtras(metadata)
        }
      } catch {
        if (!stopped) setError('Não foi possível carregar os cortes. Tente novamente.')
      } finally {
        if (!stopped) setLoading(false)
      }
    })()

    return () => { stopped = true }
  }, [id])

  const extraMap = useMemo(() => new Map(extras.map(item => [item.clip_id, item])), [extras])

  async function copyTags(clipId: string, tags: string[]) {
    if (!tags.length) return
    await navigator.clipboard.writeText(tags.join(' '))
    setCopied(clipId)
    window.setTimeout(() => setCopied(''), 1400)
  }

  if (loading) return <div className="page"><p>Carregando resultados...</p></div>

  return (
    <div className="page results-premium-page">
      <section className="dashboard-premium-head">
        <div>
          <span className="premium-eyebrow"><Sparkles size={14}/> Análise concluída</span>
          <h1>{clips.length} {clips.length === 1 ? 'corte encontrado' : 'cortes encontrados'}</h1>
          <p>Cada corte é um momento independente, escolhido pelo potencial de retenção e pronto para editar.</p>
        </div>
        <Link className="btn-soft" to="/schedule"><CalendarClock size={17}/> Agendamentos</Link>
      </section>

      {error && <div className="form-error">{error}</div>}
      {!clips.length && !error && (
        <div className="panel">
          <h2>Nenhum corte disponível ainda.</h2>
          <p className="muted">Assim que o processamento terminar, seus cortes aparecerão aqui.</p>
        </div>
      )}

      <div className="clips-grid clips-grid-final">
        {clips.map((clip, index) => {
          const extra = extraMap.get(clip.id)
          const title = extra?.title || clip.title || `Corte ${index + 1}`
          const description = extra?.description || 'Corte selecionado automaticamente pelo CortaAI.'
          const hashtags = extra?.hashtags?.length ? extra.hashtags : (clip.hashtags || [])
          const score = Math.round(Number(clip.score || 0))

          return (
            <article className="clip-card clip-card-final" key={clip.id}>
              <div className="vertical-preview">
                {clip.signedUrl
                  ? <video controls preload="metadata" src={clip.signedUrl}/>
                  : <div className="caption-pill">Corte {index + 1}</div>}

                <div className="premium-score-badge">
                  <span className="premium-score-dot"/>
                  {score}% VIRAL
                </div>
              </div>

              <div className="clip-meta">
                <div className="clip-score-line">
                  <div className="cortascore-heading">
                    <strong>CortaScore {score}</strong>
                    <span className="cortascore-label">{cortaScoreLabel(score)}</span>
                  </div>
                  <span>{Math.round(Number(clip.duration_seconds || 0))}s • {clip.format || '9:16'}</span>
                </div>

                <div className="cortascore-breakdown">
                  <span>Base <strong>{Math.round(Number(clip.score_base ?? clip.score ?? 0))}</strong></span>
                  <span>Tendência <strong>+{Math.max(0, Math.round(Number(clip.trend_boost || 0)))}</strong></span>
                  {clip.trend_status && <span>Situação <strong>{trendStatusLabel(clip.trend_status)}</strong></span>}
                  {!!extra?.trend_matches?.length && (
                    <span title={extra.trend_matches.join(', ')}>Sinais <strong>{extra.trend_matches.length}</strong></span>
                  )}
                </div>

                <div className="premium-clip-title-line">
                  <div>
                    <h3 className="clip-title">{title}</h3>
                    <p className="premium-clip-spec">{Math.round(Number(clip.duration_seconds || 0))} segundos • pronto para vertical</p>
                  </div>
                  <span className="premium-sparkle"><Sparkles size={15}/></span>
                </div>

                <p className="clip-description">{description}</p>

                {hashtags.length > 0 && (
                  <div className="clip-hashtags">
                    <div>{hashtags.map(tag => <span key={tag}>{tag}</span>)}</div>
                    <button className="mini-copy" onClick={() => copyTags(clip.id, hashtags)}>
                      {copied === clip.id ? <Check size={14}/> : <Copy size={14}/>}
                      {copied === clip.id ? 'Copiado' : 'Copiar'}
                    </button>
                  </div>
                )}

                <Link className="btn-primary wide" to={`/projects/${id}/clips/${clip.id}/edit`}>
                  <SlidersHorizontal size={17}/> Editar corte
                </Link>

                <div className="premium-result-actions">
                  <Link className="btn-soft" to={`/schedule?clip=${encodeURIComponent(clip.id)}&project=${encodeURIComponent(id || '')}`}>
                    <CalendarClock size={17}/> Agendar
                  </Link>

                  {clip.signedUrl && (
                    <a className="btn-soft" href={clip.signedUrl} download>
                      <Download size={17}/> Baixar
                    </a>
                  )}
                </div>
              </div>
            </article>
          )
        })}
      </div>
    </div>
  )
}
