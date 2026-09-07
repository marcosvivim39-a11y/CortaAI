import { Link } from 'react-router-dom'

export default function Terms() {
  return (
    <div className="page narrow">
      <Link to="/" className="btn-soft">← Voltar</Link>
      <h1>Termos de Serviço</h1>

      <div className="panel">
        <p><strong>Última atualização:</strong> setembro de 2026</p>

        <h2>1. Aceitação</h2>
        <p>Ao utilizar o CortaAI, o usuário concorda com estes Termos de Serviço.</p>

        <h2>2. Finalidade</h2>
        <p>O CortaAI fornece ferramentas para análise, edição, geração de cortes, legendas, preparação e publicação de conteúdo audiovisual.</p>

        <h2>3. Responsabilidade pelo conteúdo</h2>
        <p>O usuário é responsável pelos vídeos, imagens, áudios e demais materiais que enviar ou publicar utilizando o CortaAI e declara possuir os direitos e autorizações necessários para utilizá-los.</p>

        <h2>4. Uso permitido</h2>
        <p>O usuário não deve utilizar o serviço para atividades ilegais, invasão de direitos de terceiros, fraude, abuso de plataformas ou qualquer finalidade proibida pelas leis aplicáveis.</p>

        <h2>5. Integrações externas</h2>
        <p>Recursos conectados ao TikTok, Instagram, YouTube ou outros serviços dependem também das regras, disponibilidade e permissões dessas plataformas.</p>

        <h2>6. Automação de publicação</h2>
        <p>Quando uma publicação automática for configurada, ela ocorrerá conforme as opções e permissões fornecidas pelo usuário. O usuário continua responsável pelo conteúdo publicado em suas contas.</p>

        <h2>7. Disponibilidade</h2>
        <p>O CortaAI pode passar por manutenção, atualizações ou interrupções técnicas. Não é garantida disponibilidade ininterrupta de todos os recursos.</p>

        <h2>8. Alterações do serviço</h2>
        <p>Funcionalidades poderão ser adicionadas, modificadas ou removidas para manutenção, segurança ou evolução do produto.</p>

        <h2>9. Alterações destes termos</h2>
        <p>Estes termos poderão ser atualizados quando necessário. A versão publicada no site será considerada a versão vigente.</p>
      </div>
    </div>
  )
}
