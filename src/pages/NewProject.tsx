import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  CheckCircle2,
  Film,
  Link2,
  Maximize2,
  Play,
  RotateCcw,
  UploadCloud,
  Youtube,
} from 'lucide-react'
import { createJob, createProject, createVideoRecord } from '../services/projects'
import {
  getVideoPreviewUrl,
  getVideoStoryboard,
  getYoutubeInfo,
  importYoutubeVideo,
  uploadOriginalVideo,
} from '../services/upload'
import type { StoryboardFrame, YoutubeVideoInfo } from '../services/upload'
import type { ProcessingSettings, ProjectRow, VideoRow } from '../types/project'

function formatBytes(bytes: number) {
  if (!bytes) return '0 MB'
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

function clamp(value: number, min: number, max: number) {
  return Math.max(min, Math.min(max, value))
}

function formatTime(seconds: number) {
  const safe = Math.max(0, Math.floor(Number(seconds) || 0))
  const hours = Math.floor(safe / 3600)
  const minutes = Math.floor((safe % 3600) / 60)
  const secs = safe % 60

  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
  }

  return `${minutes}:${String(secs).padStart(2, '0')}`
}

export default function NewProject() {
  const nav = useNavigate()
  const videoRef = useRef<HTMLVideoElement | null>(null)
  const timelineRef = useRef<HTMLDivElement | null>(null)
  const localStoryboardRequestRef = useRef(0)

  const [source, setSource] = useState<'youtube' | 'upload'>('youtube')
  const [youtubeUrl, setYoutubeUrl] = useState('')
  const [youtubeMessage, setYoutubeMessage] = useState('')
  const [youtubeInfo, setYoutubeInfo] = useState<YoutubeVideoInfo | null>(null)
  const [youtubeImporting, setYoutubeImporting] = useState(false)
  const [youtubeProgress, setYoutubeProgress] = useState(0)
  const [youtubeFallbackActive, setYoutubeFallbackActive] = useState(false)
  const [file, setFile] = useState<File | null>(null)
  const [previewUrl, setPreviewUrl] = useState('')
  const [fileDuration, setFileDuration] = useState(0)
  const [uploadedProject, setUploadedProject] = useState<ProjectRow | null>(null)
  const [uploadedVideo, setUploadedVideo] = useState<VideoRow | null>(null)

  const [timelineVideoUrl, setTimelineVideoUrl] = useState('')
  const [timelineDuration, setTimelineDuration] = useState(0)
  const [rangeStart, setRangeStart] = useState(0)
  const [rangeEnd, setRangeEnd] = useState(0)
  const [windowStart, setWindowStart] = useState(0)
  const [windowEnd, setWindowEnd] = useState(0)
  const [storyboard, setStoryboard] = useState<StoryboardFrame[]>([])
  const [storyboardBusy, setStoryboardBusy] = useState(false)
  const [dragging, setDragging] = useState<'start' | 'end' | null>(null)
  const [playhead, setPlayhead] = useState(0)

  const [clipsCount, setClipsCount] = useState(3)
  const [clipDuration, setClipDuration] = useState(45)
  const [format, setFormat] = useState('9:16')
  const [mode, setMode] = useState('best')
  const [captions, setCaptions] = useState(true)
  const [busy, setBusy] = useState(false)
  const [progress, setProgress] = useState(0)
  const [uploaded, setUploaded] = useState(0)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')

  const projectName = useMemo(() => {
    if (!file) return 'Novo projeto'
    return file.name.replace(/\.[^.]+$/, '').slice(0, 80) || 'Novo projeto'
  }, [file])

  const selectedDuration = Math.max(0, rangeEnd - rangeStart)
  const timelineReady = Boolean(
    (source === 'upload' && file && previewUrl && timelineDuration > 0) ||
    (uploadedVideo && timelineVideoUrl)
  )
  const timelineSpan = Math.max(0.001, windowEnd - windowStart)
  const selectionLeft = clamp(((rangeStart - windowStart) / timelineSpan) * 100, 0, 100)
  const selectionRight = clamp(((rangeEnd - windowStart) / timelineSpan) * 100, 0, 100)
  const selectionWidth = Math.max(0, selectionRight - selectionLeft)
  const playheadLeft = clamp(((playhead - windowStart) / timelineSpan) * 100, 0, 100)

  useEffect(() => {
    if (!file) {
      setPreviewUrl('')
      setFileDuration(0)
      return
    }

    const url = URL.createObjectURL(file)
    setPreviewUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [file])

  const generateLocalStoryboard = useCallback(async (
    url: string,
    start: number,
    end: number,
    count = 14,
  ) => {
    const requestId = ++localStoryboardRequestRef.current
    setStoryboardBusy(true)

    try {
      const video = document.createElement('video')
      video.preload = 'auto'
      video.muted = true
      video.playsInline = true
      video.src = url

      if (video.readyState < 1) {
        await new Promise<void>((resolve, reject) => {
          const cleanup = () => {
            video.removeEventListener('loadedmetadata', onReady)
            video.removeEventListener('error', onError)
          }
          const onReady = () => {
            cleanup()
            resolve()
          }
          const onError = () => {
            cleanup()
            reject(new Error('Não foi possível ler o vídeo local para montar a timeline.'))
          }
          video.addEventListener('loadedmetadata', onReady, { once: true })
          video.addEventListener('error', onError, { once: true })
        })
      }

      const duration = Number(video.duration || end || 0)
      const safeStart = clamp(start, 0, Math.max(0, duration))
      const safeEnd = clamp(end || duration, safeStart, duration || end)
      const total = Math.max(1, count)

      setTimelineDuration(duration)
      setWindowStart(safeStart)
      setWindowEnd(safeEnd)
      setStoryboard([])

      const canvas = document.createElement('canvas')
      canvas.width = 192
      canvas.height = 108
      const ctx = canvas.getContext('2d', { alpha: false })
      if (!ctx) throw new Error('Não foi possível preparar a prévia visual da timeline.')

      const frames: StoryboardFrame[] = []

      const seek = (time: number) => new Promise<void>((resolve, reject) => {
        const onSeeked = () => {
          cleanup()
          resolve()
        }
        const onError = () => {
          cleanup()
          reject(new Error('Não foi possível carregar uma prévia deste ponto do vídeo.'))
        }
        const cleanup = () => {
          video.removeEventListener('seeked', onSeeked)
          video.removeEventListener('error', onError)
        }
        video.addEventListener('seeked', onSeeked, { once: true })
        video.addEventListener('error', onError, { once: true })
        video.currentTime = clamp(time, 0, Math.max(0, duration - 0.05))
      })

      for (let index = 0; index < total; index += 1) {
        if (requestId !== localStoryboardRequestRef.current) return

        const ratio = total === 1 ? 0 : index / (total - 1)
        const time = safeStart + (safeEnd - safeStart) * ratio

        await seek(time)
        if (requestId !== localStoryboardRequestRef.current) return

        const videoWidth = Math.max(1, video.videoWidth || 192)
        const videoHeight = Math.max(1, video.videoHeight || 108)
        const sourceRatio = videoWidth / videoHeight
        const targetRatio = canvas.width / canvas.height

        let sx = 0
        let sy = 0
        let sw = videoWidth
        let sh = videoHeight

        if (sourceRatio > targetRatio) {
          sw = videoHeight * targetRatio
          sx = (videoWidth - sw) / 2
        } else if (sourceRatio < targetRatio) {
          sh = videoWidth / targetRatio
          sy = (videoHeight - sh) / 2
        }

        ctx.drawImage(video, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height)
        frames.push({
          time,
          image: canvas.toDataURL('image/jpeg', 0.58),
        })

        setStoryboard([...frames])
        await new Promise(resolve => window.setTimeout(resolve, 0))
      }
    } finally {
      if (requestId === localStoryboardRequestRef.current) {
        setStoryboardBusy(false)
      }
    }
  }, [])

  const loadStoryboard = useCallback(async (
    videoId: string,
    start: number,
    end?: number,
  ) => {
    setStoryboardBusy(true)
    try {
      const data = await getVideoStoryboard(videoId, start, end, 24)
      const duration = Number(data.duration || 0)
      const nextStart = Number(data.window_start || 0)
      const nextEnd = Number(data.window_end || duration)

      setTimelineDuration(duration)
      setWindowStart(nextStart)
      setWindowEnd(nextEnd)
      setStoryboard(data.frames || [])

      return data
    } finally {
      setStoryboardBusy(false)
    }
  }, [])

  useEffect(() => {
    if (source !== 'upload' || !previewUrl || fileDuration <= 0) return

    setTimelineVideoUrl(previewUrl)
    setTimelineDuration(fileDuration)
    setRangeStart(0)
    setRangeEnd(fileDuration)
    setWindowStart(0)
    setWindowEnd(fileDuration)
    setPlayhead(0)

    void generateLocalStoryboard(previewUrl, 0, fileDuration, 14)
  }, [fileDuration, generateLocalStoryboard, previewUrl, source])

  async function prepareTimeline(video: VideoRow, knownDuration?: number) {
    setStatus('Montando timeline visual...')
    const videoUrl = await getVideoPreviewUrl(video.id)
    setTimelineVideoUrl(videoUrl)

    const data = await loadStoryboard(video.id, 0, knownDuration || undefined)
    const duration = Number(data.duration || knownDuration || 0)

    setRangeStart(0)
    setRangeEnd(duration)
    setPlayhead(0)
    setStatus('Timeline pronta. Escolha exatamente o trecho que a IA deve analisar.')
  }

  function resetTimeline() {
    localStoryboardRequestRef.current += 1
    setTimelineVideoUrl('')
    setTimelineDuration(0)
    setRangeStart(0)
    setRangeEnd(0)
    setWindowStart(0)
    setWindowEnd(0)
    setStoryboard([])
    setPlayhead(0)
    setDragging(null)
  }

  async function loadYoutubePreview() {
    if (busy) return

    setYoutubeMessage('')
    setYoutubeInfo(null)
    setYoutubeImporting(false)
    setYoutubeProgress(0)
    setYoutubeFallbackActive(false)
    setUploadedProject(null)
    setUploadedVideo(null)
    resetTimeline()
    setStatus('')
    setError('')

    const url = youtubeUrl.trim()

    if (!url) {
      setError('Cole um link do YouTube primeiro.')
      return
    }

    if (!/^https?:\/\/(www\.)?(youtube\.com|youtu\.be)\//i.test(url)) {
      setError('Esse link não parece ser do YouTube.')
      return
    }

    setBusy(true)
    setStatus('Buscando vídeo no YouTube...')

    try {
      const info = await getYoutubeInfo(url)
      setYoutubeInfo(info)
      setYoutubeMessage('Vídeo encontrado. Confira a prévia antes de importar.')
      setStatus('')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Não foi possível carregar o vídeo do YouTube.')
      setStatus('')
    } finally {
      setBusy(false)
    }
  }

  async function importYoutube() {
    if (!youtubeInfo || busy || uploadedVideo) return

    const url = youtubeUrl.trim()
    setBusy(true)
    setYoutubeImporting(true)
    setYoutubeProgress(0)
    setError('')
    setStatus('Criando projeto...')

    let project: ProjectRow | null = uploadedProject

    try {
      const nextProjectName = (youtubeInfo.title || 'Vídeo do YouTube').slice(0, 80)
      project = project || await createProject(nextProjectName)
      setUploadedProject(project)
      setYoutubeFallbackActive(false)

      setStatus('Preparando vídeo do YouTube...')
      const imported = await importYoutubeVideo(url, project.id, update => {
        const nextProgress = Math.max(0, Math.min(100, Math.round(update.progress || 0)))
        setYoutubeProgress(nextProgress)
        setStatus(update.message || `Preparando vídeo do YouTube... ${nextProgress}%`)
      })

      setYoutubeProgress(100)
      setStatus('Registrando vídeo...')
      const video = await createVideoRecord({
        projectId: project.id,
        filename: imported.filename,
        storagePath: imported.storage_path,
        sizeBytes: imported.size_bytes,
      })

      setUploadedProject(project)
      setUploadedVideo(video)
      setYoutubeFallbackActive(false)
      setYoutubeMessage('Vídeo importado com sucesso.')

      await prepareTimeline(video, Number(imported.duration || youtubeInfo.duration || 0))
    } catch (e) {
      const message = e instanceof Error ? e.message : 'Não foi possível importar o vídeo do YouTube.'
      const blockedByYoutube =
        message.toLowerCase().includes('verificação anti-bot') ||
        message.toLowerCase().includes('indisponível para importação pelo servidor')

      if (blockedByYoutube && project) {
        setUploadedProject(project)
        setYoutubeFallbackActive(true)
        setYoutubeMessage(
          'O YouTube bloqueou a transferência automática no servidor. O link, o vídeo encontrado e o projeto foram preservados. Você pode tentar novamente ou continuar com o arquivo do mesmo vídeo.'
        )
        setError('')
      } else {
        setError(message)
      }
      setStatus('')
    } finally {
      setBusy(false)
      setYoutubeImporting(false)
    }
  }

  async function uploadFirst() {
    if (!file || busy || uploadedVideo) return

    setBusy(true)
    setError('')
    setStatus('Criando projeto...')

    try {
      const project = uploadedProject || await createProject(projectName)
      setUploadedProject(project)
      setStatus('Enviando vídeo...')

      const storagePath = await uploadOriginalVideo(file, project.id, (percent, loaded) => {
        setProgress(percent)
        setUploaded(loaded)
      })

      setStatus('Registrando vídeo...')
      const video = await createVideoRecord({
        projectId: project.id,
        filename: file.name,
        storagePath,
        sizeBytes: file.size,
      })

      setUploadedProject(project)
      setUploadedVideo(video)
      setYoutubeFallbackActive(false)
      setTimelineVideoUrl(previewUrl)
      if (fileDuration > 0) {
        setTimelineDuration(fileDuration)
        if (rangeEnd <= 0) {
          setRangeStart(0)
          setRangeEnd(fileDuration)
          setWindowStart(0)
          setWindowEnd(fileDuration)
        }
      }
      setStatus('Vídeo enviado. Sua seleção visual foi preservada.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Não foi possível enviar o vídeo.')
      setStatus('')
    } finally {
      setBusy(false)
    }
  }

  async function generateCuts() {
    if (!uploadedProject || !uploadedVideo || busy) return

    if (selectedDuration < 8) {
      setError('Selecione pelo menos 8 segundos na timeline.')
      return
    }

    setBusy(true)
    setError('')
    setStatus('Preparando análise...')

    try {
      const settings: ProcessingSettings = {
        clips_count: clipsCount,
        clip_duration: clipDuration,
        format,
        mode,
        captions,
        analysis_start: Number(rangeStart.toFixed(3)),
        analysis_end: Number(rangeEnd.toFixed(3)),
        selection_mode: 'visual_timeline',
      }

      await createJob({
        projectId: uploadedProject.id,
        videoId: uploadedVideo.id,
        settings,
      })

      nav(`/projects/${uploadedProject.id}/processing`)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Não foi possível iniciar a análise.')
      setStatus('')
    } finally {
      setBusy(false)
    }
  }

  function chooseNewFile(next: File | null) {
    setFile(next)
    if (!youtubeFallbackActive) setUploadedProject(null)
    setUploadedVideo(null)
    setProgress(0)
    setUploaded(0)
    setStatus('')
    setError('')
    resetTimeline()
  }

  function seekTo(time: number) {
    const safe = clamp(time, 0, timelineDuration || time)
    setPlayhead(safe)
    if (videoRef.current) videoRef.current.currentTime = safe
  }

  function timeFromPointer(clientX: number) {
    const rect = timelineRef.current?.getBoundingClientRect()
    if (!rect || rect.width <= 0) return windowStart
    const ratio = clamp((clientX - rect.left) / rect.width, 0, 1)
    return windowStart + ratio * timelineSpan
  }

  useEffect(() => {
    if (!dragging) return

    function onMove(event: PointerEvent) {
      const time = timeFromPointer(event.clientX)

      if (dragging === 'start') {
        const next = clamp(time, windowStart, Math.max(windowStart, rangeEnd - 1))
        setRangeStart(next)
        seekTo(next)
      } else {
        const next = clamp(time, Math.min(windowEnd, rangeStart + 1), windowEnd)
        setRangeEnd(next)
        seekTo(next)
      }
    }

    function onUp() {
      setDragging(null)
    }

    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)

    return () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
    }
  }, [dragging, rangeEnd, rangeStart, timelineSpan, windowEnd, windowStart])

  async function zoomIntoSelection() {
    if (selectedDuration <= 0) return
    const padding = Math.max(2, selectedDuration * 0.12)
    const start = Math.max(0, rangeStart - padding)
    const end = Math.min(timelineDuration, rangeEnd + padding)

    if (source === 'upload' && previewUrl) {
      await generateLocalStoryboard(previewUrl, start, end, 18)
      return
    }

    if (!uploadedVideo) return
    await loadStoryboard(uploadedVideo.id, start, end)
  }

  async function showFullTimeline() {
    if (timelineDuration <= 0) return

    if (source === 'upload' && previewUrl) {
      await generateLocalStoryboard(previewUrl, 0, timelineDuration, 14)
      return
    }

    if (!uploadedVideo) return
    await loadStoryboard(uploadedVideo.id, 0, timelineDuration)
  }

  function useFullVideo() {
    setRangeStart(0)
    setRangeEnd(timelineDuration)
    seekTo(0)
  }

  function playSelection() {
    if (!videoRef.current) return
    videoRef.current.currentTime = rangeStart
    setPlayhead(rangeStart)
    void videoRef.current.play()
  }

  function setStartFromPlayhead() {
    const next = clamp(playhead, 0, Math.max(0, rangeEnd - 1))
    setRangeStart(next)
  }

  function setEndFromPlayhead() {
    const next = clamp(playhead, Math.min(timelineDuration, rangeStart + 1), timelineDuration)
    setRangeEnd(next)
  }

  return (
    <div className="page project-builder-page">
      <span className="muted">Novo projeto</span>
      <h1>Escolha o vídeo, marque o trecho e deixe a IA encontrar os melhores momentos</h1>

      <section className="panel">
        <h2>1. Escolha a origem do vídeo</h2>

        <div className="source-tabs">
          <button
            type="button"
            className={source === 'youtube' ? 'btn-primary' : 'btn-soft'}
            onClick={() => {
              setSource('youtube')
              setError('')
            }}
          >
            <Youtube size={19}/> Link do YouTube
          </button>

          <button
            type="button"
            className={source === 'upload' ? 'btn-primary' : 'btn-soft'}
            onClick={() => {
              setSource('upload')
              setError('')
              setYoutubeMessage('')
            }}
          >
            <UploadCloud size={19}/> Enviar arquivo
          </button>
        </div>

        {source === 'youtube' && (
          <div>
            {!uploadedVideo && (
              <>
                <div className="youtube-line">
                  <div className="youtube-input-wrap">
                    <Link2 size={19}/>
                    <input
                      type="url"
                      value={youtubeUrl}
                      disabled={busy}
                      onChange={e => {
                        setYoutubeUrl(e.target.value)
                        setYoutubeMessage('')
                        setYoutubeInfo(null)
                        setYoutubeFallbackActive(false)
                        setUploadedProject(null)
                        setUploadedVideo(null)
                        resetTimeline()
                        setStatus('')
                        setError('')
                      }}
                      placeholder="https://youtube.com/watch?v=..."
                    />
                  </div>

                  <button
                    type="button"
                    className="btn-primary"
                    disabled={busy || !youtubeUrl.trim()}
                    onClick={loadYoutubePreview}
                  >
                    {busy ? 'Buscando...' : 'Buscar vídeo'}
                  </button>
                </div>

                {youtubeInfo && (
                  <div className="upload-preview-card" style={{ marginTop: 16 }}>
                    <div className="upload-preview-head">
                      <div>
                        <strong>{youtubeInfo.title}</strong>
                        <span>
                          {youtubeInfo.channel || 'YouTube'}
                          {youtubeInfo.duration ? ` • ${formatTime(youtubeInfo.duration)}` : ''}
                        </span>
                      </div>
                    </div>

                    {youtubeInfo.youtube_id ? (
                      <iframe
                        title="Prévia do YouTube"
                        src={`https://www.youtube.com/embed/${youtubeInfo.youtube_id}`}
                        style={{ width: '100%', aspectRatio: '16 / 9', border: 0, borderRadius: 12 }}
                        allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                        allowFullScreen
                      />
                    ) : youtubeInfo.thumbnail ? (
                      <img
                        src={youtubeInfo.thumbnail}
                        alt={youtubeInfo.title}
                        style={{ width: '100%', borderRadius: 12, display: 'block' }}
                      />
                    ) : null}

                    <button
                      type="button"
                      className="btn-primary wide"
                      disabled={busy}
                      onClick={importYoutube}
                      style={{ marginTop: 16 }}
                    >
                      {busy ? 'Importando vídeo...' : 'Usar este vídeo'}
                    </button>
                  </div>
                )}
              </>
            )}

            {uploadedVideo && youtubeInfo && (
              <div className="uploaded-ok compact-ok">
                <CheckCircle2 size={22}/>
                <div>
                  <strong>Vídeo do YouTube importado</strong>
                  <span>{youtubeInfo.title}</span>
                </div>
              </div>
            )}

            {youtubeImporting && (
              <div className="real-upload" style={{ marginTop: 16 }}>
                <div className="upload-meta">
                  <span>{status || 'Preparando vídeo do YouTube...'}</span>
                  <strong>{youtubeProgress}%</strong>
                </div>
                <div className="big-progress">
                  <div style={{ width: `${youtubeProgress}%` }}/>
                </div>
                <small>O CortaAI continua preparando o vídeo mesmo quando o arquivo é longo.</small>
              </div>
            )}

            {youtubeMessage && <div className="queue-note">{youtubeMessage}</div>}

            {youtubeFallbackActive && (
              <div style={{ marginTop: 12, display: 'grid', gap: 10 }}>
                <button
                  type="button"
                  className="btn-soft wide"
                  disabled={busy}
                  onClick={importYoutube}
                >
                  Tentar novamente
                </button>

                <button
                  type="button"
                  className="btn-primary wide"
                  disabled={busy}
                  onClick={() => {
                    setSource('upload')
                    setError('')
                    setStatus('')
                  }}
                >
                  Continuar com arquivo deste vídeo
                </button>
              </div>
            )}

            {busy && status && !youtubeImporting && <div className="queue-note">{status}</div>}
          </div>
        )}

        {source === 'upload' && (
          <>
            {!uploadedVideo && (
              <>
                <label className="dropzone">
                  <UploadCloud size={38}/>
                  <strong>{file ? file.name : 'Arraste ou escolha um vídeo'}</strong>
                  <span>{file ? formatBytes(file.size) : 'MP4, MOV, WEBM ou MKV — vídeos grandes suportados'}</span>
                  <input
                    type="file"
                    accept="video/mp4,video/quicktime,video/webm,video/x-matroska,.mkv"
                    onChange={e => chooseNewFile(e.target.files?.[0] || null)}
                  />
                </label>

                {file && previewUrl && (
                  <div className="upload-preview-card">
                    <div className="upload-preview-head">
                      <div>
                        <strong>Confira o vídeo antes de enviar</strong>
                        <span>{file.name} • {formatBytes(file.size)}</span>
                      </div>
                    </div>
                    <video
                      controls
                      preload="metadata"
                      src={previewUrl}
                      onLoadedMetadata={e => {
                        const duration = e.currentTarget.duration || 0
                        setFileDuration(duration)
                        if (duration > 0) {
                          setTimelineDuration(duration)
                          setRangeStart(0)
                          setRangeEnd(duration)
                          setWindowStart(0)
                          setWindowEnd(duration)
                          setTimelineVideoUrl(previewUrl)
                        }
                      }}
                    />
                    <small className="muted" style={{ display: 'block', marginTop: 10 }}>
                      A timeline aparece antes do envio terminar para você já escolher o trecho que deseja analisar.
                    </small>
                  </div>
                )}

                {busy && file && (
                  <div className="real-upload">
                    <div className="upload-meta">
                      <span>{status || 'Enviando...'}</span>
                      <strong>{progress}%</strong>
                    </div>
                    <div className="big-progress"><div style={{ width: `${progress}%` }}/></div>
                    <small>{formatBytes(uploaded)} / {formatBytes(file.size)}</small>
                  </div>
                )}

                <button
                  className="btn-primary wide"
                  disabled={!file || busy}
                  onClick={uploadFirst}
                  style={{ marginTop: 16 }}
                >
                  {busy ? 'Enviando vídeo...' : 'Enviar vídeo'}
                </button>
              </>
            )}

            {uploadedVideo && file && (
              <div className="uploaded-ok compact-ok">
                <CheckCircle2 size={22}/>
                <div>
                  <strong>Vídeo enviado com sucesso</strong>
                  <span>{file.name}</span>
                </div>
                <button className="btn-soft" type="button" onClick={() => chooseNewFile(null)}>
                  Trocar vídeo
                </button>
              </div>
            )}
          </>
        )}

        {error && <div className="form-error">{error}</div>}
      </section>

      {timelineReady && (
        <section className="panel timeline-panel">
          <div className="timeline-section-head">
            <div>
              <span className="timeline-kicker"><Film size={15}/> SELEÇÃO VISUAL</span>
              <h2>2. Marque diretamente no vídeo o trecho que a IA deve analisar</h2>
              <p className="muted">
                Arraste as duas alças sobre os frames. A IA ignora introduções, intervalos e qualquer parte fora da seleção.
              </p>
            </div>
            <div className="selection-summary">
              <span>Trecho selecionado</span>
              <strong>{formatTime(rangeStart)} → {formatTime(rangeEnd)}</strong>
              <small>{formatTime(selectedDuration)} de conteúdo</small>
            </div>
          </div>

          <div className="timeline-video-shell">
            <video
              ref={videoRef}
              controls
              preload="metadata"
              src={timelineVideoUrl}
              onLoadedMetadata={e => {
                const duration = e.currentTarget.duration || timelineDuration
                if (duration > 0 && timelineDuration <= 0) {
                  setTimelineDuration(duration)
                  setRangeEnd(duration)
                  setWindowEnd(duration)
                }
              }}
              onTimeUpdate={e => {
                const time = e.currentTarget.currentTime || 0
                setPlayhead(time)
                if (!e.currentTarget.paused && rangeEnd > rangeStart && time >= rangeEnd) {
                  e.currentTarget.pause()
                  e.currentTarget.currentTime = rangeEnd
                }
              }}
            />
          </div>

          <div className="timeline-toolbar">
            <div className="timeline-toolbar-group">
              <button type="button" className="btn-soft" onClick={playSelection}>
                <Play size={16}/> Reproduzir seleção
              </button>
              <button type="button" className="btn-soft" onClick={setStartFromPlayhead}>Início aqui</button>
              <button type="button" className="btn-soft" onClick={setEndFromPlayhead}>Fim aqui</button>
            </div>

            <div className="timeline-toolbar-group">
              <button type="button" className="btn-soft" onClick={zoomIntoSelection} disabled={storyboardBusy}>
                <Maximize2 size={16}/> Ampliar seleção
              </button>
              <button type="button" className="btn-soft" onClick={showFullTimeline} disabled={storyboardBusy}>
                <RotateCcw size={16}/> Vídeo inteiro
              </button>
              <button type="button" className="btn-soft" onClick={useFullVideo}>Selecionar tudo</button>
            </div>
          </div>

          <div className="visual-timeline-wrap">
            <div className="timeline-time-row">
              <span>{formatTime(windowStart)}</span>
              <span>{storyboardBusy ? (storyboard.length ? 'Completando prévias...' : 'Preparando timeline...') : 'Arraste as alças teal'}</span>
              <span>{formatTime(windowEnd)}</span>
            </div>

            <div
              ref={timelineRef}
              className={`visual-timeline ${dragging ? 'is-dragging' : ''}`}
              onPointerDown={event => {
                if ((event.target as HTMLElement).closest('.timeline-handle')) return
                seekTo(timeFromPointer(event.clientX))
              }}
            >
              <div className="timeline-frames" aria-hidden="true">
                {storyboard.length ? storyboard.map((frame, index) => (
                  <img key={`${frame.time}-${index}`} src={frame.image} alt="" draggable={false}/>
                )) : Array.from({ length: 12 }).map((_, index) => (
                  <div className="timeline-frame-placeholder" key={index}/>
                ))}
              </div>

              <div className="timeline-dim timeline-dim-left" style={{ width: `${selectionLeft}%` }}/>
              <div className="timeline-dim timeline-dim-right" style={{ left: `${selectionRight}%` }}/>

              <div className="timeline-selection-box" style={{ left: `${selectionLeft}%`, width: `${selectionWidth}%` }}>
                <button
                  type="button"
                  className="timeline-handle timeline-handle-start"
                  aria-label="Arrastar início"
                  onPointerDown={event => {
                    event.preventDefault()
                    event.stopPropagation()
                    setDragging('start')
                  }}
                ><span/></button>

                <button
                  type="button"
                  className="timeline-handle timeline-handle-end"
                  aria-label="Arrastar fim"
                  onPointerDown={event => {
                    event.preventDefault()
                    event.stopPropagation()
                    setDragging('end')
                  }}
                ><span/></button>
              </div>

              <div className="timeline-playhead" style={{ left: `${playheadLeft}%` }}><span/></div>
            </div>

            <div className="selection-time-cards">
              <div><span>INÍCIO</span><strong>{formatTime(rangeStart)}</strong></div>
              <div><span>DURAÇÃO</span><strong>{formatTime(selectedDuration)}</strong></div>
              <div><span>FIM</span><strong>{formatTime(rangeEnd)}</strong></div>
            </div>
          </div>
        </section>
      )}

      {uploadedVideo && (
        <section className="panel">
          <h2>3. Configure os cortes</h2>
          <p className="muted">
            A IA procura momentos completos dentro da seleção e prioriza cortes fortes, diferentes entre si e com começo, desenvolvimento e conclusão.
          </p>

          <div className="smart-analysis-note">
            <strong>Análise CortaAI</strong>
            <span>Gancho → desenvolvimento → conclusão. O sistema evita repetir o mesmo momento em cortes diferentes.</span>
          </div>

          <div className="credit-model-note">
            <strong>Créditos por resultado</strong>
            <span>Cada corte concluído consome 1 crédito. A quantidade gerada respeita o saldo de créditos disponível.</span>
          </div>

          <div className="form-grid">
            <label>
              Quantidade de cortes
              <select value={clipsCount} onChange={e => setClipsCount(Number(e.target.value))}>
                <option value={1}>1 corte</option>
                <option value={3}>3 cortes</option>
                <option value={5}>5 cortes</option>
                <option value={6}>6 cortes</option>
                <option value={8}>8 cortes</option>
                <option value={10}>10 cortes</option>
                <option value={15}>15 cortes</option>
                <option value={20}>20 cortes</option>
              </select>
            </label>

            <label>
              Duração aproximada
              <select value={clipDuration} onChange={e => setClipDuration(Number(e.target.value))}>
                <option value={15}>15 segundos</option>
                <option value={30}>30 segundos</option>
                <option value={45}>45 segundos</option>
                <option value={60}>60 segundos</option>
                <option value={90}>90 segundos</option>
              </select>
            </label>

            <label>
              Formato
              <select value={format} onChange={e => setFormat(e.target.value)}>
                <option value="9:16">9:16 — TikTok / Reels / Shorts</option>
                <option value="1:1">1:1 — Quadrado</option>
                <option value="16:9">16:9 — YouTube</option>
                <option value="original">Original</option>
              </select>
            </label>

            <label>
              Estilo da análise
              <select value={mode} onChange={e => setMode(e.target.value)}>
                <option value="best">Melhores momentos</option>
                <option value="hooks">Ganchos fortes</option>
                <option value="educational">Educativo / informação</option>
                <option value="funny">Leve / engraçado</option>
              </select>
            </label>
          </div>

          <label className="toggle-row">
            <input type="checkbox" checked={captions} onChange={e => setCaptions(e.target.checked)}/>
            <span>Gerar legendas automáticas</span>
          </label>

          {status && <div className="queue-note">{status}</div>}

          <button
            className="btn-primary wide generate-smart-cuts"
            disabled={busy || selectedDuration < 8}
            onClick={generateCuts}
          >
            {busy
              ? 'Preparando análise...'
              : `Analisar ${formatTime(selectedDuration)} e gerar ${clipsCount} ${clipsCount === 1 ? 'corte' : 'cortes'}`}
          </button>
        </section>
      )}
    </div>
  )
}
