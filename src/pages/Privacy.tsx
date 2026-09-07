import { Link } from 'react-router-dom'

export default function Privacy() {
  return (
    <div className="page narrow">
      <Link to="/" className="btn-soft">← Voltar</Link>
      <h1>Política de Privacidade</h1>

      <div className="panel">
        <p><strong>Última atualização:</strong> setembro de 2026</p>

        <h2>1. Sobre o CortaAI</h2>
        <p>O CortaAI é uma plataforma para análise, edição, geração de cortes e preparação de vídeos para publicação em redes sociais.</p>

        <h2>2. Dados que podemos tratar</h2>
        <p>Podemos tratar informações de conta, dados necessários para autenticação, arquivos de vídeo enviados pelo usuário, configurações de edição, dados técnicos e informações necessárias para integrações autorizadas com serviços de terceiros.</p>

        <h2>3. Como usamos os dados</h2>
        <p>Os dados são utilizados para fornecer as funcionalidades do CortaAI, processar vídeos, manter a conta do usuário, executar recursos solicitados, melhorar a segurança e permitir integrações autorizadas.</p>

        <h2>4. Vídeos e arquivos</h2>
        <p>Os vídeos enviados são utilizados apenas para executar as funcionalidades solicitadas pelo usuário. O CortaAI não adquire propriedade sobre o conteúdo enviado.</p>

        <h2>5. Integrações com terceiros</h2>
        <p>Quando o usuário conecta serviços como TikTok, Instagram ou YouTube, o CortaAI pode utilizar credenciais e permissões autorizadas exclusivamente para executar as ações solicitadas pelo próprio usuário.</p>

        <h2>6. Compartilhamento</h2>
        <p>Não vendemos dados pessoais. Informações podem ser transmitidas a provedores necessários ao funcionamento do serviço, como autenticação, armazenamento, inteligência artificial ou plataformas conectadas pelo usuário.</p>

        <h2>7. Segurança</h2>
        <p>Adotamos medidas técnicas para reduzir riscos de acesso não autorizado, exposição ou uso indevido de informações.</p>

        <h2>8. Exclusão e revogação</h2>
        <p>O usuário pode deixar de utilizar integrações conectadas e revogar permissões diretamente nas plataformas correspondentes. Solicitações relacionadas aos dados poderão ser atendidas pelos canais oficiais disponibilizados pelo CortaAI.</p>

        <h2>9. Alterações</h2>
        <p>Esta política poderá ser atualizada quando funcionalidades, integrações ou requisitos legais forem alterados.</p>
      </div>
    </div>
  )
}
