import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { ArrowLeft, Captions, Download, LoaderCircle, RotateCcw, RotateCw, Scissors, Type, Volume2, ZoomIn } from 'lucide-react'
import { getClips, getSignedClipUrl } from '../services/projects'
import { getClipPreviewUrl, getEditorState, renderEditedClip, saveEditorState } from '../services/localApi'
import { createEditorTemplate, deleteEditorTemplate, getEditorTemplates } from '../services/templates'
import { useAuth } from '../contexts/AuthContext'
import type { ClipRow, EditorState, EditorTemplateRow, EditorTemplateSettings } from '../types/project'

type ClipWithUrl = ClipRow & {
  signedUrl?: string
  previewIsOriginal?: boolean
}

type CaptionCue = {
  start: number
  end: number
  text: string
}

function subtitleTimeToSeconds(value: string) {
  const clean = value.trim().replace(',', '.')
  const parts = clean.split(':').map(Number)
  if (parts.length !== 3 || parts.some(Number.isNaN)) return 0
  return parts[0] * 3600 + parts[1] * 60 + parts[2]
}

function parseSrt(text: string): CaptionCue[] {
  const normalized = text.replace(/\r/g, '').trim()
  if (!normalized) return []

  const cues: CaptionCue[] = []
  for (const block of normalized.split(/\n\s*\n/)) {
    const lines = block.split('\n').filter(Boolean)
    const timeIndex = lines.findIndex(line => line.includes('-->'))
    if (timeIndex < 0) continue
    const [startRaw, endRaw] = lines[timeIndex].split('-->').map(part => part.trim().split(/\s+/)[0])
    const start = subtitleTimeToSeconds(startRaw || '')
    const end = subtitleTimeToSeconds(endRaw || '')
    const cueText = lines.slice(timeIndex + 1).join(' ').replace(/<[^>]+>/g, '').trim()
    if (cueText && end > start) cues.push({ start, end, text: cueText })
  }
  return cues
}

function presetCaptionY(position?: EditorState['captionPosition']) {
  if (position === 'top') return 16
  if (position === 'center') return 50
  return 82
}

type BuiltinTemplate = {
  id: string
  name: string
  description: string
  settings: EditorTemplateSettings
}

const builtinTemplates: BuiltinTemplate[] = [
  {
    id: 'social-headline',
    name: 'Perfil em Destaque',
    description: 'Perfil, chamada principal, chamada para ação e marca em um visual social.',
    settings: {
      format: '9:16', zoom: 1, volume: 1, captions: true,
      captionStyle: 'clean', captionPosition: 'custom',
      captionSize: 24, captionY: 76, captionWidth: 88,
      templateStudioEnabled: true, templateSurface: 'white',
      templateHeaderX: 50, templateHeaderY: 13, templateHeaderScale: 1,
      templateAvatar: true, templateAvatarDataUrl: '', templateAvatarSize: 1,
      templateProfileName: true, templateProfileNameSize: 1, templateProfileNameText: 'Seu nome',
      templateUsername: true, templateUsernameText: '@seuusuario', templateUsernameSize: 1,
      templateHeadline: true, templateHeadlineText: 'Digite aqui sua chamada principal', templateHeadlineSize: 1,
      templateCta: true, templateCtaText: 'Clique em seguir', templateCtaSize: 1,
      templateCtaX: 50, templateCtaY: 91,
      templateWatermark: false, templateWatermarkText: 'CortaAI', templateWatermarkSize: 1,
      templateWatermarkX: 84, templateWatermarkY: 6,
    },
  },
  {
    id: 'viral-impact',
    name: 'Impacto Viral',
    description: '9:16, legenda forte e centralizada na área segura.',
    settings: { format: '9:16', zoom: 1, volume: 1, captions: true, captionStyle: 'impact', captionPosition: 'custom', captionSize: 30, captionY: 78, captionWidth: 88 },
  },
  {
    id: 'podcast-clean',
    name: 'Podcast Limpo',
    description: 'Visual limpo para podcast, entrevista e conteúdo falado.',
    settings: { format: '9:16', zoom: 1, volume: 1, captions: true, captionStyle: 'clean', captionPosition: 'custom', captionSize: 24, captionY: 82, captionWidth: 88 },
  },
  {
    id: 'classic-shorts',
    name: 'Shorts Clássico',
    description: 'Legenda branca destacada, pronta para vídeos verticais.',
    settings: { format: '9:16', zoom: 1, volume: 1, captions: true, captionStyle: 'classic', captionPosition: 'bottom', captionSize: 26, captionY: 82, captionWidth: 84 },
  },
  {
    id: 'clean-no-caption',
    name: 'Vídeo Limpo',
    description: 'Sem legenda. Mantém enquadramento e áudio neutros.',
    settings: { format: '9:16', zoom: 1, volume: 1, captions: false, captionStyle: 'clean', captionPosition: 'bottom', captionSize: 24, captionY: 82, captionWidth: 84 },
  },
]

function stateToTemplate(state: EditorState): EditorTemplateSettings {
  return {
    format: state.format,
    zoom: state.zoom,
    volume: state.volume,
    captions: state.captions,
    captionStyle: state.captionStyle || 'classic',
    captionPosition: state.captionPosition || 'bottom',
    captionSize: Number(state.captionSize || 22),
    captionY: Number(state.captionY ?? 82),
    captionWidth: Number(state.captionWidth || 84),
    templateStudioEnabled: Boolean(state.templateStudioEnabled),
    templateSurface: state.templateSurface || 'glass',
    templateHeaderX: Number(state.templateHeaderX ?? 50),
    templateHeaderY: Number(state.templateHeaderY ?? 13),
    templateHeaderScale: Number(state.templateHeaderScale ?? 1),
    templateAvatar: state.templateAvatar ?? true,
    templateAvatarDataUrl: state.templateAvatarDataUrl || '',
    templateAvatarSize: Number(state.templateAvatarSize ?? 1),
    templateProfileName: state.templateProfileName ?? true,
    templateProfileNameText: state.templateProfileNameText || 'Seu nome',
    templateProfileNameSize: Number(state.templateProfileNameSize ?? 1),
    templateUsername: state.templateUsername ?? true,
    templateUsernameText: state.templateUsernameText || '@seuusuario',
    templateUsernameSize: Number(state.templateUsernameSize ?? 1),
    templateHeadline: state.templateHeadline ?? true,
    templateHeadlineText: state.templateHeadlineText || 'Digite aqui sua chamada principal',
    templateHeadlineSize: Number(state.templateHeadlineSize ?? 1),
    templateCta: state.templateCta ?? true,
    templateCtaText: state.templateCtaText || 'Clique em seguir',
    templateCtaSize: Number(state.templateCtaSize ?? 1),
    templateCtaX: Number(state.templateCtaX ?? 50),
    templateCtaY: Number(state.templateCtaY ?? 91),
    templateWatermark: state.templateWatermark ?? false,
    templateWatermarkText: state.templateWatermarkText || 'CortaAI',
    templateWatermarkSize: Number(state.templateWatermarkSize ?? 1),
    templateWatermarkX: Number(state.templateWatermarkX ?? 84),
    templateWatermarkY: Number(state.templateWatermarkY ?? 6),
  }
}

const defaultState: EditorState = {
  start: 0,
  end: 30,
  format: '9:16',
  zoom: 1,
  volume: 1,
  captions: true,
  captionText: '',
  captionStyle: 'classic',
  captionPosition: 'bottom',
  captionSize: 22,
  captionY: 82,
  captionWidth: 84,
  templateStudioEnabled: false,
  templateSurface: 'glass',
  templateHeaderX: 50,
  templateHeaderY: 13,
  templateHeaderScale: 1,
  templateAvatar: true,
  templateAvatarDataUrl: '',
  templateAvatarSize: 1,
  templateProfileName: true,
  templateProfileNameText: 'Seu nome',
  templateProfileNameSize: 1,
  templateUsername: true,
  templateUsernameText: '@seuusuario',
  templateUsernameSize: 1,
  templateHeadline: true,
  templateHeadlineText: 'Digite aqui sua chamada principal',
  templateHeadlineSize: 1,
  templateCta: true,
  templateCtaText: 'Clique em seguir',
  templateCtaSize: 1,
  templateCtaX: 50,
  templateCtaY: 91,
  templateWatermark: false,
  templateWatermarkText: 'CortaAI',
  templateWatermarkSize: 1,
  templateWatermarkX: 84,
  templateWatermarkY: 6,
  text: '',
}

export default function Editor() {
  const { id, clipId } = useParams()
  const nav = useNavigate()
  const { profile } = useAuth()
  const isFreePlan = (profile?.plan || 'free') === 'free' && !['owner','admin'].includes(profile?.role || 'user')
  const videoRef = useRef<HTMLVideoElement | null>(null)
  const studioDragRef = useRef<'header'|'cta'|'watermark'|null>(null)
  const phoneRef = useRef<HTMLDivElement | null>(null)
  const captionDraggingRef = useRef(false)
  const [clip, setClip] = useState<ClipWithUrl | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [tab, setTab] = useState<'templates'|'cut'|'captions'|'text'|'frame'|'audio'>('cut')
  const [state, setState] = useState<EditorState>(defaultState)
  const [history, setHistory] = useState<EditorState[]>([])
  const [future, setFuture] = useState<EditorState[]>([])
  const [saveStatus, setSaveStatus] = useState<'idle'|'saving'|'saved'>('idle')
  const [rendering, setRendering] = useState(false)
  const [renderProgress, setRenderProgress] = useState(0)
  const [captionCues, setCaptionCues] = useState<CaptionCue[]>([])
  const [previewTime, setPreviewTime] = useState(0)
  const [previewPreparing, setPreviewPreparing] = useState(false)
  const [templates, setTemplates] = useState<EditorTemplateRow[]>([])
  const [templatesLoading, setTemplatesLoading] = useState(false)
  const [templateName, setTemplateName] = useState('')
  const [templateMessage, setTemplateMessage] = useState('')
  const [templateViewMode, setTemplateViewMode] = useState<'split'|'edit'|'result'>('split')
  const storageKey = useMemo(() => `cortaai-editor:${clipId || ''}`, [clipId])

  useEffect(() => {
    if (!id || !clipId) return
    let stopped = false

    ;(async () => {
      try {
        const rows = await getClips(id)
        const found = rows.find(x => x.id === clipId)
        if (!found) throw new Error('Corte não encontrado.')

        const fallbackSignedUrl = found.storage_path ? await getSignedClipUrl(found.storage_path) : undefined

        let signedUrl = fallbackSignedUrl
        let previewIsOriginal = false
        setPreviewPreparing(true)
        try {
          signedUrl = await getClipPreviewUrl(found.id)
          previewIsOriginal = false
        } catch {
          signedUrl = fallbackSignedUrl
          previewIsOriginal = false
        } finally {
          if (!stopped) setPreviewPreparing(false)
        }

        let cues: CaptionCue[] = []
        if (found.subtitle_path) {
          try {
            const subtitleUrl = await getSignedClipUrl(found.subtitle_path)
            const subtitleResponse = await fetch(subtitleUrl)
            if (subtitleResponse.ok) cues = parseSrt(await subtitleResponse.text())
          } catch {
            // A legenda fixa continua funcionando mesmo se a transcrição não carregar.
          }
        }

        const clipDuration = Math.max(1, Number(found.duration_seconds || 30))
        let initial: EditorState = { ...defaultState, end: clipDuration, format: found.format || '9:16' }

        try {
          const remote = await getEditorState(clipId)
          if (remote.state) initial = { ...initial, ...remote.state }
        } catch {
          const cached = localStorage.getItem(storageKey)
          if (cached) {
            try { initial = { ...initial, ...JSON.parse(cached) } } catch { /* ignore */ }
          }
        }

        if (!stopped) {
          setClip({ ...found, signedUrl, previewIsOriginal })
          setCaptionCues(cues)
          setPreviewTime(initial.start)
          setState(initial)
        }
      } catch (e) {
        if (!stopped) setError(e instanceof Error ? e.message : 'Falha ao abrir o editor.')
      } finally {
        if (!stopped) setLoading(false)
      }
    })()

    return () => { stopped = true }
  }, [id, clipId, storageKey])

  useEffect(() => {
    if (!clip || !clipId) return

    setSaveStatus('saving')
    const timer = window.setTimeout(async () => {
      localStorage.setItem(storageKey, JSON.stringify(state))
      try { await saveEditorState(clipId, state) } catch { /* mantém cópia local */ }
      setSaveStatus('saved')
      window.setTimeout(() => setSaveStatus('idle'), 1100)
    }, 500)

    return () => window.clearTimeout(timer)
  }, [state, clip, clipId, storageKey])

  useEffect(() => {
    if (tab !== 'templates') return
    refreshTemplates()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab])

  function change(patch: Partial<EditorState>) {
    setHistory(h => [...h.slice(-39), state])
    setFuture([])
    setState(s => ({ ...s, ...patch }))
  }

  function undo() {
    const previous = history[history.length - 1]
    if (!previous) return
    setFuture(f => [state, ...f])
    setHistory(h => h.slice(0, -1))
    setState(previous)
  }

  function redo() {
    const next = future[0]
    if (!next) return
    setHistory(h => [...h, state])
    setFuture(f => f.slice(1))
    setState(next)
  }

  async function setTemplateAvatarFile(file?: File) {
    if (!file) return
    if (!file.type.startsWith('image/')) {
      setTemplateMessage('Escolha uma imagem válida para o avatar.')
      return
    }
    if (file.size > 8 * 1024 * 1024) {
      setTemplateMessage('A imagem do avatar precisa ter no máximo 8 MB.')
      return
    }

    const objectUrl = URL.createObjectURL(file)
    try {
      const image = new Image()
      await new Promise<void>((resolve, reject) => {
        image.onload = () => resolve()
        image.onerror = () => reject(new Error('Não foi possível ler esta imagem.'))
        image.src = objectUrl
      })

      const size = 320
      const canvas = document.createElement('canvas')
      canvas.width = size
      canvas.height = size
      const ctx = canvas.getContext('2d')
      if (!ctx) throw new Error('Não foi possível preparar a imagem.')

      const side = Math.min(image.naturalWidth, image.naturalHeight)
      const sx = (image.naturalWidth - side) / 2
      const sy = (image.naturalHeight - side) / 2

      ctx.clearRect(0, 0, size, size)
      ctx.save()
      ctx.beginPath()
      ctx.arc(size / 2, size / 2, size / 2, 0, Math.PI * 2)
      ctx.clip()
      ctx.drawImage(image, sx, sy, side, side, 0, 0, size, size)
      ctx.restore()

      const dataUrl = canvas.toDataURL('image/png')
      change({ templateAvatarDataUrl: dataUrl, templateAvatar: true })
      setTemplateMessage('Avatar atualizado.')
    } catch (e) {
      setTemplateMessage(e instanceof Error ? e.message : 'Falha ao preparar avatar.')
    } finally {
      URL.revokeObjectURL(objectUrl)
    }
  }

  function studioPoint(clientX: number, clientY: number) {
    const rect = phoneRef.current?.getBoundingClientRect()
    if (!rect || rect.width <= 0 || rect.height <= 0) return { x: 50, y: 50 }
    return {
      x: Math.max(4, Math.min(96, ((clientX - rect.left) / rect.width) * 100)),
      y: Math.max(4, Math.min(96, ((clientY - rect.top) / rect.height) * 100)),
    }
  }

  function startStudioDrag(kind: 'header'|'cta'|'watermark', event: React.PointerEvent<HTMLDivElement>) {
    event.preventDefault()
    event.stopPropagation()
    event.currentTarget.setPointerCapture(event.pointerId)
    studioDragRef.current = kind
    setHistory(h => [...h.slice(-39), state])
    setFuture([])
    const p = studioPoint(event.clientX, event.clientY)
    if (kind === 'header') setState(s => ({ ...s, templateHeaderX:p.x, templateHeaderY:Math.min(40,p.y) }))
    if (kind === 'cta') setState(s => ({ ...s, templateCtaX:p.x, templateCtaY:Math.max(55,p.y) }))
    if (kind === 'watermark') setState(s => ({ ...s, templateWatermarkX:p.x, templateWatermarkY:p.y }))
  }

  function moveStudioDrag(event: React.PointerEvent<HTMLDivElement>) {
    const kind = studioDragRef.current
    if (!kind) return
    const p = studioPoint(event.clientX, event.clientY)
    if (kind === 'header') setState(s => ({ ...s, templateHeaderX:p.x, templateHeaderY:Math.min(40,p.y) }))
    if (kind === 'cta') setState(s => ({ ...s, templateCtaX:p.x, templateCtaY:Math.max(55,p.y) }))
    if (kind === 'watermark') setState(s => ({ ...s, templateWatermarkX:p.x, templateWatermarkY:p.y }))
  }

  function stopStudioDrag() { studioDragRef.current = null }

  function renderFreeCortaAiWatermark() {
    if (!isFreePlan) return null
    return (
      <div className="cortaai-free-watermark" aria-label="Marca CortaAI obrigatória no plano Grátis">
        <strong>CortaAI</strong>
        <span>Feito com CortaAI</span>
      </div>
    )
  }

  function renderStudioOverlay(interactive: boolean) {
    if (!state.templateStudioEnabled) return null
    const surface = state.templateSurface || 'glass'
    const hx = Math.max(8, Math.min(92, Number(state.templateHeaderX ?? 50)))
    const hy = Math.max(5, Math.min(40, Number(state.templateHeaderY ?? 13)))
    const hs = Math.max(.65, Math.min(1.7, Number(state.templateHeaderScale ?? 1)))
    const cx = Math.max(10, Math.min(90, Number(state.templateCtaX ?? 50)))
    const cy = Math.max(55, Math.min(96, Number(state.templateCtaY ?? 91)))
    const wx = Math.max(4, Math.min(96, Number(state.templateWatermarkX ?? 84)))
    const wy = Math.max(4, Math.min(96, Number(state.templateWatermarkY ?? 6)))
    const headerVisible = Boolean(state.templateAvatar || state.templateProfileName || state.templateUsername || state.templateHeadline)

    return <div className={`template-studio-overlay surface-${surface} ${interactive ? 'is-interactive' : ''}`}>
      {headerVisible && <div
        className="template-studio-header"
        style={{left:`${hx}%`,top:`${hy}%`,transform:`translate(-50%,-50%) scale(${hs})`}}
        onPointerDown={interactive ? e => startStudioDrag('header',e) : undefined}
        onPointerMove={interactive ? moveStudioDrag : undefined}
        onPointerUp={interactive ? stopStudioDrag : undefined}
        onPointerCancel={interactive ? stopStudioDrag : undefined}
      >
        {(state.templateAvatar || state.templateProfileName || state.templateUsername) && <div className="template-profile-row">
          {state.templateAvatar && (
            state.templateAvatarDataUrl
              ? <img
                  className="template-avatar-image"
                  src={state.templateAvatarDataUrl}
                  alt=""
                  style={{transform:`scale(${Math.max(.5,Math.min(2,Number(state.templateAvatarSize??1)))})`}}
                />
              : <span
                  className="template-avatar-placeholder"
                  style={{transform:`scale(${Math.max(.5,Math.min(2,Number(state.templateAvatarSize??1)))})`}}
                />
          )}
          <div className="template-profile-copy">
            {state.templateProfileName && <strong style={{fontSize:`${9*Math.max(.5,Math.min(2,Number(state.templateProfileNameSize??1)))}px`}}>{state.templateProfileNameText || 'Seu nome'}</strong>}
            {state.templateUsername && <span style={{fontSize:`${7*Math.max(.5,Math.min(2,Number(state.templateUsernameSize??1)))}px`}}>{state.templateUsernameText || '@seuusuario'}</span>}
          </div>
        </div>}
        {state.templateHeadline && <div className="template-headline" style={{fontSize:`${11*Math.max(.5,Math.min(2,Number(state.templateHeadlineSize??1)))}px`}}>{state.templateHeadlineText || 'Digite aqui sua chamada principal'}</div>}
      </div>}

      {state.templateCta && <div
        className="template-studio-cta"
        style={{left:`${cx}%`,top:`${cy}%`,fontSize:`${9*Math.max(.5,Math.min(2,Number(state.templateCtaSize??1)))}px`}}
        onPointerDown={interactive ? e => startStudioDrag('cta',e) : undefined}
        onPointerMove={interactive ? moveStudioDrag : undefined}
        onPointerUp={interactive ? stopStudioDrag : undefined}
        onPointerCancel={interactive ? stopStudioDrag : undefined}
      >{state.templateCtaText || 'Clique em seguir'}</div>}

      {state.templateWatermark && <div
        className="template-studio-watermark"
        style={{left:`${wx}%`,top:`${wy}%`,fontSize:`${8*Math.max(.5,Math.min(2,Number(state.templateWatermarkSize??1)))}px`}}
        onPointerDown={interactive ? e => startStudioDrag('watermark',e) : undefined}
        onPointerMove={interactive ? moveStudioDrag : undefined}
        onPointerUp={interactive ? stopStudioDrag : undefined}
        onPointerCancel={interactive ? stopStudioDrag : undefined}
      >{state.templateWatermarkText || 'CortaAI'}</div>}
    </div>
  }

  function seek(value: number) {
    if (!videoRef.current || !clip) return
    const offset = clip.previewIsOriginal ? Number(clip.start_seconds || 0) : 0
    const absolute = offset + value
    videoRef.current.currentTime = absolute
    setPreviewTime(value)
  }

  function handlePreviewLoaded() {
    if (!videoRef.current || !clip) return
    videoRef.current.volume = Math.max(0, Math.min(1, state.volume))
    seek(state.start)
  }

  function handlePreviewTime() {
    if (!videoRef.current || !clip) return
    const offset = clip.previewIsOriginal ? Number(clip.start_seconds || 0) : 0
    const relative = videoRef.current.currentTime - offset

    if (relative < state.start - 0.15) {
      seek(state.start)
      return
    }

    if (relative >= state.end) {
      videoRef.current.pause()
      seek(state.start)
      return
    }

    setPreviewTime(Math.max(0, relative))
  }

  function captionYFromPointer(clientY: number) {
    const rect = phoneRef.current?.getBoundingClientRect()
    if (!rect || rect.height <= 0) return Number(state.captionY ?? presetCaptionY(state.captionPosition))
    return Math.max(6, Math.min(94, ((clientY - rect.top) / rect.height) * 100))
  }

  function startCaptionDrag(event: React.PointerEvent<HTMLDivElement>) {
    if (tab !== 'captions') return
    event.preventDefault()
    event.currentTarget.setPointerCapture(event.pointerId)
    captionDraggingRef.current = true
    setHistory(h => [...h.slice(-39), state])
    setFuture([])
    setState(s => ({ ...s, captionPosition: 'custom', captionY: captionYFromPointer(event.clientY) }))
  }

  function moveCaptionDrag(event: React.PointerEvent<HTMLDivElement>) {
    if (!captionDraggingRef.current) return
    setState(s => ({ ...s, captionPosition: 'custom', captionY: captionYFromPointer(event.clientY) }))
  }

  function stopCaptionDrag() {
    captionDraggingRef.current = false
  }

  const activeCaptionCue = captionCues.find(
    cue => previewTime >= cue.start && previewTime < cue.end,
  )
  const liveCaptionText = state.captionText.trim() || activeCaptionCue?.text || ''
  const liveCaptionY = state.captionPosition === 'custom'
    ? Math.max(6, Math.min(94, Number(state.captionY ?? 82)))
    : presetCaptionY(state.captionPosition)
  const liveCaptionWidth = Math.max(50, Math.min(94, Number(state.captionWidth || 84)))

  async function refreshTemplates() {
    setTemplatesLoading(true)
    setTemplateMessage('')
    try {
      setTemplates(await getEditorTemplates())
    } catch (e) {
      setTemplateMessage(e instanceof Error ? e.message : 'Não foi possível carregar seus modelos.')
    } finally {
      setTemplatesLoading(false)
    }
  }

  function applyTemplate(settings: EditorTemplateSettings) {
    change({
      format: settings.format || state.format,
      zoom: Number(settings.zoom ?? 1),
      volume: Number(settings.volume ?? 1),
      captions: Boolean(settings.captions),
      captionStyle: settings.captionStyle || 'classic',
      captionPosition: settings.captionPosition || 'bottom',
      captionSize: Number(settings.captionSize || 22),
      captionY: Number(settings.captionY ?? 82),
      captionWidth: Number(settings.captionWidth || 84),
      templateStudioEnabled: Boolean(settings.templateStudioEnabled),
      templateSurface: settings.templateSurface || 'glass',
      templateHeaderX: Number(settings.templateHeaderX ?? 50),
      templateHeaderY: Number(settings.templateHeaderY ?? 13),
      templateHeaderScale: Number(settings.templateHeaderScale ?? 1),
      templateAvatar: settings.templateAvatar ?? true,
      templateAvatarDataUrl: settings.templateAvatarDataUrl || '',
      templateAvatarSize: Number(settings.templateAvatarSize ?? 1),
      templateProfileName: settings.templateProfileName ?? true,
      templateProfileNameText: settings.templateProfileNameText || 'Seu nome',
      templateProfileNameSize: Number(settings.templateProfileNameSize ?? 1),
      templateUsername: settings.templateUsername ?? true,
      templateUsernameText: settings.templateUsernameText || '@seuusuario',
      templateUsernameSize: Number(settings.templateUsernameSize ?? 1),
      templateHeadline: settings.templateHeadline ?? true,
      templateHeadlineText: settings.templateHeadlineText || 'Digite aqui sua chamada principal',
      templateHeadlineSize: Number(settings.templateHeadlineSize ?? 1),
      templateCta: settings.templateCta ?? true,
      templateCtaText: settings.templateCtaText || 'Clique em seguir',
      templateCtaSize: Number(settings.templateCtaSize ?? 1),
      templateCtaX: Number(settings.templateCtaX ?? 50),
      templateCtaY: Number(settings.templateCtaY ?? 91),
      templateWatermark: settings.templateWatermark ?? false,
      templateWatermarkText: settings.templateWatermarkText || 'CortaAI',
      templateWatermarkSize: Number(settings.templateWatermarkSize ?? 1),
      templateWatermarkX: Number(settings.templateWatermarkX ?? 84),
      templateWatermarkY: Number(settings.templateWatermarkY ?? 6),
    })
    if (videoRef.current) videoRef.current.volume = Math.max(0, Math.min(1, Number(settings.volume ?? 1)))
    setTemplateMessage('Modelo aplicado. O conteúdo e os pontos de corte foram preservados.')
  }

  async function saveCurrentTemplate() {
    const name = templateName.trim()
    if (!name) {
      setTemplateMessage('Digite um nome para salvar seu modelo.')
      return
    }
    setTemplatesLoading(true)
    setTemplateMessage('')
    try {
      const created = await createEditorTemplate(name, stateToTemplate(state))
      setTemplates(items => [created, ...items])
      setTemplateName('')
      setTemplateMessage(`Modelo "${created.name}" salvo no seu perfil.`)
    } catch (e) {
      setTemplateMessage(e instanceof Error ? e.message : 'Não foi possível salvar o modelo.')
    } finally {
      setTemplatesLoading(false)
    }
  }

  async function removeTemplate(template: EditorTemplateRow) {
    if (!window.confirm(`Excluir o modelo "${template.name}"?`)) return
    setTemplatesLoading(true)
    setTemplateMessage('')
    try {
      await deleteEditorTemplate(template.id)
      setTemplates(items => items.filter(item => item.id !== template.id))
      setTemplateMessage('Modelo excluído.')
    } catch (e) {
      setTemplateMessage(e instanceof Error ? e.message : 'Não foi possível excluir o modelo.')
    } finally {
      setTemplatesLoading(false)
    }
  }

  useEffect(() => {
    if (!rendering) {
      setRenderProgress(0)
      return
    }

    setRenderProgress(1)

    const timer = window.setInterval(() => {
      setRenderProgress(current => {
        if (current >= 95) return 95
        if (current < 30) return current + 5
        if (current < 70) return current + 3
        return current + 1
      })
    }, 650)

    return () => window.clearInterval(timer)
  }, [rendering])

  async function exportEdited() {
    if (!clipId) return
    setRendering(true)
    setError('')

    try {
      const result = await renderEditedClip(clipId, state)
      const url = await getSignedClipUrl(result.storage_path)

      setState(s => ({
        ...s,
        last_export_storage_path: result.storage_path,
      }))

      const response = await fetch(url)

      if (!response.ok) {
        throw new Error('Não foi possível baixar o vídeo gerado.')
      }

      const blob = await response.blob()
      const objectUrl = URL.createObjectURL(blob)

      const a = document.createElement('a')
      a.href = objectUrl
      a.download = result.filename || `cortaai_${clipId}.mp4`
      document.body.appendChild(a)
      a.click()
      a.remove()

      setTimeout(() => URL.revokeObjectURL(objectUrl), 3000)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Não foi possível baixar o corte.')
    } finally {
      setRendering(false)
    }
  }

  if (loading) return <div className="page"><p>Abrindo o editor do CortaAI...</p></div>

  return (
    <div className="page editor-page">
      <div className="editor-header">
        <button className="btn-soft" onClick={() => nav(`/projects/${id}/results`)}>
          <ArrowLeft size={17}/> Resultados
        </button>

        <div>
          <strong>Editor do CortaAI</strong>
          <span className="muted editor-saved">
            {saveStatus === 'saving' ? 'Salvando...' : saveStatus === 'saved' ? 'Salvo ✓' : 'Salvamento automático ativo'}
          </span>
        </div>

        <div className="editor-actions">
          <button className="icon-btn" onClick={undo} disabled={!history.length} title="Desfazer"><RotateCcw size={18}/></button>
          <button className="icon-btn" onClick={redo} disabled={!future.length} title="Refazer"><RotateCw size={18}/></button>
          <button className="btn-primary" onClick={exportEdited} disabled={rendering}>
            {rendering ? <LoaderCircle className="spin" size={17}/> : <Download size={17}/>}
            {rendering ? `Gerando vídeo ${renderProgress}%` : 'Baixar vídeo editado'}
          </button>
        </div>
      </div>

      {error && <div className="form-error">{error}</div>}

      {clip && <>
        <div className="editor-shell">
          <aside className="editor-tools">
            <button className={tab === 'templates' ? 'active' : ''} onClick={() => setTab('templates')}>
              <span className="template-tool-icon" aria-hidden="true">▦</span>Modelos
            </button>
            <button className={tab === 'cut' ? 'active' : ''} onClick={() => setTab('cut')}><Scissors size={19}/>Cortar</button>
            <button className={tab === 'captions' ? 'active' : ''} onClick={() => setTab('captions')}><Captions size={19}/>Legendas</button>
            <button className={tab === 'text' ? 'active' : ''} onClick={() => setTab('text')}><Type size={19}/>Texto</button>
            <button className={tab === 'frame' ? 'active' : ''} onClick={() => setTab('frame')}><ZoomIn size={19}/>Enquadrar</button>
            <button className={tab === 'audio' ? 'active' : ''} onClick={() => setTab('audio')}><Volume2 size={19}/>Áudio</button>
          </aside>

          <main className={`editor-stage ${tab === 'templates' ? 'template-studio-stage' : ''}`}>
            {tab === 'templates' ? (
              <div className={`template-dual-preview template-studio-v2 mode-${templateViewMode}`}>
                <section className="template-live-pane edit-pane">
                  <div className="template-live-pane-head"><strong>EDIÇÃO</strong><span>Arraste os elementos</span></div>
                  <div ref={phoneRef} className={`editor-phone template-live-phone format-${state.format.replace(':', 'x')}`}>
                    {clip.signedUrl ? <video
                      ref={videoRef}
                      className="cortaai-preview-player"
                      controls
                      preload="auto"
                      playsInline
                      src={clip.signedUrl}
                      style={{transform:`scale(${state.zoom})`}}
                      onLoadedMetadata={handlePreviewLoaded}
                      onTimeUpdate={handlePreviewTime}
                      onSeeking={handlePreviewTime}
                      onVolumeChange={e => {e.currentTarget.volume=state.volume}}
                    /> : <div className="muted">{previewPreparing ? 'Preparando prévia...' : 'Prévia indisponível'}</div>}
                    {state.text && <div className="editor-overlay-text">{state.text}</div>}
                    {state.captions && liveCaptionText && <div
                      className={`editor-caption caption-live caption-style-${state.captionStyle || 'classic'}`}
                      style={{top:`${liveCaptionY}%`,bottom:'auto',left:'50%',right:'auto',width:`${liveCaptionWidth}%`,maxWidth:`${liveCaptionWidth}%`,fontSize:`${Math.max(16,Math.min(42,Number(state.captionSize||22)))}px`,transform:'translate(-50%, -50%)'}}
                    >{liveCaptionText}</div>}
                    {renderStudioOverlay(true)}
                    {renderFreeCortaAiWatermark()}
                    <span className="template-edit-guide">EDIÇÃO</span>
                  </div>
                </section>
              </div>
            ) : (
              <div ref={phoneRef} className={`editor-phone format-${state.format.replace(':', 'x')}`}>
                {clip.signedUrl ? <video
                  ref={videoRef}
                  className="cortaai-preview-player"
                  controls
                  preload="auto"
                  playsInline
                  src={clip.signedUrl}
                  style={{ transform: `scale(${state.zoom})` }}
                  onLoadedMetadata={handlePreviewLoaded}
                  onTimeUpdate={handlePreviewTime}
                  onSeeking={handlePreviewTime}
                  onVolumeChange={e => { e.currentTarget.volume = state.volume }}
                /> : <div className="muted">{previewPreparing ? 'Preparando prévia limpa...' : 'Prévia indisponível'}</div>}
                {state.text && <div className="editor-overlay-text">{state.text}</div>}
                {state.captions && liveCaptionText && <div
                  className={`editor-caption caption-live caption-style-${state.captionStyle || 'classic'} ${tab === 'captions' ? 'is-editing' : ''}`}
                  style={{top:`${liveCaptionY}%`,bottom:'auto',left:'50%',right:'auto',width:`${liveCaptionWidth}%`,maxWidth:`${liveCaptionWidth}%`,fontSize:`${Math.max(16,Math.min(42,Number(state.captionSize||22)))}px`,transform:'translate(-50%, -50%)'}}
                  onPointerDown={startCaptionDrag} onPointerMove={moveCaptionDrag}
                  onPointerUp={stopCaptionDrag} onPointerCancel={stopCaptionDrag}
                  title={tab === 'captions' ? 'Arraste para mover a legenda' : undefined}
                >{liveCaptionText}</div>}
                {tab === 'captions' && state.captions && <div className="caption-live-badge">AO VIVO</div>}
                {renderFreeCortaAiWatermark()}
              </div>
            )}
          </main>

          <aside className={`editor-properties ${tab === 'templates' ? 'template-studio-properties' : ''}`}>
            {tab === 'templates' && <>
              <div className="template-panel-title">
                <h3>Editor de modelos</h3>
                <p className="muted">Edite de um lado e confira o resultado limpo do outro.</p>
              </div>

              <div className="template-view-switcher">
                <button type="button" className={templateViewMode==='split'?'active':''} onClick={()=>setTemplateViewMode('split')}>Lado a lado</button>
                <button type="button" className={templateViewMode==='edit'?'active':''} onClick={()=>setTemplateViewMode('edit')}>Só edição</button>
                <button type="button" className={templateViewMode==='result'?'active':''} onClick={()=>setTemplateViewMode('result')}>Só resultado</button>
              </div>

              <label className="template-toggle-row"><span><strong>Camada do modelo</strong><small>Cabeçalho, chamada para ação e marca.</small></span><input type="checkbox" checked={Boolean(state.templateStudioEnabled)} onChange={e=>change({templateStudioEnabled:e.target.checked})}/></label>

              <label>Fundo do cabeçalho</label>
              <select value={state.templateSurface||'glass'} onChange={e=>change({templateSurface:e.target.value as EditorState['templateSurface']})}>
                <option value="white">Branco</option><option value="black">Preto</option><option value="glass">Vidro</option><option value="transparent">Transparente</option>
              </select>

              <label>Tamanho do cabeçalho <strong>{Math.round(Number(state.templateHeaderScale??1)*100)}%</strong></label>
              <input type="range" min=".65" max="1.7" step=".05" value={Number(state.templateHeaderScale??1)} onChange={e=>change({templateHeaderScale:Number(e.target.value)})}/>

              <div className="template-section-label">Cabeçalho</div>

              <div className="template-control-card">
                <label className="template-toggle-row"><span><strong>Avatar</strong><small>Foto do perfil no modelo.</small></span><input type="checkbox" checked={state.templateAvatar??true} onChange={e=>change({templateAvatar:e.target.checked})}/></label>
                <label className="template-file-button">
                  {state.templateAvatarDataUrl ? 'Trocar foto do avatar' : 'Adicionar foto do avatar'}
                  <input type="file" accept="image/*" onChange={e=>{void setTemplateAvatarFile(e.target.files?.[0]);e.currentTarget.value=''}}/>
                </label>
                {state.templateAvatarDataUrl && <button type="button" className="template-remove-media" onClick={()=>change({templateAvatarDataUrl:''})}>Remover foto</button>}
                <label>Tamanho do avatar <strong>{Math.round(Number(state.templateAvatarSize??1)*100)}%</strong></label>
                <input type="range" min=".5" max="2" step=".05" value={Number(state.templateAvatarSize??1)} onChange={e=>change({templateAvatarSize:Number(e.target.value)})}/>
              </div>

              <div className="template-control-card">
                <label className="template-toggle-row"><span><strong>Nome do perfil</strong></span><input type="checkbox" checked={state.templateProfileName??true} onChange={e=>change({templateProfileName:e.target.checked})}/></label>
                <input value={state.templateProfileNameText||''} placeholder="Nome do perfil" onChange={e=>change({templateProfileNameText:e.target.value})}/>
                <label>Tamanho do nome <strong>{Math.round(Number(state.templateProfileNameSize??1)*100)}%</strong></label>
                <input type="range" min=".5" max="2" step=".05" value={Number(state.templateProfileNameSize??1)} onChange={e=>change({templateProfileNameSize:Number(e.target.value)})}/>
              </div>

              <div className="template-control-card">
                <label className="template-toggle-row"><span><strong>@usuário</strong></span><input type="checkbox" checked={state.templateUsername??true} onChange={e=>change({templateUsername:e.target.checked})}/></label>
                <input value={state.templateUsernameText||''} placeholder="@seuusuario" onChange={e=>change({templateUsernameText:e.target.value})}/>
                <label>Tamanho do @usuário <strong>{Math.round(Number(state.templateUsernameSize??1)*100)}%</strong></label>
                <input type="range" min=".5" max="2" step=".05" value={Number(state.templateUsernameSize??1)} onChange={e=>change({templateUsernameSize:Number(e.target.value)})}/>
              </div>

              <div className="template-control-card">
                <label className="template-toggle-row"><span><strong>Chamada principal</strong></span><input type="checkbox" checked={state.templateHeadline??true} onChange={e=>change({templateHeadline:e.target.checked})}/></label>
                <textarea rows={3} value={state.templateHeadlineText||''} placeholder="Digite aqui sua chamada principal" onChange={e=>change({templateHeadlineText:e.target.value})}/>
                <label>Tamanho da chamada <strong>{Math.round(Number(state.templateHeadlineSize??1)*100)}%</strong></label>
                <input type="range" min=".5" max="2" step=".05" value={Number(state.templateHeadlineSize??1)} onChange={e=>change({templateHeadlineSize:Number(e.target.value)})}/>
              </div>

              <small className="template-hint">O painel rola sozinho. A prévia continua visível enquanto você ajusta. Arraste o cabeçalho, a chamada para ação e a marca na tela de edição.</small>

              <div className="template-section-label">Chamada para ação</div>
              <div className="template-control-card">
                <label className="template-toggle-row"><span><strong>Mostrar chamada para ação</strong></span><input type="checkbox" checked={state.templateCta??true} onChange={e=>change({templateCta:e.target.checked})}/></label>
                <input value={state.templateCtaText||''} placeholder="Clique em seguir" onChange={e=>change({templateCtaText:e.target.value})}/>
                <label>Tamanho da chamada <strong>{Math.round(Number(state.templateCtaSize??1)*100)}%</strong></label>
                <input type="range" min=".5" max="2" step=".05" value={Number(state.templateCtaSize??1)} onChange={e=>change({templateCtaSize:Number(e.target.value)})}/>
              </div>

              {isFreePlan && (
                <>
                  <div className="template-section-label">Marca CortaAI</div>
                  <div className="template-control-card free-watermark-lock">
                    <div className="free-watermark-lock-head">
                      <strong>🔒 Feito com CortaAI</strong>
                      <span>Obrigatória no plano Grátis</span>
                    </div>
                    <p>A marca aparece animada na prévia e no MP4 gerado. No plano Grátis ela não pode ser removida, ocultada, reduzida ou movida para fora da tela.</p>
                  </div>
                </>
              )}

              <div className="template-section-label">Sua marca d'água</div>
              <div className="template-control-card">
                <label className="template-toggle-row"><span><strong>Mostrar marca</strong></span><input type="checkbox" checked={Boolean(state.templateWatermark)} onChange={e=>change({templateWatermark:e.target.checked})}/></label>
                <input value={state.templateWatermarkText||''} placeholder="Sua marca" onChange={e=>change({templateWatermarkText:e.target.value})}/>
                <label>Tamanho da marca <strong>{Math.round(Number(state.templateWatermarkSize??1)*100)}%</strong></label>
                <input type="range" min=".5" max="2" step=".05" value={Number(state.templateWatermarkSize??1)} onChange={e=>change({templateWatermarkSize:Number(e.target.value)})}/>
              </div>

              <div className="template-section-label">Modelos prontos do CortaAI</div>
              <div className="template-grid">
                {builtinTemplates.map(template => (
                  <article key={template.id} className="template-card">
                    <div className={`template-preview template-preview-${template.settings.captionStyle || 'classic'}`}>
                      <span>9:16</span>
                      {template.settings.captions && <strong>LEGENDA</strong>}
                    </div>
                    <div className="template-card-copy">
                      <strong>{template.name}</strong>
                      <span>{template.description}</span>
                    </div>
                    <button type="button" className="btn-soft wide" onClick={() => applyTemplate(template.settings)}>Aplicar</button>
                  </article>
                ))}
              </div>

              <div className="template-section-label">Meu modelo</div>
              <div className="template-save-box">
                <input
                  value={templateName}
                  maxLength={60}
                  placeholder="Ex.: Meu podcast"
                  onChange={e => setTemplateName(e.target.value)}
                  onKeyDown={e => { if (e.key === 'Enter') void saveCurrentTemplate() }}
                />
                <button type="button" className="btn-primary" disabled={templatesLoading} onClick={() => void saveCurrentTemplate()}>
                  Salvar modelo atual
                </button>
                <small>Salva formato, legenda e o editor de modelos. Não copia o texto do vídeo nem o início e o fim do corte.</small>
              </div>

              <div className="template-section-label">Meus modelos salvos</div>
              {templatesLoading && templates.length === 0
                ? <p className="muted">Carregando modelos...</p>
                : templates.length === 0
                  ? <div className="template-empty">Nenhum modelo salvo ainda.</div>
                  : <div className="template-saved-list">
                      {templates.map(template => (
                        <div className="template-saved-row" key={template.id}>
                          <button type="button" className="template-saved-apply" onClick={() => applyTemplate(template.settings)}>
                            <strong>{template.name}</strong>
                            <span>{template.settings.format} / {template.settings.captions ? 'Legenda ativa' : 'Sem legenda'}</span>
                          </button>
                          <button type="button" className="template-delete" aria-label={`Excluir ${template.name}`} title="Excluir modelo" onClick={() => void removeTemplate(template)}>×</button>
                        </div>
                      ))}
                    </div>
              }

              {templateMessage && <div className="template-message">{templateMessage}</div>}
            </>}

            {tab === 'cut' && <>
              <h3>Cortar</h3>
              <label>Início <strong>{state.start.toFixed(1)}s</strong></label>
              <input
                type="range"
                min="0"
                max={Math.max(0.5, state.end - 0.5)}
                step=".1"
                value={state.start}
                onChange={e => {
                  const value = Number(e.target.value)
                  change({ start: value })
                  seek(value)
                }}
              />
              <label>Fim <strong>{state.end.toFixed(1)}s</strong></label>
              <input
                type="range"
                min={state.start + 0.5}
                max={Math.max(state.end, Number(clip.duration_seconds || 30))}
                step=".1"
                value={state.end}
                onChange={e => change({ end: Number(e.target.value) })}
              />
              <p className="muted">Duração: {(state.end - state.start).toFixed(1)}s</p>
            </>}

            {tab === 'captions' && <>
              <h3>Legendas</h3>
              <label className="toggle-row">
                <input type="checkbox" checked={state.captions} onChange={e => change({ captions: e.target.checked })}/>
                <span>Mostrar legendas</span>
              </label>

              <label>Texto</label>
              <textarea
                rows={5}
                value={state.captionText}
                placeholder="Deixe vazio para usar a transcrição automática do corte. Digite aqui para substituir por uma legenda fixa."
                onChange={e => change({ captionText: e.target.value })}
              />

              <label>Estilo</label>
              <div className="caption-style-grid">
                {([
                  ['classic', 'Clássica'],
                  ['clean', 'Limpa'],
                  ['impact', 'Impacto'],
                ] as const).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    className={`caption-style-choice ${state.captionStyle === value ? 'active' : ''}`}
                    onClick={() => change({ captionStyle: value })}
                  >
                    <span className={`caption-style-sample caption-style-${value}`}>Aa</span>
                    {label}
                  </button>
                ))}
              </div>

              <label>Posição</label>
              <select
                value={state.captionPosition || 'bottom'}
                onChange={e => {
                  const position = e.target.value as EditorState['captionPosition']
                  change({
                    captionPosition: position,
                    captionY: position === 'custom'
                      ? Number(state.captionY ?? 82)
                      : presetCaptionY(position),
                  })
                }}
              >
                <option value="bottom">Embaixo</option>
                <option value="center">Centro</option>
                <option value="top">Em cima</option>
                <option value="custom">Personalizada</option>
              </select>

              <label>Posição vertical <strong>{Math.round(liveCaptionY)}%</strong></label>
              <input
                type="range"
                min="6"
                max="94"
                step="1"
                value={liveCaptionY}
                onChange={e => change({ captionPosition: 'custom', captionY: Number(e.target.value) })}
              />

              <label>Tamanho <strong>{Math.round(Number(state.captionSize || 22))}</strong></label>
              <input
                type="range"
                min="16"
                max="42"
                step="1"
                value={Number(state.captionSize || 22)}
                onChange={e => change({ captionSize: Number(e.target.value) })}
              />

              <label>Largura <strong>{Math.round(liveCaptionWidth)}%</strong></label>
              <input
                type="range"
                min="50"
                max="94"
                step="1"
                value={liveCaptionWidth}
                onChange={e => change({ captionWidth: Number(e.target.value) })}
              />

              <div className="caption-live-tip">
                <strong>Prévia ao vivo:</strong> reproduza o vídeo e arraste a legenda diretamente na prévia.
                Se o campo Texto estiver vazio, a transcrição automática acompanha o tempo do corte.
              </div>

              <p className="muted caption-help">
                Tamanho, estilo, largura e posição são salvos no editor e aplicados ao gerar o vídeo.
              </p>
            </>}

            {tab === 'text' && <>
              <h3>Texto</h3>
              <textarea rows={5} value={state.text} placeholder="Digite um texto para o vídeo..." onChange={e => change({ text: e.target.value })}/>
            </>}

            {tab === 'frame' && <>
              <h3>Enquadramento</h3>
              <label>Formato</label>
              <select value={state.format} onChange={e => change({ format: e.target.value })}>
                <option value="9:16">9:16 — Shorts / Reels / TikTok</option>
                <option value="1:1">1:1 — Quadrado</option>
                <option value="16:9">16:9 — YouTube</option>
              </select>
              <label>Ampliação <strong>{state.zoom.toFixed(2)}x</strong></label>
              <input type="range" min="1" max="2" step=".05" value={state.zoom} onChange={e => change({ zoom: Number(e.target.value) })}/>
            </>}

            {tab === 'audio' && <>
              <h3>Áudio</h3>
              <label>Volume <strong>{Math.round(state.volume * 100)}%</strong></label>
              <input
                type="range"
                min="0"
                max="1"
                step=".05"
                value={state.volume}
                onChange={e => {
                  const value = Number(e.target.value)
                  change({ volume: value })
                  if (videoRef.current) videoRef.current.volume = value
                }}
              />
            </>}
          </aside>
        </div>

        <section className="editor-timeline panel">
          <div className="timeline-top">
            <strong>Linha do tempo</strong>
            <span>{state.start.toFixed(1)}s — {state.end.toFixed(1)}s</span>
          </div>
          <div className="timeline-track">
            <div
              className="timeline-selection"
              style={{
                left: `${state.start / Math.max(1, Number(clip.duration_seconds || 30)) * 100}%`,
                width: `${(state.end - state.start) / Math.max(1, Number(clip.duration_seconds || 30)) * 100}%`,
              }}
            />
          </div>
        </section>

        <div className="editor-note">
          As alterações são salvas automaticamente. <strong>Baixar vídeo editado</strong> gera um novo arquivo MP4.
          O agendamento usa a última versão gerada pelo editor quando existir.
        </div>
      </>}
    </div>
  )
}