import { supabase } from '../lib/supabase'

type ProgressHandler = (
  percent: number,
  uploadedBytes: number,
  totalBytes: number
) => void

export type YoutubeVideoInfo = {
  youtube_id?: string
  title: string
  duration?: number
  thumbnail?: string
  channel?: string
  webpage_url?: string
}

export type YoutubeImportResult = {
  ok: boolean
  storage_path: string
  filename: string
  size_bytes: number
  youtube_id?: string
  title?: string
  duration?: number
  thumbnail?: string
  channel?: string
  source_url?: string
}

function getApiUrl() {
  return (
    import.meta.env.VITE_CORTAAI_API_URL ||
    'http://127.0.0.1:8000'
  ).replace(/\/$/, '')
}

async function getAccessToken() {
  const { data: sessionData } = await supabase.auth.getSession()
  const session = sessionData.session

  if (!session?.user || !session.access_token) {
    throw new Error('Usuário não autenticado.')
  }

  return session.access_token
}

async function readApiError(
  response: Response,
  fallback: string
) {
  try {
    const body = await response.json()
    return body.detail || body.message || fallback
  } catch {
    return fallback
  }
}

export async function uploadOriginalVideo(
  file: File,
  projectId: string,
  onProgress?: ProgressHandler,
): Promise<string> {
  const accessToken = await getAccessToken()
  const apiUrl = getApiUrl()

  const form = new FormData()

  form.append('file', file)
  form.append('project_id', projectId)

  const result = await new Promise<{ storage_path: string }>(
    (resolve, reject) => {
      const xhr = new XMLHttpRequest()

      xhr.open(
        'POST',
        `${apiUrl}/upload`,
        true
      )

      xhr.setRequestHeader(
        'Authorization',
        `Bearer ${accessToken}`
      )

      xhr.upload.onprogress = event => {
        if (!event.lengthComputable) return

        const percent = Math.round(
          (event.loaded / event.total) * 100
        )

        onProgress?.(
          percent,
          event.loaded,
          event.total
        )
      }

      xhr.onerror = () => {
        reject(
          new Error(
            'Não foi possível conectar à API do CortaAI.'
          )
        )
      }

      xhr.onload = () => {
        if (
          xhr.status >= 200 &&
          xhr.status < 300
        ) {
          try {
            const body = JSON.parse(
              xhr.responseText
            )

            onProgress?.(
              100,
              file.size,
              file.size
            )

            resolve(body)
          } catch {
            reject(
              new Error(
                'Resposta inválida da API do CortaAI.'
              )
            )
          }

          return
        }

        let message =
          `Falha no upload (${xhr.status}).`

        try {
          const body = JSON.parse(
            xhr.responseText
          )

          message =
            body.detail ||
            body.message ||
            message
        } catch {}

        reject(new Error(message))
      }

      xhr.send(form)
    }
  )

  return result.storage_path
}

export async function getYoutubeInfo(
  url: string
): Promise<YoutubeVideoInfo> {
  const accessToken = await getAccessToken()
  const apiUrl = getApiUrl()

  const form = new FormData()
  form.append('url', url)

  let response: Response

  try {
    response = await fetch(
      `${apiUrl}/youtube/info`,
      {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${accessToken}`,
        },
        body: form,
      }
    )
  } catch {
    throw new Error(
      'Não foi possível conectar à API do CortaAI.'
    )
  }

  if (!response.ok) {
    throw new Error(
      await readApiError(
        response,
        'Não foi possível carregar esse vídeo do YouTube.'
      )
    )
  }

  return response.json()
}

export type YoutubeImportProgress = {
  status: string
  progress: number
  speed?: string
  eta?: number | null
  message?: string
}

function wait(ms: number) {
  return new Promise(resolve => window.setTimeout(resolve, ms))
}

export async function importYoutubeVideo(
  url: string,
  projectId: string,
  onProgress?: (progress: YoutubeImportProgress) => void,
): Promise<YoutubeImportResult> {
  const accessToken = await getAccessToken()
  const apiUrl = getApiUrl()

  const form = new FormData()
  form.append('url', url)
  form.append('project_id', projectId)

  let startResponse: Response

  try {
    startResponse = await fetch(
      `${apiUrl}/youtube/import/start`,
      {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${accessToken}`,
        },
        body: form,
      }
    )
  } catch {
    throw new Error(
      'Não foi possível iniciar a importação do YouTube.'
    )
  }

  if (!startResponse.ok) {
    throw new Error(
      await readApiError(
        startResponse,
        'Não foi possível iniciar a importação desse vídeo do YouTube.'
      )
    )
  }

  const started = await startResponse.json()
  const jobId = String(started.job_id || '')

  if (!jobId) {
    throw new Error('A API não retornou o identificador da importação.')
  }

  onProgress?.({
    status: 'queued',
    progress: 0,
    message: 'Importação iniciada. Preparando download...',
  })

  const startedAt = Date.now()
  const maxWaitMs = 2 * 60 * 60 * 1000
  let networkFailures = 0

  while (Date.now() - startedAt < maxWaitMs) {
    await wait(1200)

    let response: Response

    try {
      response = await fetch(
        `${apiUrl}/youtube/import/status/${encodeURIComponent(jobId)}`,
        {
          method: 'GET',
          headers: {
            Authorization: `Bearer ${accessToken}`,
          },
          cache: 'no-store',
        }
      )
      networkFailures = 0
    } catch {
      networkFailures += 1

      if (networkFailures >= 8) {
        throw new Error(
          'A conexão com o CortaAI caiu durante a importação. O download pode continuar no servidor; tente atualizar a página em alguns instantes.'
        )
      }

      continue
    }

    if (!response.ok) {
      throw new Error(
        await readApiError(
          response,
          'Não foi possível consultar o andamento da importação.'
        )
      )
    }

    const body = await response.json()

    onProgress?.({
      status: String(body.status || ''),
      progress: Number(body.progress || 0),
      speed: body.speed || '',
      eta: body.eta ?? null,
      message: body.message || '',
    })

    if (body.status === 'done' && body.result) {
      return body.result as YoutubeImportResult
    }

    if (body.status === 'error') {
      throw new Error(
        body.message ||
        body.error ||
        'Não foi possível importar esse vídeo do YouTube.'
      )
    }
  }

  throw new Error(
    'A importação está demorando mais que o esperado. O download pode continuar no servidor.'
  )
}

export type StoryboardFrame = {
  time: number
  image: string
}

export type VideoStoryboard = {
  ok: boolean
  video_id: string
  duration: number
  window_start: number
  window_end: number
  frames: StoryboardFrame[]
}

export async function getVideoPreviewUrl(videoId: string): Promise<string> {
  const accessToken = await getAccessToken()
  const apiUrl = getApiUrl()

  const response = await fetch(
    `${apiUrl}/videos/${encodeURIComponent(videoId)}/preview-token`,
    {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${accessToken}`,
      },
    }
  )

  if (!response.ok) {
    throw new Error(
      await readApiError(response, 'Não foi possível preparar o preview do vídeo.')
    )
  }

  const body = await response.json()
  if (!body?.url) throw new Error('A API não retornou a URL do preview.')
  return `${apiUrl}${body.url}`
}

export async function getVideoStoryboard(
  videoId: string,
  start = 0,
  end?: number,
  count = 24,
): Promise<VideoStoryboard> {
  const accessToken = await getAccessToken()
  const apiUrl = getApiUrl()
  const params = new URLSearchParams()

  params.set('start', String(Math.max(0, start || 0)))
  params.set('count', String(Math.max(8, Math.min(40, count || 24))))
  if (typeof end === 'number' && Number.isFinite(end) && end > start) {
    params.set('end', String(end))
  }

  const response = await fetch(
    `${apiUrl}/videos/${encodeURIComponent(videoId)}/storyboard?${params.toString()}`,
    {
      headers: {
        Authorization: `Bearer ${accessToken}`,
      },
    }
  )

  if (!response.ok) {
    throw new Error(
      await readApiError(response, 'Não foi possível gerar a timeline visual.')
    )
  }

  return response.json()
}
