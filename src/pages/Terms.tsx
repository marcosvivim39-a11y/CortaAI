import { Link } from 'react-router-dom'

export default function Terms() {
  return (
    <div className="page narrow public-legal-page">
      <div className="public-legal-top">
        <Link to="/" className="public-legal-brand">
          <span className="public-legal-brand-mark">C</span>
          <span>Corta<strong>AI</strong></span>
        </Link>
        <Link to="/" className="btn-soft">← Voltar ao início</Link>
      </div>

      <h1>Termos de Serviço</h1>

      <div className="panel">
        <p><strong>Última atualização:</strong> setembro de 2026</p>

        <h2>1. Aceitação</h2>
        <p>Ao utilizar o CortaAI, o usuário concorda com estes Termos de Serviço e com as regras aplicáveis às plataformas que optar por conectar.</p>

        <h2>2. Finalidade</h2>
        <p>O CortaAI fornece ferramentas para analisar vídeos, selecionar momentos, editar cortes, gerar legendas, preparar formatos de publicação e organizar fluxos de postagem.</p>

        <h2>3. Responsabilidade pelo conteúdo</h2>
        <p>O usuário é responsável pelos vídeos, imagens, áudios e demais materiais que enviar, editar ou publicar utilizando o CortaAI e declara possuir os direitos e autorizações necessários para utilizá-los.</p>

        <h2>4. Uso permitido</h2>
        <p>O serviço não deve ser utilizado para atividades ilegais, violação de direitos de terceiros, fraude, abuso de plataformas ou outras finalidades proibidas pelas leis aplicáveis.</p>

        <h2>5. Integrações externas</h2>
        <p>Recursos conectados ao TikTok, Instagram, YouTube ou outros serviços dependem também das regras, disponibilidade, limites e permissões dessas plataformas.</p>

        <h2>6. Automação de publicação</h2>
        <p>Quando uma publicação automática for configurada, ela será executada de acordo com as opções e permissões fornecidas pelo usuário. O usuário continua responsável pelo conteúdo publicado em suas contas.</p>

        <h2>7. Processamento e resultados</h2>
        <p>Recursos de análise e inteligência artificial auxiliam na seleção de cortes, mas não garantem desempenho, alcance, engajamento ou viralização de qualquer conteúdo.</p>

        <h2>8. Disponibilidade</h2>
        <p>O CortaAI pode passar por manutenção, atualizações ou interrupções técnicas. Não é garantida disponibilidade ininterrupta de todos os recursos.</p>

        <h2>9. Alterações do serviço e destes termos</h2>
        <p>Funcionalidades e estes termos poderão ser atualizados por motivos de manutenção, segurança, evolução do produto ou mudanças legais. A versão publicada no site será considerada a versão vigente.</p>
      </div>
    </div>
  )
}
