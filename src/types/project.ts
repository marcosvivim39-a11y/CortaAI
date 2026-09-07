export type JobStatus =
  | 'queued'
  | 'preparing'
  | 'transcribing'
  | 'analyzing'
  | 'rendering'
  | 'completed'
  | 'failed'

export interface ProcessingSettings {
  clips_count: number
  clip_duration: number
  format: string
  mode: string
  captions: boolean
  analysis_start?: number
  analysis_end?: number
  selection_mode?: 'visual_timeline' | string
}

export interface ProjectRow {
  id: string
  user_id: string
  name: string
  status: string
  created_at: string
  updated_at: string
}

export interface VideoRow {
  id: string
  project_id: string
  user_id: string
  original_filename: string
  storage_path: string
  duration: number | null
  size_bytes: number | null
  status: string
  created_at: string
}

export interface JobRow {
  id: string
  project_id: string
  video_id: string
  user_id: string
  status: JobStatus
  progress: number
  current_step: string | null
  error_message: string | null
  settings: ProcessingSettings
  created_at: string
  updated_at: string
  completed_at: string | null
  worker_id?: string | null
  heartbeat_at?: string | null
}

export interface ClipRow {
  id: string
  project_id: string
  video_id: string
  job_id: string
  user_id: string
  title: string | null
  storage_path: string | null
  subtitle_path: string | null
  thumbnail_path: string | null
  start_seconds: number | null
  end_seconds: number | null
  duration_seconds: number | null
  score: number | null
  score_base?: number | null
  trend_boost?: number | null
  hashtags?: string[] | null
  trend_status?: string | null
  trend_matches?: string[] | null
  trend_checked_at?: string | null
  format: string | null
  created_at: string
}

export interface ClipExtraMetadata {
  clip_id: string
  title: string
  description: string
  hashtags: string[]
  keywords: string[]
  trend_status?: string | null
  trend_matches?: string[]
}

export interface EditorState {
  start: number
  end: number
  format: string
  zoom: number
  volume: number
  captions: boolean
  captionText: string
  captionStyle?: 'classic' | 'clean' | 'impact'
  captionPosition?: 'bottom' | 'center' | 'top' | 'custom'
  captionSize?: number
  captionY?: number
  captionWidth?: number
  templateStudioEnabled?: boolean
  templateSurface?: 'white' | 'black' | 'glass' | 'transparent'
  templateHeaderX?: number
  templateHeaderY?: number
  templateHeaderScale?: number
  templateAvatar?: boolean
  templateAvatarDataUrl?: string
  templateAvatarSize?: number
  templateProfileName?: boolean
  templateProfileNameSize?: number
  templateProfileNameText?: string
  templateUsername?: boolean
  templateUsernameText?: string
  templateUsernameSize?: number
  templateHeadline?: boolean
  templateHeadlineText?: string
  templateHeadlineSize?: number
  templateCta?: boolean
  templateCtaText?: string
  templateCtaSize?: number
  templateCtaX?: number
  templateCtaY?: number
  templateWatermark?: boolean
  templateWatermarkText?: string
  templateWatermarkSize?: number
  templateWatermarkX?: number
  templateWatermarkY?: number
  text: string
  last_export_storage_path?: string | null
}


export interface EditorTemplateSettings {
  format: string
  zoom: number
  volume: number
  captions: boolean
  captionStyle?: 'classic' | 'clean' | 'impact'
  captionPosition?: 'bottom' | 'center' | 'top' | 'custom'
  captionSize?: number
  captionY?: number
  captionWidth?: number
  templateStudioEnabled?: boolean
  templateSurface?: 'white' | 'black' | 'glass' | 'transparent'
  templateHeaderX?: number
  templateHeaderY?: number
  templateHeaderScale?: number
  templateAvatar?: boolean
  templateAvatarDataUrl?: string
  templateAvatarSize?: number
  templateProfileName?: boolean
  templateProfileNameSize?: number
  templateProfileNameText?: string
  templateUsername?: boolean
  templateUsernameText?: string
  templateUsernameSize?: number
  templateHeadline?: boolean
  templateHeadlineText?: string
  templateHeadlineSize?: number
  templateCta?: boolean
  templateCtaText?: string
  templateCtaSize?: number
  templateCtaX?: number
  templateCtaY?: number
  templateWatermark?: boolean
  templateWatermarkText?: string
  templateWatermarkSize?: number
  templateWatermarkX?: number
  templateWatermarkY?: number
}

export interface EditorTemplateRow {
  id: string
  user_id: string
  name: string
  settings: EditorTemplateSettings
  created_at: string
  updated_at: string
}

export type ScheduleStatus =
  | 'scheduled'
  | 'publishing'
  | 'published'
  | 'waiting_connection'
  | 'failed'
  | 'cancelled'

export interface ScheduleItem {
  id: string
  user_id: string
  project_id: string
  clip_id: string
  platform: 'tiktok' | 'instagram' | 'youtube'
  scheduled_at: string
  caption: string
  status: ScheduleStatus
  created_at: string
  updated_at: string
  published_at?: string | null
  external_id?: string | null
  error?: string | null
}
