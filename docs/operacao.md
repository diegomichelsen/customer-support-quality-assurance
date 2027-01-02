# Operação: instalar, configurar e publicar

[← Voltar ao README](../README.md)

## Rodando na sua máquina

**Com Docker (API + n8n):**

```bash
git clone https://github.com/diegomichelsen/customer-support-quality-assurance.git
cd customer-support-quality-assurance
cp .env.example .env            # opcional: ANTHROPIC_API_KEY, SLACK_WEBHOOK_URL
docker compose up --build
```

- API e documentação: http://localhost:8000/docs
- n8n: http://localhost:5678 → abra **Auditoria de atendimento · por etapas** → *Execute workflow*
- Para o agendamento diário, ative **Auditoria de atendimento · diária**.

> Os workflows são reimportados a cada `docker compose up` (mesmo id). Se editar no n8n, exporte de volta para `n8n/workflows/`.

**Só Python:**

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m src.gerar_dados          # opcional: regera as 60 conversas
python -m src.auditoria            # roda o pipeline
pytest -q                          # testes
```

Depois abra `docs/index.html` (painel) ou `docs/simulador.html` (simulador) com duplo clique (os dados vão embutidos), ou `output/auditoria.xlsx`.

**Com IA de verdade:** defina `ANTHROPIC_API_KEY` no `.env` (ou rode `ant auth login`). Triagem e auditor passam a usar o Claude (`claude-opus-5-5` por padrão) com saída estruturada e fallback no servidor em caso de recusa. O painel mostra o modo usado.

## Configuração

| Variável | Para quê | Padrão |
|---|---|---|
| `ANTHROPIC_API_KEY` | Liga triagem e auditor com Claude | vazio (modo simulado) |
| `MODELO_IA` | Modelo do Claude | `claude-opus-5-5` |
| `ESFORCO_IA` | Esforço de raciocínio (`low` a `max`) | `medium` |
| `MODO_IA` | `simulado` força o modo sem IA | `auto` |
| `RAG_TOP_K` | Máximo de regras recuperadas por relevância | `3` |
| `RAG_LIMIAR` | Relevância BM25 mínima | `4.0` |
| `FONTE_CONVERSAS` | Pasta, arquivo JSON ou URL da API | `data/conversas` |
| `DATABASE_URL` | PostgreSQL/Supabase para `GET /conversations` | vazio (arquivos locais) |
| `SLACK_WEBHOOK_URL` | Alerta de infração muito grave | vazio (simulado) |
| `REGRAS_QUALIDADE` | Base de regras | `data/regras_qualidade.json` |

## Publicação

1. **Settings → Pages**: Source **GitHub Actions**.
2. **Actions → Auditoria de atendimento → Run workflow** (depois roda a cada merge na `main` e todo dia às 07:00 de Brasília).
3. O resultado da rotina vai direto para o painel publicado. Os arquivos em `docs/` são o retrato usado offline e no Docker.
4. Opcional: **Settings → Secrets** `ANTHROPIC_API_KEY` e `SLACK_WEBHOOK_URL`.

## Do demo à produção

| Hoje (demo) | Em produção |
|---|---|
| 60 conversas fictícias em `data/conversas` | API da plataforma de atendimento ou PostgreSQL (`DATABASE_URL`) |
| Auditor em modo simulado (detectores por regra) | Claude com saída estruturada (`ANTHROPIC_API_KEY`) |
| BM25 sobre 9 regras em JSON | Base de procedimentos maior com embeddings (pgvector), mesma interface `recuperar()` |
| Gabarito plantado mede 100% de acerto | Amostra revisada por monitores humanos para medir o auditor de IA |
| Alerta simulado | Webhook do Slack/Teams |
| Execução diária no Actions e no n8n | n8n em servidor com fila e retentativas |
