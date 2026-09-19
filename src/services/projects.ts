import { supabase } from '../lib/supabase'
import type { JobRow, ProcessingSettings, ProjectRow, VideoRow, ClipRow } from '../types/project'

function supabaseError(error: unknown, fallback: string): Error {
  if (error instanceof Error) return error

  if (error && typeof error === 'object') {
    const value = error as {
      message?: unknown
      details?: unknown
      hint?: unknown
      code?: unknown
    }

    const parts = [
      typeof value.message === 'string' ? value.message : '',
      typeof value.details === 'string' ? value.details : '',
      typeof value.hint === 'string' ? value.hint : '',
      typeof value.code === 'string' ? `código ${value.code}` : '',
    ].filter(Boolean)

    if (parts.length) return new Error(parts.join(' • '))
  }

  return new Error(fallback)
}

export async function createProject(name: string): Promise<ProjectRow> {
  const { data: auth } = await supabase.auth.getUser()
  if (!auth.user) throw new Error('Usuário não autenticado.')

  const { data, error } = await supabase
    .from('projects')
    .insert({
      user_id: auth.user.id,
      name,
      status: 'uploading',
    })
    .select('*')
    .single()

  if (error) throw supabaseError(error, 'Não foi possível criar o projeto no banco.')
  return data as ProjectRow
}

export async function createVideoRecord(input: {
  projectId: string
  filename: string
  storagePath: string
  sizeBytes: number
}): Promise<VideoRow> {
  const { data: auth } = await supabase.auth.getUser()
  if (!auth.user) throw new Error('Usuário não autenticado.')

  const { data, error } = await supabase
    .from('videos')
    .insert({
      project_id: input.projectId,
      user_id: auth.user.id,
      original_filename: input.filename,
      storage_path: input.storagePath,
      size_bytes: input.sizeBytes,
      status: 'uploaded',
    })
    .select('*')
    .single()

  if (error) throw supabaseError(error, 'Não foi possível registrar o vídeo no banco.')
  return data as VideoRow
}

export async function createJob(input: {
  projectId: string
  videoId: string
  settings: ProcessingSettings
}): Promise<JobRow> {
  const { data: auth } = await supabase.auth.getUser()
  if (!auth.user) throw new Error('Usuário não autenticado.')

  const { data, error } = await supabase
    .from('jobs')
    .insert({
      project_id: input.projectId,
      video_id: input.videoId,
      user_id: auth.user.id,
      status: 'queued',
      progress: 0,
      current_step: 'Na fila',
      settings: input.settings,
    })
    .select('*')
    .single()

  if (error) throw supabaseError(error, 'Não foi possível criar o job de processamento.')

  await supabase
    .from('projects')
    .update({ status: 'queued' })
    .eq('id', input.projectId)

  return data as JobRow
}

export async function getLatestJob(projectId: string): Promise<JobRow | null> {
  const { data, error } = await supabase
    .from('jobs')
    .select('*')
    .eq('project_id', projectId)
    .order('created_at', { ascending: false })
    .limit(1)
    .maybeSingle()

  if (error) throw error
  return data as JobRow | null
}

export async function getProject(projectId: string): Promise<ProjectRow | null> {
  const { data, error } = await supabase
    .from('projects')
    .select('*')
    .eq('id', projectId)
    .maybeSingle()

  if (error) throw error
  return data as ProjectRow | null
}

export async function getProjects(): Promise<ProjectRow[]> {
  const { data, error } = await supabase
    .from('projects')
    .select('*')
    .order('created_at', { ascending: false })

  if (error) throw error
  return (data || []) as ProjectRow[]
}

export async function getClips(projectId: string): Promise<ClipRow[]> {
  const { data, error } = await supabase
    .from('clips')
    .select('*')
    .eq('project_id', projectId)
    .order('start_seconds', { ascending: true })
    .order('score', { ascending: false })

  if (error) throw error
  return (data || []) as ClipRow[]
}

export async function getSignedClipUrl(path: string) {
  const { data, error } = await supabase.storage
    .from('clips')
    .createSignedUrl(path, 3600)

  if (error) throw error
  return data.signedUrl
}
