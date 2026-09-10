import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { CalendarClock, Check, Copy, Download, Pencil } from 'lucide-react'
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

function normalizedTitle(value?: string | null) {
  return (value || '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ')
    .trim()
}

function clipInterval(clip: ClipRow) {
  const start = Number(clip.start_seconds)
  const explicitEnd = Number(clip.end_seconds)
  const duration = Number(clip.duration_seconds)
  const end = Number.isFinite(explicitEnd) && explicitEnd > start
    ? explicitEnd
    : start + (Number.isFinite(duration) && duration > 0 ? duration : 0)

  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return null
  return { start, end, duration: end - start }
}

function temporalOverlap(a: ClipRow, b: ClipRow) {
  if (a.video_id !== b.video_id) return 0
  const ia = clipInterval(a)
  const ib = clipInterval(b)
  if (!ia || !ib) return 0

  const intersection = Math.max(0, Math.min(ia.end, ib.end) - Math.max(ia.start, ib.start))
  const shortest = Math.min(ia.duration, ib.duration)
  return shortest > 0 ? intersection / shortest : 0
}

function isNearDuplicate(a: ClipRow, b: ClipRow) {
  const overlap = temporalOverlap(a, b)
  if (overlap >= 0.85) return true

  const titleA = normalizedTitle(a.title)
  const titleB = normalizedTitle(b.title)
  if (!titleA || titleA !== titleB || a.video_id !== b.video_id) return false

  const ia = clipInterval(a)
  const ib = clipInterval(b)
  if (!ia || !ib) return false
  const centerA = (ia.start + ia.end) / 2
  const centerB = (ib.start + ib.end) / 2
  return Math.abs(centerA - centerB) <= 5
}

function dedupeClips(rows: ClipRow[]) {
  const kept: ClipRow[] = []

  for (const clip of rows) {
    const duplicateIndex = kept.findIndex(existing => isNearDuplicate(existing, clip))
    if (duplicateIndex < 0) {
      kept.push(clip)
      continue
    }

    const existingScore = Number(kept[duplicateIndex].score || 0)
    const candidateScore = Number(clip.score || 0)
    if (candidateScore > existingScore) kept[duplicateIndex] = clip
  }

  return kept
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
        const rows = dedupeClips(await getClips(id))
        const withUrls = await Promise.all(rows.map(async clip => ({
          ...clip,
          signedUrl: clip.storage_path ? await getSignedClipUrl(clip.storage_path) : undefined,
        })))

        let metadata: ClipExtraMetadata[] = []
        try { metadata = await getProjectClipMetadata(id) } catch { /* API local pode estar reiniciando */ }

        if (!stopped) {
          setClips(withUrls)
          setExtras(metadata)
        }
      } catch (e) {
        if (!stopped) setError(e instanceof Error ? e.message : 'Falha ao carregar cortes.')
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
    <div className="page">
      <span className="muted">Projeto concluído</span>
      <div className="page-top">
        <h1>{clips.length} {clips.length === 1 ? 'corte encontrado' : 'cortes encontrados'}</h1>
        <Link className="btn-soft" to="/schedule"><CalendarClock size={17}/> Agendamentos</Link>
      </div>

      {error && <div className="form-error">{error}</div>}
      {!clips.length && !error && (
        <div className="panel">
          <h2>Nenhum corte disponível ainda.</h2>
          <p className="muted">Quando o worker concluir o job, os resultados aparecerão aqui.</p>
        </div>
      )}

      <div className="clips-grid clips-grid-final">
        {clips.map((clip, index) => {
          const extra = extraMap.get(clip.id)
          const title = extra?.title || clip.title || `Corte ${index + 1}`
          const description = extra?.description || 'Corte selecionado automaticamente pelo CortaAI.'
          const hashtags = extra?.hashtags?.length ? extra.hashtags : (clip.hashtags || [])

          return (
            <article className="clip-card clip-card-final" key={clip.id}>
              <div className="vertical-preview">
                {clip.signedUrl
                  ? <video controls preload="metadata" src={clip.signedUrl}/>
                  : <div className="caption-pill">Corte {index + 1}</div>}
              </div>

              <div className="clip-meta">
                <div className="clip-score-line">
                  <div className="cortascore-heading">
                    <strong>CortaScore {Math.round(Number(clip.score || 0))}</strong>
                    <span className="cortascore-label">{cortaScoreLabel(Number(clip.score || 0))}</span>
                  </div>
                  <span>{Math.round(Number(clip.duration_seconds || 0))}s • {clip.format || '9:16'}</span>
                </div>

                <div className="cortascore-breakdown">
                  <span>Base <strong>{Math.round(Number(clip.score_base ?? clip.score ?? 0))}</strong></span>
                  <span>Tendência <strong>+{Math.max(0, Math.round(Number(clip.trend_boost || 0)))}</strong></span>
                  {clip.trend_status && <span>Status <strong>{clip.trend_status}</strong></span>}
                  {!!extra?.trend_matches?.length && (
                    <span title={extra.trend_matches.join(', ')}>Sinais de tendência <strong>{extra.trend_matches.length}</strong></span>
                  )}
                </div>

                <h3 className="clip-title">{title}</h3>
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
                  <Pencil size={17}/> Editar corte
                </Link>

                <Link className="btn-soft wide" to={`/schedule?clip=${encodeURIComponent(clip.id)}&project=${encodeURIComponent(id || '')}`}>
                  <CalendarClock size={17}/> Agendar
                </Link>

                {clip.signedUrl && (
                  <a className="btn-soft wide" href={clip.signedUrl} download>
                    <Download size={17}/> Baixar corte
                  </a>
                )}
              </div>
            </article>
          )
        })}
      </div>
    </div>
  )
}
