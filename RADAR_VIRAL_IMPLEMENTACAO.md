# Radar Viral Premium — implementação

Branch de trabalho: `work/radar-viral-premium-20260917`

## Objetivo

Transformar a área Viral do CortaAI em uma biblioteca premium automática de assuntos e vídeos em alta, mantendo o fluxo existente de projetos e processamento.

## O que foi implementado

### 1. Nova área `Em Alta`

Rota protegida: `/radar`

Arquivo principal: `src/pages/Radar.tsx`

A interface inclui:

- cards premium com thumbnail;
- ViralScore;
- categoria;
- status de tendência;
- visualizações e volume de busca quando disponíveis;
- filtros `Todos`, `Futebol`, `Games`, `Notícias`, `Podcasts` e `Entretenimento`;
- ordenação por `Mais quentes`, `Novos` e `Hoje`;
- busca por título, canal e assunto;
- modal de detalhes;
- preview incorporado para vídeos do YouTube;
- painel administrativo do piloto automático;
- botão para executar o Radar manualmente;
- limpeza de itens expirados;
- pausa/ativação do Radar automático.

Estilos: `src/pages/Radar.css`.

### 2. Motor automático do Radar

Arquivo: `worker/radar_api.py`

Serviço local: porta `8001`.

Funções principais:

- consulta Google Trends RSS Brasil;
- consulta opcional de vídeos populares via YouTube Data API;
- classificação automática em categorias;
- deduplicação;
- ViralScore de 0 a 99;
- curadoria opcional com Gemini;
- geração de headline curta pela curadoria;
- expiração automática;
- limite de itens ativos;
- persistência local em JSON;
- scheduler em segundo plano;
- lock para impedir duas varreduras simultâneas;
- endpoints protegidos por sessão Supabase;
- ações administrativas restritas a `owner`/`admin`.

### 3. Providers

#### Google Trends

Funciona sem chave adicional.

#### YouTube

Opcional. Usa o endpoint `videos.list` com `chart=mostPopular`, evitando fazer uma busca cara por assunto em cada ciclo.

Variável:

```env
YOUTUBE_DATA_API_KEY=
```

#### Gemini

Se o CortaAI já tiver `GEMINI_API_KEY`, o Radar usa a IA como curadora editorial para:

- revisar categoria;
- sugerir headline;
- gerar uma nota de qualidade complementar;
- ajustar parcialmente o ViralScore.

Sem Gemini, o sistema continua funcionando com regras locais.

### 4. Integração com o processamento existente

Para cards do YouTube, o botão `Cortar agora` usa o fluxo já existente do CortaAI:

1. cria projeto;
2. importa o vídeo via API atual;
3. cria o registro do vídeo;
4. cria job com configurações padrão;
5. encaminha para a tela de processamento;
6. o worker existente encontra os melhores momentos;
7. o CortaScore continua sendo calculado pelo pipeline atual.

Configuração padrão do Radar:

- 5 cortes;
- 45 segundos;
- formato 9:16;
- modo `best`;
- legendas ligadas.

O Radar não substitui o CortaScore. `ViralScore` mede força do assunto/vídeo; `CortaScore` continua medindo o trecho escolhido pelo motor do CortaAI.

### 5. Inicialização

`iniciar_cortaai.ps1` foi atualizado para iniciar:

- API principal: `127.0.0.1:8000`;
- Radar Viral: `127.0.0.1:8001`;
- Engine/Watchdog;
- Vite: `5173`.

O Vite ganhou proxy:

```text
/cortaai-radar -> http://127.0.0.1:8001
```

Isso permite que a área Em Alta funcione também pelo mesmo frontend/túnel usado pelo CortaAI.

### 6. Armazenamento e limpeza

Diretório padrão:

```text
D:\CortaAI\radar
```

Arquivos:

- `items.json`;
- `settings.json`;
- `status.json`.

Por padrão:

- varredura a cada 60 minutos;
- máximo de 100 itens ativos;
- até 24 novos itens por ciclo;
- expiração em 48 horas;
- itens usados preservam somente metadados do Radar;
- nenhuma mídia pesada é baixada pelo Radar em segundo plano.

Isso evita encher disco e mantém o modelo `lazy render` do CortaAI.

## Variáveis novas

Adicionar ao `worker/.env` quando desejar cards completos do YouTube:

```env
YOUTUBE_DATA_API_KEY=
CORTAAI_RADAR_DIR=D:\CortaAI\radar
```

Google Trends não precisa de chave.

Gemini reutiliza as variáveis existentes:

```env
CORTAAI_AI_PROVIDER=gemini
GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.7-flash
```

## Endpoints do Radar

```text
GET  /health
GET  /radar/items
GET  /radar/status
POST /radar/items/{id}/use
POST /radar/run
POST /radar/cleanup
PUT  /radar/settings
```

## Arquivos criados

- `worker/radar_api.py`
- `src/pages/Radar.tsx`
- `src/pages/Radar.css`
- `src/services/radarApi.ts`
- `.github/workflows/radar-ci.yml`
- `RADAR_VIRAL_IMPLEMENTACAO.md`

## Arquivos modificados

- `src/App.tsx`
- `src/layouts/AppLayout.tsx`
- `vite.config.ts`
- `iniciar_cortaai.ps1`
- `worker/.env.example`

## O que ainda precisa ser validado no PC Windows

O GitHub não possui o `.env`, banco real nem arquivos locais do CortaAI. Portanto, antes de mesclar a branch na `main`, testar no PC com o ambiente real:

```powershell
git checkout work/radar-viral-premium-20260917
npm install
npm run build

cd worker
.\.venv\Scripts\python.exe -m py_compile radar_api.py
.\.venv\Scripts\python.exe -m uvicorn radar_api:app --host 127.0.0.1 --port 8001
```

Em outra janela:

```powershell
Invoke-RestMethod http://127.0.0.1:8001/health
```

Resultado esperado:

```json
{"ok":true,"service":"cortaai-radar"}
```

Depois iniciar o CortaAI normalmente e abrir:

```text
http://localhost:5173/radar
```

## Teste funcional recomendado

1. entrar no CortaAI;
2. abrir `Em Alta`;
3. confirmar que o Radar executa automaticamente;
4. confirmar que aparecem tendências do Google;
5. configurar `YOUTUBE_DATA_API_KEY`;
6. executar `Radar agora`;
7. confirmar cards com thumbnails e preview do YouTube;
8. clicar `Cortar agora` em um conteúdo que possa ser utilizado;
9. confirmar criação do projeto;
10. confirmar importação;
11. confirmar job na fila;
12. confirmar geração dos cortes;
13. confirmar CortaScore nos resultados;
14. testar `Limpar expirados`;
15. testar pausar/ativar piloto automático.

## Observação de direitos

O Radar identifica tendências e fontes públicas. O botão de processamento deve ser usado para conteúdo próprio, autorizado ou licenciado para reutilização. O sistema não baixa automaticamente todos os vídeos encontrados; o download pesado só acontece depois da ação do usuário.

## Próximas evoluções

Após validação desta primeira versão:

- pré-processamento automático de fontes próprias/licenciadas;
- previews 9:16 gerados em background;
- CortaScore antecipado de candidatos autorizados;
- histórico real de desempenho por plataforma;
- aprendizado do ViralScore com retenção e visualizações dos vídeos publicados;
- novos providers de tendências;
- painel avançado de limites de cache, concorrência e horários.
