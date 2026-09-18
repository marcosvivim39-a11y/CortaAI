import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Activity,
  ArrowUpRight,
  Clock3,
  Eye,
  Flame,
  Gamepad2,
  LoaderCircle,
  Newspaper,
  Play,
  Podcast,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  TrendingUp,
  Trophy,
  Tv2,
  X,
} from 'lucide-react'
import { useAuth } from '../contexts/AuthContext'
import { createJob, createProject, createVideoRecord } from '../services/projects'
import { deleteProjectCompletely } from '../services/localApi'
import { importYoutubeVideo } from '../services/upload'
import type { ProcessingSettings } from '../types/project'
import {
  cleanupRadar,
  getRadarItems,
  getRadarStatus,
  markRadarItemUsed,
  runRadarNow,
  searchRadarYoutube,
  updateRadarSettings,
  type RadarItem,
  type RadarStatusPayload,
} from '../services/radarApi'
import './Radar.css'

const categories = [
  { key: 'todos', label: 'Todos', icon: Flame },
  { key: 'futebol', label: 'Futebol', icon: Trophy },
  { key: 'games', label: 'Games', icon: Gamepad2 },
  { key: 'noticias', label: 'Notícias', icon: Newspaper },
  { key: 'podcasts', label: 'Podcasts', icon: Podcast },
  { key: 'entretenimento', label: 'Entretenimento', icon: Tv2 },
] as const

const sortModes = [
  { key: 'hot', label: 'Mais quentes' },
  { key: 'new', label: 'Novos' },
  { key: 'today', label: 'Hoje' },
] as const

const RADAR_DEFAULT_SETTINGS: ProcessingSettings = {
  clips_count: 5,
  clip_duration: 45,
  format: '9:16',
  mode: 'best',
  captions: true,
}

function compactNumber(value?: number) {
  const safe = Number(value || 0)
  if (!safe) return '—'
  return new Intl.NumberFormat('pt-BR', { notation: 'compact', maximumFractionDigits: 1 }).format(safe)
}

function timeAgo(value?: string | null) {
  if (!value) return 'agora'
  const diff = Date.now() - new Date(value).getTime()
  const minutes = Math.max(0, Math.floor(diff / 60000))
  if (minutes < 1) return 'agora'
  if (minutes < 60) return `há ${minutes} min`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `há ${hours}h`
  const days = Math.floor(hours / 24)
  return `há ${days}d`
}

function scoreTone(score: number) {
  if (score >= 90) return 'elite'
  if (score >= 80) return 'hot'
  if (score >= 70) return 'good'
  return 'normal'
}

function categoryLabel(category: string) {
  return categories.find(item => item.key === category)?.label || category
}

function YoutubePreview({ item }: { item: RadarItem }) {
  if (item.source_type === 'youtube' && item.source_id) {
    return (
      <iframe
        className="radar-preview-frame"
        src={`https://www.youtube.com/embed/${encodeURIComponent(item.source_id)}?rel=0&modestbranding=1`}
        title={item.title}
        allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
        allowFullScreen
      />
    )
  }

  return (
    <div className="radar-preview-fallback">
      {item.thumbnail ? <img src={item.thumbnail} alt="" /> : <Flame size={44} />}
      <div className="radar-preview-fallback-shade" />
      <div className="radar-preview-fallback-copy">
        <TrendingUp size={24} />
        <strong>Tendência detectada</strong>
        <span>Fonte pública de tendências</span>
      </div>
    </div>
  )
}

export default function Radar() {
  const nav = useNavigate()
  const { isAdmin } = useAuth()
  const [items, setItems] = useState<RadarItem[]>([])
  const [status, setStatus] = useState<RadarStatusPayload | null>(null)
  const [category, setCategory] = useState('todos')
  const [sort, setSort] = useState('hot')
  const [search, setSearch] = useState('')
  const [searchedQuery, setSearchedQuery] = useState('')
  const [nextSearchPage, setNextSearchPage] = useState('')
  const [selected, setSelected] = useState<RadarItem | null>(null)
  const [loading, setLoading] = useState(true)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    setError('')
    try {
      const [nextItems, nextStatus] = await Promise.all([
        getRadarItems(category, sort),
        getRadarStatus(),
      ])
      setItems(nextItems)
      setStatus(nextStatus)
    } catch (err: any) {
      setError(err?.message || 'Não foi possível carregar o Radar Viral.')
    } finally {
      if (!silent) setLoading(false)
    }
  }, [category, sort])

  useEffect(() => {
    load()
  }, [load])

  useEffect(() => {
    if (searchedQuery) return
    const timer = window.setInterval(() => load(true), 60_000)
    return () => window.clearInterval(timer)
  }, [load, searchedQuery])

  const visibleItems = items

  const categoryCounts = useMemo(() => {
    const counts: Record<string, number> = { todos: items.length }
    for (const item of items) counts[item.category] = (counts[item.category] || 0) + 1
    return counts
  }, [items])

  async function searchYoutube(pageToken = '', append = false) {
    const term = search.trim()

    if (term.length < 2) {
      setError('Digite pelo menos 2 caracteres, um ID ou um link do YouTube.')
      return
    }

    setWorking(true)
    setError('')
    setNotice(append ? 'Carregando mais resultados...' : `Procurando "${term}" no YouTube...`)

    try {
      const result = await searchRadarYoutube(term, 24, pageToken)

      setItems(current => {
        const combined = append ? [...current, ...result.items] : result.items
        const seen = new Set<string>()
        return combined.filter(item => {
          const key = item.source_id || item.source_url || item.id
          if (seen.has(key)) return false
          seen.add(key)
          return true
        })
      })

      setSearchedQuery(term)
      setNextSearchPage(result.next_page_token || '')

      const label =
        result.mode === 'video' ? 'Vídeo encontrado' :
        result.mode === 'playlist' ? 'Playlist carregada' :
        result.mode === 'channel' ? 'Canal encontrado' :
        'Busca concluída'

      setNotice(
        result.items.length
          ? `${label}: ${result.items.length} resultado(s)${result.has_more ? ' — há mais disponíveis.' : '.'}`
          : `Nenhum vídeo encontrado para "${term}".`
      )
    } catch (err: any) {
      setError(err?.message || 'Não foi possível pesquisar no YouTube.')
      setNotice('')
    } finally {
      setWorking(false)
    }
  }

  async function runNow() {
    setWorking(true)
    setError('')
    try {
      const result = await runRadarNow()
      if (result?.busy) setNotice('O Radar já está executando uma varredura.')
      else setNotice(`Radar atualizado: ${result?.items_added ?? 0} novos itens.`)
      await load(true)
    } catch (err: any) {
      setError(err?.message || 'Falha ao executar o Radar.')
    } finally {
      setWorking(false)
    }
  }

  async function cleanNow() {
    setWorking(true)
    try {
      const result = await cleanupRadar()
      setNotice(`${result.removed} item(ns) expirado(s) removido(s).`)
      await load(true)
    } catch (err: any) {
      setError(err?.message || 'Falha na limpeza do Radar.')
    } finally {
      setWorking(false)
    }
  }

  async function toggleRadar() {
    if (!status) return
    setWorking(true)
    try {
      await updateRadarSettings({ enabled: !status.settings.enabled })
      setNotice(status.settings.enabled ? 'Radar automático pausado.' : 'Radar automático ativado.')
      await load(true)
    } catch (err: any) {
      setError(err?.message || 'Falha ao alterar o Radar.')
    } finally {
      setWorking(false)
    }
  }

  async function useItem(item: RadarItem) {
    setWorking(true)
    setError('')
    let projectId = ''

    try {
      if (item.source_type !== 'youtube' || !item.source_url) {
        await markRadarItemUsed(item.id)
        sessionStorage.setItem('cortaai_radar_source_url', item.source_url || '')
        sessionStorage.setItem('cortaai_radar_source_title', item.title)
        if (item.source_url) {
          try { await navigator.clipboard.writeText(item.source_url) } catch {}
        }
        setSelected(null)
        nav('/projects/new')
        return
      }

      setNotice('Criando projeto do Radar...')
      const project = await createProject(item.title.slice(0, 80) || 'Radar Viral')
      projectId = project.id

      setNotice('Importando o vídeo escolhido...')
      const imported = await importYoutubeVideo(item.source_url, project.id, progress => {
        const percent = Math.max(0, Math.min(100, Number(progress.progress || 0)))
        setNotice(`Importando vídeo do Radar: ${Math.round(percent)}%`)
      })

      const video = await createVideoRecord({
        projectId: project.id,
        filename: imported.filename || `${item.source_id || 'radar'}.mp4`,
        storagePath: imported.storage_path,
        sizeBytes: Number(imported.size_bytes || 0),
      })

      setNotice('Enviando para a IA encontrar os melhores cortes...')
      await createJob({
        projectId: project.id,
        videoId: video.id,
        settings: RADAR_DEFAULT_SETTINGS,
      })

      // Marcar o item como usado é apenas bookkeeping do Radar.
      // A biblioteca automática pode renovar/remover o item enquanto um vídeo
      // longo está sendo importado; isso nunca deve cancelar um projeto/job
      // que já foi criado com sucesso.
      try {
        await markRadarItemUsed(item.id)
      } catch (markError) {
        console.warn('[radar] Item já não estava mais na biblioteca ao finalizar a importação.', markError)
      }

      setSelected(null)
      nav(`/projects/${project.id}/processing`)
    } catch (err: any) {
      if (projectId) {
        try { await deleteProjectCompletely(projectId) } catch {}
      }
      setError(err?.message || 'Não foi possível preparar este conteúdo no CortaAI.')
    } finally {
      setWorking(false)
    }
  }

  const lastUpdate = status?.status?.finished_at
  const activeCount = status?.status?.items_active ?? items.length
  const providerYoutube = status?.provider?.youtube === 'enabled'

  return (
    <div className="radar-page">
      <section className="radar-hero">
        <div>
          <div className="radar-eyebrow"><Sparkles size={14} /> CortaAI Intelligence</div>
          <h1>Em Alta</h1>
          <p>Conteúdos e assuntos quentes encontrados automaticamente. Escolha um vídeo e o CortaAI prepara os melhores cortes.</p>
        </div>
        <div className="radar-hero-stats">
          <div><strong>{activeCount}</strong><span>ativos agora</span></div>
          <div><strong>{status?.status?.topics_found ?? '—'}</strong><span>tendências na rodada</span></div>
          <div><strong>{lastUpdate ? timeAgo(lastUpdate) : '—'}</strong><span>última varredura</span></div>
        </div>
      </section>

      <section className="radar-toolbar">
        <div className="radar-search">
          <Search size={17} />
          <input
            value={search}
            onChange={event => setSearch(event.target.value)}
            onKeyDown={event => {
              if (event.key === 'Enter') {
                event.preventDefault()
                void searchYoutube()
              }
            }}
            placeholder="Vídeo, canal, podcast, assunto ou link do YouTube..."
          />
          <button
            type="button"
            className="radar-search-button"
            onClick={() => void searchYoutube()}
            disabled={working || search.trim().length < 2}
          >
            {working ? <LoaderCircle size={14} className="spin" /> : <Search size={14} />}
            Buscar
          </button>
        </div>
        <div className="radar-sort">
          <SlidersHorizontal size={16} />
          {sortModes.map(mode => (
            <button key={mode.key} className={sort === mode.key ? 'active' : ''} onClick={() => setSort(mode.key)}>
              {mode.label}
            </button>
          ))}
        </div>
        <button
          className="radar-refresh"
          onClick={() => searchedQuery ? void searchYoutube('', false) : void load()}
          disabled={loading || working}
          title={searchedQuery ? 'Refazer busca' : 'Atualizar tela'}
        >
          <RefreshCw size={17} className={loading ? 'spin' : ''} />
        </button>
      </section>

      <section className="radar-category-strip">
        {categories.map(item => {
          const Icon = item.icon
          return (
            <button key={item.key} className={category === item.key ? 'active' : ''} onClick={() => {
              setSearchedQuery('')
              setNextSearchPage('')
              setSearch('')
              setCategory(item.key)
            }}>
              <span className="radar-category-icon"><Icon size={17} /></span>
              <span>{item.label}</span>
              <small>{item.key === 'todos' ? items.length : (categoryCounts[item.key] || '')}</small>
            </button>
          )
        })}
      </section>

      {notice && <div className="radar-notice" onClick={() => setNotice('')}><Sparkles size={16} /> {notice}</div>}
      {error && <div className="radar-error">{error}</div>}

      {isAdmin && (
        <section className="radar-control-panel">
          <div className="radar-control-status">
            <span className={`radar-live-dot ${status?.settings?.enabled ? 'on' : ''}`} />
            <div>
              <strong>Piloto automático {status?.settings?.enabled ? 'ligado' : 'pausado'}</strong>
              <span>
                Varredura a cada {status?.settings?.interval_minutes ?? 60} min · Google Trends ativo · YouTube {providerYoutube ? 'ativo' : 'aguardando chave'}
              </span>
            </div>
          </div>
          <div className="radar-control-actions">
            <button onClick={toggleRadar} disabled={working}>{status?.settings?.enabled ? 'Pausar' : 'Ativar'}</button>
            <button className="primary" onClick={runNow} disabled={working}>
              {working ? <LoaderCircle size={15} className="spin" /> : <Activity size={15} />} Executar agora
            </button>
            <button className="ghost" onClick={cleanNow} disabled={working}><Trash2 size={15} /> Limpar expirados</button>
          </div>
        </section>
      )}

      <div className="radar-section-heading">
        <div>
          <span className="radar-section-kicker"><Flame size={15} /> {searchedQuery ? 'Busca no YouTube' : 'Radar automático'}</span>
          <h2>{searchedQuery ? `Resultados para "${searchedQuery}"` : (category === 'todos' ? 'O que está subindo agora' : categoryLabel(category))}</h2>
        </div>
        <div className="radar-heading-actions">
          <span>{visibleItems.length} resultado(s)</span>
          {searchedQuery && (
            <button
              type="button"
              className="radar-back-library"
              onClick={() => {
                setSearchedQuery('')
                setNextSearchPage('')
                setSearch('')
                void load()
              }}
            >
              Voltar ao Em Alta
            </button>
          )}
        </div>
      </div>

      {loading ? (
        <div className="radar-loading"><LoaderCircle size={28} className="spin" /><span>Atualizando o Radar...</span></div>
      ) : visibleItems.length === 0 ? (
        <div className="radar-empty">
          <div className="radar-empty-icon"><TrendingUp size={28} /></div>
          <h3>Nenhum item pronto nesta visualização</h3>
          <p>O Radar se alimenta sozinho. Se você for administrador, pode executar uma varredura agora.</p>
          {isAdmin && <button onClick={runNow} disabled={working}><RefreshCw size={16} /> Buscar tendências agora</button>}
        </div>
      ) : (
        <section className="radar-grid">
          {visibleItems.map(item => (
            <article className="radar-card" key={item.id}>
              <button className="radar-card-media" onClick={() => setSelected(item)}>
                {item.thumbnail ? <img src={item.thumbnail} alt="" loading="lazy" /> : <div className="radar-card-placeholder"><Flame size={32} /></div>}
                <span className="radar-card-gradient" />
                <span className="radar-card-play"><Play size={17} fill="currentColor" /></span>
                <span className={`radar-score ${scoreTone(item.viral_score)}`}>🔥 {item.viral_score}</span>
                <span className="radar-card-category">{categoryLabel(item.category)}</span>
              </button>

              <div className="radar-card-body">
                <div className="radar-card-meta">
                  <span><TrendingUp size={13} /> {item.trend_status === 'subindo' ? 'Subindo' : 'Em alta'}</span>
                  <span><Clock3 size={13} /> {timeAgo(item.created_at)}</span>
                </div>
                <h3 title={item.title}>{item.title}</h3>
                <p>{item.channel_title || item.topic || 'Radar CortaAI'}</p>
                <div className="radar-card-metrics">
                  <span><Eye size={13} /> {compactNumber(item.views)}</span>
                  {item.traffic_text && <span>Busca {item.traffic_text}</span>}
                  {item.corta_score != null && <span>CortaScore {item.corta_score}</span>}
                </div>
                <div className="radar-card-actions">
                  <button onClick={() => setSelected(item)}>Visualizar</button>
                  <button className="primary" onClick={() => useItem(item)} disabled={working}>
                    {item.source_type === 'youtube' ? 'Cortar agora' : 'Usar no CortaAI'}
                  </button>
                </div>
              </div>
            </article>
          ))}
        </section>
      )}

      {searchedQuery && nextSearchPage && !loading && (
        <div className="radar-search-more">
          <button
            type="button"
            onClick={() => void searchYoutube(nextSearchPage, true)}
            disabled={working}
          >
            {working ? <LoaderCircle size={16} className="spin" /> : <RefreshCw size={16} />}
            Carregar mais resultados
          </button>
        </div>
      )}

      {selected && (
        <div className="radar-modal-backdrop" role="presentation" onMouseDown={event => {
          if (event.target === event.currentTarget) setSelected(null)
        }}>
          <section className="radar-modal" role="dialog" aria-modal="true">
            <button className="radar-modal-close" onClick={() => setSelected(null)}><X size={19} /></button>
            <div className="radar-modal-preview"><YoutubePreview item={selected} /></div>
            <div className="radar-modal-content">
              <div className="radar-modal-badges">
                <span className={`radar-score ${scoreTone(selected.viral_score)}`}>🔥 ViralScore {selected.viral_score}</span>
                <span>{categoryLabel(selected.category)}</span>
                <span>{selected.trend_status === 'subindo' ? '📈 Subindo' : '⚡ Em alta'}</span>
              </div>
              <h2>{selected.title}</h2>
              <p className="radar-modal-source">{selected.channel_title || selected.topic || 'Radar CortaAI'} · detectado {timeAgo(selected.created_at)}</p>

              <div className="radar-modal-info-grid">
                <div><span>ViralScore</span><strong>{selected.viral_score}/100</strong></div>
                <div><span>CortaScore</span><strong>{selected.corta_score ?? 'Calcula após cortar'}</strong></div>
                <div><span>Visualizações</span><strong>{compactNumber(selected.views)}</strong></div>
                <div><span>Volume de busca</span><strong>{selected.traffic_text || 'Em tendência'}</strong></div>
              </div>

              <div className="radar-modal-headline">
                <span>Headline sugerida</span>
                <strong>{selected.headline || selected.title}</strong>
              </div>

              <div className="radar-modal-actions">
                {selected.source_url && (
                  <button onClick={() => window.open(selected.source_url, '_blank', 'noopener,noreferrer')}>
                    Ver fonte <ArrowUpRight size={15} />
                  </button>
                )}
                <button className="primary" onClick={() => useItem(selected)} disabled={working}>
                  {working ? <LoaderCircle size={16} className="spin" /> : <Sparkles size={16} />}
                  {selected.source_type === 'youtube' ? 'Importar e achar cortes' : 'Usar este conteúdo'}
                </button>
              </div>
              <small className="radar-rights-note">Use apenas conteúdo próprio, autorizado ou licenciado para republicação.</small>
            </div>
          </section>
        </div>
      )}
    </div>
  )
}
