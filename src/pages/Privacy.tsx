import { Link } from 'react-router-dom'

export default function Privacy() {
  return (
    <div className="page narrow public-legal-page">
      <div className="public-legal-top">
        <Link to="/" className="public-legal-brand">
          <span className="public-legal-brand-mark">C</span>
          <span>Corta<strong>AI</strong></span>
        </Link>
        <Link to="/" className="btn-soft">← Voltar ao início</Link>
      </div>

      <h1>Política de Privacidade</h1>

      <div className="panel">
        <p><strong>Última atualização:</strong> setembro de 2026</p>

        <h2>1. Sobre o CortaAI</h2>
        <p>O CortaAI é uma plataforma de análise e edição de vídeos que ajuda a selecionar momentos, preparar cortes, gerar legendas e organizar conteúdo para publicação em redes sociais.</p>

        <h2>2. Dados que podemos tratar</h2>
        <p>Podemos tratar informações de conta e autenticação, arquivos de vídeo enviados pelo usuário, configurações de edição, dados técnicos de uso e informações necessárias para integrações que o próprio usuário autorizar.</p>

        <h2>3. Como usamos os dados</h2>
        <p>Usamos essas informações para fornecer as funcionalidades do CortaAI, processar vídeos, manter a conta do usuário, executar recursos solicitados, proteger o serviço e viabilizar integrações autorizadas.</p>

        <h2>4. Vídeos e arquivos</h2>
        <p>Os vídeos enviados são utilizados para executar as funcionalidades solicitadas pelo usuário. O CortaAI não adquire propriedade sobre o conteúdo enviado.</p>

        <h2>5. Integrações com terceiros</h2>
        <p>Quando o usuário conecta serviços como TikTok, Instagram ou YouTube, o CortaAI pode utilizar as permissões autorizadas exclusivamente para executar ações solicitadas pelo próprio usuário.</p>

        <h2>6. Provedores necessários ao serviço</h2>
        <p>Algumas informações podem ser processadas por provedores necessários ao funcionamento do produto, como serviços de autenticação, armazenamento, infraestrutura e inteligência artificial. O CortaAI não vende dados pessoais.</p>

        <h2>7. Segurança</h2>
        <p>Adotamos medidas técnicas e organizacionais para reduzir riscos de acesso não autorizado, exposição ou uso indevido de informações.</p>

        <h2>8. Exclusão e revogação</h2>
        <p>O usuário pode excluir projetos pelo próprio produto quando essa opção estiver disponível e pode revogar permissões de integrações diretamente nas plataformas conectadas. Outras solicitações relacionadas a dados poderão ser atendidas pelos canais oficiais disponibilizados pelo CortaAI.</p>

        <h2>9. Alterações</h2>
        <p>Esta política poderá ser atualizada quando funcionalidades, integrações, infraestrutura ou requisitos legais forem alterados.</p>
      </div>
    </div>
  )
}
