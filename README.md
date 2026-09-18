# CortaAI

CortaAI é uma aplicação para importar vídeos, encontrar automaticamente os melhores momentos e preparar cortes verticais.

## Componentes atuais

- Frontend React + Vite
- API local FastAPI na porta 8000
- Engine de processamento com FFmpeg + faster-whisper
- Radar Viral na porta 8001
- Supabase para autenticação e dados
- Smart Reframe, editor, timeline e agendador

## Iniciar no Windows

No PowerShell:

```powershell
cd D:\CortaAI\projeto-radar
powershell -ExecutionPolicy Bypass -File .\iniciar_cortaai.ps1
```

O script reutiliza os serviços do próprio CortaAI quando eles já estão ativos e não finaliza processos genéricos.

Frontend:

```text
http://localhost:5173/
```

Health checks:

```text
http://127.0.0.1:8000/health
http://127.0.0.1:8001/health
```

## Configuração

Copie `worker/.env.example` para `worker/.env` e configure as chaves necessárias somente no ambiente local/servidor. Não versione `worker/.env`.

O Radar usa Google Trends como sinal de tendência e vídeos reais do YouTube como biblioteca visível. A chave `YOUTUBE_DATA_API_KEY` habilita a coleta automática e a busca manual.
