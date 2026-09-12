import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { CalendarClock, Check, Copy, Download, Pencil } from 'lucide-react'
import { getClips, getSignedClipUrl } from '../services/projects'
import { getProjectClipMetadata } from '../services/localApi'
import type { ClipExtraMetadata, ClipRow } from '../types/project'
import '../results-redesign.css'

type ClipWithUrl = ClipRow & { signedUrl?: string }

const TITLE_STOPWORDS = new Set([
  'a', 'ao', 'aos', 'as', 'com', 'como', 'da', 'das', 'de', 'do', 'dos', 'e', 'em', 'essa', 'esse',
  'esta', 'este', 'isso', 'na', 'nas', 'no', 'nos', 'o', 'os', 'ou', 'para', 'por', 'pra', 'pro',
  'que', 'se', 'sem', 'sua', 'suas', 'um', 'uma', 'uns', 'umas',
])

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

function titleSimilarity(a?: string | null, b?: string | null) {
  const meaningfulWords = (value?: string | null) => normalizedTitle(value)
    .split(' ')
    .filter(word => word.length >= 3 && !TITLE_STOPWORDS.has(word))

  const wordsA = new Set(meaningfulWords(a))
  const wordsB = new Set(meaningfulWords(b))
  if (!wordsA.size || !wordsB.size) return 0

  let intersection = 0
  for (const word of wordsA) {
    if (wordsB.has(word)) intersection += 1
  }

  const union = new Set([...wordsA, ...wordsB]).size
  return union > 0 ? intersection / union : 0
}

function isNearDuplicate(a: ClipRow, b: ClipRow) {
  const overlap = temporalOverlap(a, b)
  if (overlap >= 0.7) return true
  if (a.video_id !== b.video_id) return false

  const similarity = titleSimilarity(a.title, b.title)
  if (similarity >= 0.9) return true
  if (similarity >= 0.65 && overlap >= 0.45) return true
  if (similarity < 0.75) return false

  const ia = clipInterval(a)
  const ib = clipInterval(b)
  if (!ia || !ib) return false
  const centerA = (ia.start + ia.end) / 2
  const centerB = (ib.start + ib.end) / 2
  return Math.abs(centerA - centerB) <= 12
}

function clipCenter(clip: ClipRow) {
  const interval = clipInterval(clip)
  return interval ? (interval.start + interval.end) / 2 : null
}

function diversityRank(clip: ClipRow, selected: ClipRow[]) {
  const baseScore = Number(clip.score || 0)
  const center = clipCenter(clip)
  if (!selected.length || center === null) return baseScore

  const distances = selected
    .filter(item => item.video_id === clip.video_id)
    .map(clipCenter)
    .filter((value): value is number => value !== null)
    .map(value => Math.abs(center - value))

  if (!distances.length) return baseScore
  const nearestDistance = Math.min(...distances)
  const separationBonus = Math.min(8, (nearestDistance / 45) * 8)
  return baseScore + separationBonus
}

function dedupeClips(rows: ClipRow[]) {
  const ranked = [...rows].sort((a, b) => {
    const scoreDiff = Number(b.score || 0) - Number(a.score || 0)
    if (scoreDiff !== 0) return scoreDiff
    return Number(a.start_seconds || 0) - Number(b.start_seconds || 0)
  })

  const kept: ClipRow[] = []
  for (const clip of ranked) {
    if (!kept.some(existing => isNearDuplicate(existing, clip))) kept.push(clip)
  }

  const selected: ClipRow[] = []
  const remaining = [...kept]

  while (selected.length < 3 && remaining.length) {
    remaining.sort((a, b) => {
      const rankDiff = diversityRank(b, selected) - diversityRank(a, selected)
      if (rankDiff !== 0) return rankDiff
      return Number(b.score || 0) - Number(a.score || 0)
    })
    selected.push(remaining.shift() as ClipRow)
  }

  return selected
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
        const withUrls = await Promise.all(rows.map(async clip => {
          let signedUrl: string | undefined

          if (clip.storage_path) {
            try {
              signedUrl = await getSignedClipUrl(clip.storage_path)
            } catch {
              // Uma prévia indisponível não deve esconder os outros cortes.
            }
          }

          return { ...clip, signedUrl }
        }))

        let metadata: ClipExtraMetadata[] = []
        try { metadata = await getProjectClipMetadata(id) } catch { /* metadados extras são opcionais */ }

        if (!stopped) {
          setClips(withUrls)
          setExtras(metadata)
        }
      } catch (e) {
        if (!stopped) setError(e instanceof Error ? e.message : 'Não foi possível carregar os cortes.')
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
    <div className="page results-page">
      <div className="results-hero">
        <div>
          <span className="results-eyebrow">Análise concluída</span>
          <h1>{clips.length} {clips.length === 1 ? 'corte encontrado' : 'cortes encontrados'}</h1>
          <p>Cada corte é um momento independente, escolhido pela força do conteúdo e pronto para revisar, editar ou publicar.</p>
        </div>
        <Link className="btn-soft results-schedule-link" to="/schedule"><CalendarClock size={17}/> Agendamentos</Link>
      </div>

      {error && <div className="form-error">{error}</div>}
      {!clips.length && !error && (
        <div className="panel">
          <h2>Nenhum corte disponível ainda.</h2>
          <p className="muted">Quando a análise terminar, os cortes selecionados aparecerão aqui.</p>
        </div>
      )}

      <div className="clips-grid clips-grid-final">
        {clips.map(clip => {
          const extra = extraMap.get(clip.id)
          const title = extra?.title || clip.title || 'Corte selecionado'
          const description = extra?.description || 'Momento selecionado automaticamente pelo CortaAI para sua revisão.'
          const hashtags = extra?.hashtags?.length ? extra.hashtags : (clip.hashtags || [])
          const score = Math.max(0, Math.min(100, Math.round(Number(clip.score || 0))))

          return (
            <article className="clip-card clip-card-final" key={clip.id}>
              <div className="vertical-preview">
                <span className="clip-score-overlay"><i /> CORTASCORE {score}</span>
                {clip.signedUrl
                  ? <video controls preload="metadata" src={clip.signedUrl}/>
                  : <div className="caption-pill">Prévia indisponível</div>}
              </div>

              <div className="clip-meta">
                <h3 className="clip-title">{title}</h3>
                <div className="clip-technical-meta">
                  <span>{Math.round(Number(clip.duration_seconds || 0))}s</span>
                  <span>{clip.format || '9:16'}</span>
                  {clip.trend_status && <span>{clip.trend_status}</span>}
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

                <div className="clip-actions-final">
                  <Link className="btn-primary wide clip-edit-action" to={`/projects/${id}/clips/${clip.id}/edit`}>
                    <Pencil size={17}/> Editar corte
                  </Link>

                  <div className="clip-secondary-actions">
                    <Link className="btn-soft wide" to={`/schedule?clip=${encodeURIComponent(clip.id)}&project=${encodeURIComponent(id || '')}`}>
                      <CalendarClock size={17}/> Agendar
                    </Link>

                    {clip.signedUrl && (
                      <a className="btn-soft wide" href={clip.signedUrl} download>
                        <Download size={17}/> Baixar
                      </a>
                    )}
                  </div>
                </div>
              </div>
            </article>
          )
        })}
      </div>
    </div>
  )
}
