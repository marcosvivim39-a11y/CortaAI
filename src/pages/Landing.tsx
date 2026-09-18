import { Link } from 'react-router-dom'
import {
  ArrowRight,
  Captions,
  Crop,
  ShieldCheck,
  Sparkles,
  Upload,
  WandSparkles,
} from 'lucide-react'
import '../landing-kinetic.css'

export default function Landing() {
  return (
    <div className="landing-kinetic">
      <header className="landing-nav">
        <div className="landing-nav-inner">
          <div className="landing-brand">
            <div className="landing-brand-mark">C</div>
            <span>Corta<strong>AI</strong></span>
          </div>

          <nav className="landing-links" aria-label="Navegação principal">
            <a href="#como">Como funciona</a>
            <a href="#recursos">Recursos</a>
          </nav>

          <div className="landing-nav-actions">
            <Link className="landing-login" to="/login">Entrar</Link>
            <Link className="landing-primary landing-primary-small" to="/signup">Começar grátis</Link>
          </div>
        </div>
      </header>

      <main>
        <section className="landing-hero">
          <div className="landing-hero-copy">
            <div className="landing-eyebrow"><Sparkles size={15}/> IA para criadores</div>
            <h1>
              Transforme vídeos longos em <span>cortes que prendem atenção.</span>
            </h1>
            <p>
              O CortaAI encontra os melhores momentos, evita cortes repetidos e prepara clipes verticais
              com gancho, desenvolvimento e conclusão para Shorts, Reels e TikTok.
            </p>

            <div className="landing-hero-actions">
              <Link className="landing-primary" to="/signup">
                Começar grátis <ArrowRight size={18}/>
              </Link>
              <a className="landing-secondary" href="#como">Ver como funciona</a>
            </div>

            <div className="landing-proof">
              <span><i/> 3 cortes independentes</span>
              <span><i/> Prévia e editor</span>
              <span><i/> Exportação vertical</span>
            </div>
          </div>

          <div className="landing-showcase" aria-label="Demonstração do CortaAI">
            <div className="landing-showcase-glow"/>
            <div className="landing-showcase-card">
              <div className="landing-showcase-head">
                <div>
                  <span className="landing-window-dot"/>
                  <span className="landing-window-dot"/>
                  <span className="landing-window-dot"/>
                </div>
                <span>RESULTADOS · CORTAAI</span>
              </div>

              <div className="landing-demo-video-wrap">
                <video
                  className="landing-demo-video"
                  autoPlay
                  muted
                  loop
                  playsInline
                  preload="auto"
                >
                  <source src="/demo-cortaai-web.mp4" type="video/mp4"/>
                </video>
              </div>

              <div className="landing-score-row">
                <div><strong>94</strong><span>Gancho forte</span></div>
                <div><strong>91</strong><span>Contexto</span></div>
                <div><strong>88</strong><span>Retenção</span></div>
              </div>
            </div>
          </div>
        </section>

        <section id="como" className="landing-section">
          <div className="landing-section-heading">
            <div className="landing-section-number">01</div>
            <div>
              <span className="landing-kicker">Fluxo simples</span>
              <h2>Do vídeo bruto ao corte pronto.</h2>
              <p>Um fluxo direto para encontrar, revisar e exportar os momentos que realmente valem o corte.</p>
            </div>
          </div>

          <div className="landing-steps-grid">
            <article>
              <div className="landing-icon"><Upload size={23}/></div>
              <span>01</span>
              <h3>Envie o vídeo</h3>
              <p>Envie um arquivo ou use um link do YouTube.</p>
            </article>
            <article>
              <div className="landing-icon"><WandSparkles size={23}/></div>
              <span>02</span>
              <h3>A IA analisa</h3>
              <p>Transcrição, contexto, gancho, desenvolvimento, conclusão e potencial de retenção.</p>
            </article>
            <article>
              <div className="landing-icon"><Sparkles size={23}/></div>
              <span>03</span>
              <h3>Edite e exporte</h3>
              <p>Revise os cortes independentes, ajuste no editor e exporte no formato ideal para publicação.</p>
            </article>
          </div>
        </section>

        <section id="recursos" className="landing-section landing-resources-section">
          <div className="landing-section-heading">
            <div className="landing-section-number">02</div>
            <div>
              <span className="landing-kicker">Feito para publicar</span>
              <h2>Conteúdo forte sem complicar o processo.</h2>
            </div>
          </div>

          <div className="landing-features-grid">
            <article>
              <Sparkles size={22}/>
              <h3>Seleção inteligente</h3>
              <p>Momentos com gancho, desenvolvimento e conclusão, sem repetir a mesma ideia.</p>
            </article>
            <article>
              <Captions size={22}/>
              <h3>Legendas automáticas</h3>
              <p>Texto sincronizado e pronto para personalização no editor.</p>
            </article>
            <article>
              <Crop size={22}/>
              <h3>Formato vertical</h3>
              <p>Fluxo preparado para Shorts, Reels e TikTok.</p>
            </article>
            <article>
              <ShieldCheck size={22}/>
              <h3>Projetos privados</h3>
              <p>Seus vídeos, cortes e projetos ficam associados à sua conta.</p>
            </article>
          </div>
        </section>

        <section className="landing-cta">
          <div>
            <span className="landing-kicker">Pronto para cortar?</span>
            <h2>Seu próximo corte começa aqui.</h2>
            <p>Envie um vídeo e deixe o CortaAI encontrar os momentos que merecem virar conteúdo.</p>
          </div>
          <Link className="landing-primary" to="/signup">
            Criar meu projeto <ArrowRight size={18}/>
          </Link>
        </section>
      </main>

      <footer className="landing-footer">
        <span>© 2026 CortaAI</span>
        <div>
          <Link to="/privacy">Política de Privacidade</Link>
          <Link to="/terms">Termos de Serviço</Link>
        </div>
      </footer>
    </div>
  )
}
