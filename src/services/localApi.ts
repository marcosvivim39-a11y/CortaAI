import { supabase } from '../lib/supabase'
import type { ClipExtraMetadata, EditorState, ScheduleItem } from '../types/project'

// Use the Vite proxy by default so the app works the same from localhost or the PC's LAN IP.
// A custom VITE_CORTAAI_API_URL can still override this for staging/production.
const API_BASE = (import.meta.env.VITE_CORTAAI_API_URL || '/cortaai-api').replace(/\/+$/, '')

const videoPreviewCache = new Map<string, { url: string; expiresAt: number }>()
const videoPreviewInFlight = new Map<string, Promise<string>>()
const clipPreviewCache = new Map<string, { url: string; expiresAt: number }>()
const clipPreviewInFlight = new Map<string, Promise<string>>()
const editorRenderCache = new Map<string, {
  result: { ok: boolean; storage_path: string; filename: string }
  expiresAt: number
}>()
const editorRenderInFlight = new Map<string, Promise<{ ok: boolean; storage_path: string; filename: string }>>()
// Keep an identical export reusable through normal editing sessions/reloads without
// asking the local FFmpeg renderer to produce the exact same MP4 again.
const EDITOR_RENDER_CACHE_TTL_MS = 6 * 60 * 60 * 1000
const EDITOR_RENDER_CACHE_PREFIX = 'cortaai-render-cache:'

async function authToken() {
  const { data } = await supabase.auth.getSession()
  const token = data.session?.access_token
  if (!token) throw new Error('Sessão expirada. Entre novamente.')
  return token
}

async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = await authToken()
  const headers = new Headers(init.headers || {})
  headers.set('Authorization', `Bearer ${token}`)
  if (init.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')

  const response = await fetch(`${API_BASE}${path}`, { ...init, headers })
  const text = await response.text()
  let data: any = null
  if (text) {
    try { data = JSON.parse(text) } catch { data = { detail: text } }
  }
  if (!response.ok) {
    throw new Error(data?.detail || data?.error || `Erro ${response.status} na API local.`)
  }
  return data as T
}

export async function getVideoPreviewUrl(videoId: string) {
  const cached = videoPreviewCache.get(videoId)
  if (cached && cached.expiresAt > Date.now()) return cached.url

  const inFlight = videoPreviewInFlight.get(videoId)
  if (inFlight) return inFlight

  const request = (async () => {
    const data = await api<{ ok: boolean; url: string; expires_in: number }>(
      `/videos/${encodeURIComponent(videoId)}/preview-token`,
      { method: 'POST' },
    )
    const path = data.url.startsWith('/') ? data.url : `/${data.url}`
    const url = `${API_BASE}${path}`
    const lifetimeMs = Math.max(5, Number(data.expires_in || 0) - 15) * 1000

    videoPreviewCache.set(videoId, {
      url,
      expiresAt: Date.now() + lifetimeMs,
    })

    return url
  })()

  videoPreviewInFlight.set(videoId, request)
  try {
    return await request
  } finally {
    videoPreviewInFlight.delete(videoId)
  }
}

export async function getProjectClipMetadata(projectId: string) {
  const data = await api<{ items: ClipExtraMetadata[] }>(`/projects/${encodeURIComponent(projectId)}/clip-metadata`)
  return data.items || []
}

export async function getEditorState(clipId: string) {
  return api<{ state: EditorState | null }>(`/editor/state/${encodeURIComponent(clipId)}`)
}

export async function saveEditorState(clipId: string, state: EditorState) {
  return api<{ ok: boolean }>(`/editor/state/${encodeURIComponent(clipId)}`, {
    method: 'PUT',
    body: JSON.stringify(state),
  })
}

function compactCacheHash(value: string) {
  // Two independent 32-bit accumulators keep the persistent cache key short even
  // when the editor state contains a large avatar data URL.
  let h1 = 0x811c9dc5
  let h2 = 0x9e3779b9
  for (let index = 0; index < value.length; index += 1) {
    const code = value.charCodeAt(index)
    h1 = Math.imul(h1 ^ code, 0x01000193)
    h2 = Math.imul(h2 ^ code, 0x85ebca6b)
  }
  return `${(h1 >>> 0).toString(36)}${(h2 >>> 0).toString(36)}`
}

function normalizeEditorRenderState(state: EditorState) {
  const renderState = { ...state }
  delete renderState.last_export_storage_path

  // Hidden controls do not change the rendered MP4. Normalizing them keeps the
  // cache reusable and avoids sending irrelevant data (including avatar Base64)
  // to the local renderer when that feature is disabled.
  if (!renderState.captions) {
    renderState.captionText = ''
    renderState.captionStyle = 'classic'
    renderState.captionPosition = 'bottom'
    renderState.captionSize = 22
    renderState.captionY = 82
    renderState.captionWidth = 84
  }

  if (!renderState.templateStudioEnabled) {
    renderState.templateSurface = 'glass'
    renderState.templateHeaderX = 50
    renderState.templateHeaderY = 13
    renderState.templateHeaderScale = 1
    renderState.templateAvatar = true
    renderState.templateAvatarDataUrl = ''
    renderState.templateAvatarSize = 1
    renderState.templateProfileName = true
    renderState.templateProfileNameText = 'Seu nome'
    renderState.templateProfileNameSize = 1
    renderState.templateUsername = true
    renderState.templateUsernameText = '@seuusuario'
    renderState.templateUsernameSize = 1
    renderState.templateHeadline = true
    renderState.templateHeadlineText = 'Digite aqui sua headline'
    renderState.templateHeadlineSize = 1
    renderState.templateCta = true
    renderState.templateCtaText = 'Clique em seguir'
    renderState.templateCtaSize = 1
    renderState.templateCtaX = 50
    renderState.templateCtaY = 91
    renderState.templateWatermark = false
    renderState.templateWatermarkText = 'CortaAI'
    renderState.templateWatermarkSize = 1
    renderState.templateWatermarkX = 84
    renderState.templateWatermarkY = 6
  }

  return renderState
}

function editorRenderKey(clipId: string, state: EditorState) {
  const serialized = JSON.stringify(normalizeEditorRenderState(state))
  return `${clipId}:${compactCacheHash(serialized)}`
}

function persistentRenderCacheKey(key: string) {
  return `${EDITOR_RENDER_CACHE_PREFIX}${key}`
}

function prunePersistentRenderCache() {
  try {
    const now = Date.now()
    const staleKeys: string[] = []

    for (let index = 0; index < localStorage.length; index += 1) {
      const key = localStorage.key(index)
      if (!key?.startsWith(EDITOR_RENDER_CACHE_PREFIX)) continue

      const raw = localStorage.getItem(key)
      if (!raw) {
        staleKeys.push(key)
        continue
      }

      try {
        const cached = JSON.parse(raw) as { expiresAt?: number }
        if (!cached.expiresAt || cached.expiresAt <= now) staleKeys.push(key)
      } catch {
        staleKeys.push(key)
      }
    }

    staleKeys.forEach(key => localStorage.removeItem(key))

    for (const [key, cached] of editorRenderCache) {
      if (cached.expiresAt <= now) editorRenderCache.delete(key)
    }
  } catch {
    // Storage pode estar bloqueado pelo navegador; o cache em memória segue válido.
  }
}

function readPersistentRenderCache(key: string) {
  try {
    const storageKey = persistentRenderCacheKey(key)
    // localStorage keeps an identical export reusable after F5/reopening the app.
    // sessionStorage is checked once for caches created by older builds.
    const raw = localStorage.getItem(storageKey) || sessionStorage.getItem(storageKey)
    if (!raw) return null

    const cached = JSON.parse(raw) as {
      result?: { ok?: boolean; storage_path?: string; filename?: string }
      expiresAt?: number
    }

    if (
      !cached.expiresAt ||
      cached.expiresAt <= Date.now() ||
      !cached.result?.storage_path ||
      !cached.result?.filename
    ) {
      localStorage.removeItem(storageKey)
      sessionStorage.removeItem(storageKey)
      return null
    }

    // Migrate a valid cache from the previous per-tab storage without rerendering.
    localStorage.setItem(storageKey, raw)
    sessionStorage.removeItem(storageKey)

    return {
      result: {
        ok: Boolean(cached.result.ok),
        storage_path: cached.result.storage_path,
        filename: cached.result.filename,
      },
      expiresAt: cached.expiresAt,
    }
  } catch {
    return null
  }
}

function writePersistentRenderCache(
  key: string,
  cached: {
    result: { ok: boolean; storage_path: string; filename: string }
    expiresAt: number
  },
) {
  try {
    prunePersistentRenderCache()
    localStorage.setItem(persistentRenderCacheKey(key), JSON.stringify(cached))
  } catch {
    // Se o storage estiver indisponível, o cache em memória continua funcionando.
  }
}

export async function renderEditedClip(clipId: string, state: EditorState) {
  const renderState = normalizeEditorRenderState(state)
  const key = editorRenderKey(clipId, renderState)
  const memoryCached = editorRenderCache.get(key)
  if (memoryCached && memoryCached.expiresAt > Date.now()) return memoryCached.result

  const persistentCached = readPersistentRenderCache(key)
  if (persistentCached) {
    editorRenderCache.set(key, persistentCached)
    return persistentCached.result
  }

  const inFlight = editorRenderInFlight.get(key)
  if (inFlight) return inFlight

  const request = (async () => {
    const result = await api<{ ok: boolean; storage_path: string; filename: string }>(`/editor/render/${encodeURIComponent(clipId)}`, {
      method: 'POST',
      body: JSON.stringify(renderState),
    })

    const cached = {
      result,
      expiresAt: Date.now() + EDITOR_RENDER_CACHE_TTL_MS,
    }
    editorRenderCache.set(key, cached)
    writePersistentRenderCache(key, cached)

    return result
  })()

  editorRenderInFlight.set(key, request)
  try {
    return await request
  } finally {
    editorRenderInFlight.delete(key)
  }
}

export async function getSchedules() {
  const data = await api<{ items: ScheduleItem[] }>('/schedules')
  return data.items || []
}

export async function createSchedule(input: {
  project_id: string
  clip_id: string
  platform: 'tiktok' | 'instagram' | 'youtube'
  scheduled_at: string
  caption: string
}) {
  return api<{ item: ScheduleItem }>('/schedules', {
    method: 'POST',
    body: JSON.stringify(input),
  })
}

export async function deleteSchedule(id: string) {
  return api<{ ok: boolean }>(`/schedules/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

export async function runSchedule(id: string) {
  return api<{ item: ScheduleItem }>(`/schedules/${encodeURIComponent(id)}/run`, { method: 'POST' })
}

export interface DeleteProjectResult {
  ok: boolean
  project_id: string
  deleted: {
    projects: number
    videos: number
    jobs: number
    clips: number
    schedules: number
    editor_states: number
    local_files: number
    storage_files: number
  }
  storage_warnings: string[]
}

export async function deleteProjectCompletely(projectId: string) {
  return api<DeleteProjectResult>(`/projects/${encodeURIComponent(projectId)}`, {
    method: 'DELETE',
  })
}


export interface WorkerStatus {
  online: boolean
  state: 'starting' | 'idle' | 'busy' | 'offline' | string
  busy: boolean
  last_seen_seconds: number | null
}

export async function getWorkerStatus() {
  return api<WorkerStatus>('/worker/status')
}

// ===== CORTAAI_MAINTENANCE_V1 =====

export interface MaintenanceOverview {
  ok: boolean
  generated_at: string

  api: {
    online: boolean
    service: string
  }

  worker: {
    online: boolean
    state: string
    busy: boolean
    last_seen_seconds: number | null
  }

  jobs: {
    total: number
    queued: number
    active: number
    completed: number
    failed: number
  }

  disk: {
    total_gb: number
    used_gb: number
    free_gb: number
    used_percent: number
  }

  recent_errors: Array<{
    id: string
    project_id?: string | null
    status?: string | null
    progress?: number | null
    current_step?: string | null
    error_message?: string | null
    updated_at?: string | null
  }>
}

export async function getMaintenanceOverview() {
  return api<MaintenanceOverview>(
    '/admin/maintenance/overview'
  )
}

// ===== /CORTAAI_MAINTENANCE_V1 =====

export async function getClipPreviewUrl(clipId: string) {
  const cached = clipPreviewCache.get(clipId)
  if (cached && cached.expiresAt > Date.now()) return cached.url

  const inFlight = clipPreviewInFlight.get(clipId)
  if (inFlight) return inFlight

  const request = (async () => {
    const data = await api<{ ok: boolean; url: string; expires_in: number }>(
      `/clips/${encodeURIComponent(clipId)}/preview-token`,
      { method: 'POST' },
    )

    const path = data.url.startsWith('/') ? data.url : `/${data.url}`
    const url = `${API_BASE}${path}`
    const lifetimeMs = Math.max(5, Number(data.expires_in || 0) - 15) * 1000

    clipPreviewCache.set(clipId, {
      url,
      expiresAt: Date.now() + lifetimeMs,
    })

    return url
  })()

  clipPreviewInFlight.set(clipId, request)
  try {
    return await request
  } finally {
    clipPreviewInFlight.delete(clipId)
  }
}