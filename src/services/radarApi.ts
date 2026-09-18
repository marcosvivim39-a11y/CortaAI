import { supabase } from '../lib/supabase'

const RADAR_API_BASE = (import.meta.env.VITE_CORTAAI_RADAR_API_URL || '/cortaai-radar').replace(/\/+$/, '')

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

  const response = await fetch(`${RADAR_API_BASE}${path}`, { ...init, headers })
  const text = await response.text()
  let data: any = null
  if (text) {
    try { data = JSON.parse(text) } catch { data = { detail: text } }
  }
  if (!response.ok) {
    throw new Error(data?.detail || data?.error || `Erro ${response.status} no Radar Viral.`)
  }
  return data as T
}

export type RadarCategory = 'futebol' | 'games' | 'noticias' | 'podcasts' | 'entretenimento'

export interface RadarItem {
  id: string
  source_type: 'youtube' | 'trend' | string
  source_id?: string
  source_url: string
  title: string
  headline?: string
  channel_title?: string
  thumbnail?: string
  published_at?: string | null
  views?: number
  likes?: number
  comments?: number
  viral_score: number
  ai_quality?: number
  curator?: string
  corta_score?: number | null
  status: string
  trend_status?: string
  created_at: string
  updated_at?: string
  expires_at?: string
  used_at?: string | null
  topic?: string
  category: RadarCategory | string
  traffic?: number
  traffic_text?: string
  trend_rank?: number
}

export interface RadarSettings {
  enabled: boolean
  interval_minutes: number
  max_active_items: number
  max_new_items_per_cycle: number
  expiry_hours: number
  region: string
  youtube_enabled: boolean
  youtube_popular_limit: number
  min_items_per_category: number
  youtube_seed_limit: number
}

export interface RadarStatusPayload {
  ok: boolean
  status: {
    state?: string
    started_at?: string
    finished_at?: string
    next_run_at?: string
    topics_found?: number
    items_added?: number
    youtube_items_added?: number
    youtube_seed_items_added?: number
    youtube_seed_queries?: number
    items_active?: number
    items_removed?: number
    curator?: string
    last_error?: string | null
  }
  settings: RadarSettings
  provider: {
    google_trends: string
    youtube: string
    curator?: string
  }
}

export async function getRadarItems(category = 'todos', sort = 'hot') {
  const data = await api<{ ok: boolean; items: RadarItem[]; total: number }>(
    `/radar/items?category=${encodeURIComponent(category)}&sort=${encodeURIComponent(sort)}&limit=120`,
  )

  // "Em Alta" é uma biblioteca de vídeos do YouTube.
  // Google Trends continua sendo usado somente como sinal de tendência/ranking.
  return (data.items || []).filter(item => item.source_type === 'youtube')
}

export async function getRadarStatus() {
  return api<RadarStatusPayload>('/radar/status')
}


export interface RadarSearchResult {
  ok: boolean
  query: string
  items: RadarItem[]
  total: number
  next_page_token: string
  prev_page_token: string
  has_more: boolean
  mode: 'video' | 'playlist' | 'channel' | 'search' | string
}

export async function searchRadarYoutube(
  query: string,
  limit = 24,
  pageToken = '',
) {
  const params = new URLSearchParams({
    q: query.trim(),
    limit: String(limit),
  })

  if (pageToken) params.set('page_token', pageToken)

  return api<RadarSearchResult>(`/radar/search?${params.toString()}`)
}

export async function runRadarNow() {
  return api<any>('/radar/run', { method: 'POST' })
}

export async function cleanupRadar() {
  return api<{ ok: boolean; removed: number; remaining: number }>('/radar/cleanup', { method: 'POST' })
}

export async function markRadarItemUsed(itemId: string) {
  return api<{
    ok: boolean
    item: RadarItem | null
    already_missing?: boolean
    message?: string
  }>(`/radar/items/${encodeURIComponent(itemId)}/use`, { method: 'POST' })
}

export async function updateRadarSettings(input: Partial<RadarSettings>) {
  return api<{ ok: boolean; settings: RadarSettings }>('/radar/settings', {
    method: 'PUT',
    body: JSON.stringify(input),
  })
}
