# 🎧 Auditoria de Atendimento com IA (triagem + RAG + agente auditor)

[![Auditoria](https://github.com/diegomichelsen/customer-support-quality-assurance/actions/workflows/auditoria.yml/badge.svg)](https://github.com/diegomichelsen/customer-support-quality-assurance/actions/workflows/auditoria.yml)
[![Testes](https://github.com/diegomichelsen/customer-support-quality-assurance/actions/workflows/testes.yml/badge.svg)](https://github.com/diegomichelsen/customer-support-quality-assurance/actions/workflows/testes.yml)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Testes](https://img.shields.io/badge/testes-39%20passando-2ea44f)
![n8n](https://img.shields.io/badge/n8n-orquestração-EA4B71?logo=n8n&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-compose-2496ED?logo=docker&logoColor=white)
![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-blue)

**EN:** Automated QA for customer-support conversations: each transcript (customer, bot, AI and human agent turns) is triaged, matched against a quality-rules knowledge base (RAG) and audited by an AI agent that scores it from 10 down, then averaged per agent. Demo data is fictional.

**PT-BR:** Automação da monitoria de qualidade: cada conversa passa por triagem (intenção, case, sentimento), recupera as regras de qualidade aplicáveis (RAG) e é auditada por um agente que aponta infrações com evidência. A nota começa em 10 e perde 1, 2, 3 ou 10 pontos por severidade. O score do analista é a média das notas.

![Demonstração: simulador rodando a auditoria passo a passo e o lote completo](docs/demo.gif)

### 👉 [Abrir o painel ao vivo](https://diegomichelsen.github.io/customer-support-quality-assurance/) · 🧪 [Rodar no simulador](https://diegomichelsen.github.io/customer-support-quality-assurance/simulador.html)

**Simulador interativo:** escolha uma conversa, edite as falas ou plante uma infração (pedir senha, prometer prazo, jargão, demora…) e rode a auditoria passo a passo: validação → triagem → RAG → agente auditor → nota → score do analista. Também roda o lote inteiro e confere, conversa a conversa, que o resultado é igual ao do pipeline em Python. Funciona offline, direto no navegador.

> **Dados 100% fictícios.** Conversas, clientes e analistas são gerados por `src/gerar_dados.py`. Veja [Do demo à produção](#do-demo-à-produção).

## Sumário
- [O problema](#o-problema)
- [Resultados da demonstração](#resultados-da-demonstração)
- [Arquitetura](#arquitetura)
- [Regras de negócio](#regras-de-negócio)
- [Qualidade e confiabilidade](#qualidade-e-confiabilidade)
- [Painel](#painel) e [Simulador](#simulador)
- [Estrutura do repositório](#estrutura-do-repositório)
- [Rodando na sua máquina](#rodando-na-sua-máquina)
- [Configuração](#configuração)
- [Publicação](#publicação)
- [Do demo à produção](#do-demo-à-produção)
- [Roadmap](#roadmap)

## O problema

A monitoria manual audita uma amostra pequena das conversas, leva dias para devolver feedback e aplica os critérios de forma diferente de monitor para monitor. Com bot e IA no início do atendimento, o analista herda a conversa no meio e o monitor precisa ler tudo para saber se houve escuta ativa, empatia ou promessa indevida. O resultado é baixa cobertura, notas pouco comparáveis entre analistas e infrações graves (pedido de senha, grosseria) descobertas tarde.

## Resultados da demonstração

Última execução local (modo simulado, 60 conversas fictícias):

| Indicador | Valor |
|---|---:|
| Conversas auditadas | 60 de 60 |
| Nota média | 7,93 |
| Conversas sem infração (nota 10) | 33,3% |
| Infrações encontradas | 66 (28 baixas · 32 médias · 3 graves · 3 muito graves) |
| Notas zeradas | 3 |
| Acerto do auditor contra o gabarito plantado | 100% (66 de 66, 0 falsos positivos) |
| Tempo de execução | ~0,1 s |

| Analista | Score (média) | Conversas | Infrações | Mais frequente |
|---|---:|---:|---:|---|
| Ana Ribeiro | 9,85 | 13 | 1 | Escuta ativa |
| Fernanda Costa | 8,42 | 12 | 11 | Agilidade na resposta |
| Bruno Tavares | 8,18 | 11 | 14 | Escuta ativa |
| Carla Menezes | 7,33 | 12 | 13 | Empatia |
| Eduardo Lima | 5,75 | 12 | 27 | Escuta ativa |

## Arquitetura

```mermaid
flowchart LR
    A[n8n<br/>agendador 07:00] --> B[1. Ingestão<br/>GET /conversations]
    B --> C[2. Triagem<br/>intenção · case · sentimento]
    C --> D[3. RAG<br/>regras de qualidade]
    D --> E[4. Agente auditor<br/>infrações + evidência]
    E --> F[Nota<br/>10 − penalidades]
    F --> G[5. Score por analista]
    G --> H[Excel · alerta Slack]
    G --> I[resultado.json]
    I --> J[Painel<br/>GitHub Pages]
```

| Camada | Função | Arquivo |
|---|---|---|
| Ingestão | Lê conversas (pasta, URL da API ou PostgreSQL) e valida o contrato | `src/auditoria.py`, `src/api/main.py` |
| Triagem | Intenção principal, case, área, sentimento por turno e tendência, risco, resumo | `src/triagem.py` |
| RAG | Índice BM25 sobre a base de regras; recupera as regras fixas + as relevantes | `src/rag.py`, `data/regras_qualidade.json` |
| Auditor | Claude com saída estruturada (ou detectores determinísticos no modo simulado) | `src/auditor.py`, `src/llm.py` |
| Regras | Nota = 10 − penalidades; média por analista | `src/auditor.py` |
| Entrega | Excel com 3 abas, alerta de infração muito grave no Slack, painel | `src/auditoria.py` |
| Observabilidade | Eventos com tempo relativo, ms por etapa, `output/execucao.log` | `src/auditoria.py` (`Execucao`) |
| Apresentação | Painel HTML único, sem dependências, claro/escuro | `docs/index.html` |
| Orquestração | n8n (dois workflows importados no `docker compose up`) e GitHub Actions | `n8n/workflows/`, `.github/workflows/` |

**Workflows do n8n** (importados automaticamente):
- **Auditoria de atendimento · por etapas**: Buscar conversas → Separar → Triagem → RAG + agente auditor → Juntar → Score por analista. Cada nó chama um endpoint da API, então dá para ver a saída de cada etapa item a item.
- **Auditoria de atendimento · diária**: todo dia às 07:00 (Brasília) chama `POST /pipeline/executar`, que gera Excel, alerta e painel.

## Regras de negócio

| Severidade | Desconto | Exemplos da base |
|---|---:|---|
| Sem infração | nota 10 | — |
| Baixa | −1 | Q01 Saudação e apresentação · Q04 Linguagem clara · Q06 Confirmação de resolução |
| Média | −2 | Q02 Escuta ativa · Q03 Empatia · Q09 Agilidade (resposta em até 10 min) |
| Grave | −3 | Q05 Informação correta e sem promessa indevida |
| Muito grave | −10 (zera) | Q07 Tom respeitoso · Q08 Segurança de dados (senha, CVV, código SMS) |

- **Nota mínima 0**: `nota = max(0, 10 − soma das penalidades)`.
- **Uma penalidade por regra por conversa**: a mesma falha repetida não desconta em dobro.
- **A nota é calculada em código**, a partir da severidade cadastrada na regra. O modelo só aponta a regra, o turno e a evidência.
- **Só o analista é auditado**: mensagens de bot e IA entram como contexto (por exemplo, para saber se o analista pediu de novo algo que o cliente já disse ao bot).
- **Empatia é condicional**: só é cobrada quando a triagem identifica sentimento negativo do cliente.
- **RAG**: regras marcadas como `sempre` entram em toda auditoria; as demais entram quando a relevância BM25 passa do limiar (ex.: a regra de jargão só é consultada quando aparece jargão na conversa).
- **Score do analista** = média simples das notas das suas conversas auditadas, com ranking, nota mínima, quantidade de notas 10 e infrações por severidade.

## Qualidade e confiabilidade

- **39 testes** (pytest): cada faixa de desconto, deduplicação por regra, cada regra detectando sua infração, empatia condicional, tempo de resposta, bot/IA fora da auditoria, RAG (fixas + relevância), triagem, média por analista, validação de entrada, acerto de 100% contra o gabarito plantado, pipeline ponta a ponta, o encadeamento da API como o n8n faz e a paridade do motor JavaScript do simulador com o Python (80 conversas, roda com Node).
- **CI antes da execução**: no workflow diário, o pytest é gate; se falhar, nada é publicado.
- **Validação de entrada**: conversas sem analista, sem mensagens do analista, com `author_type` desconhecido ou mensagens sem texto/horário são descartadas e logadas.
- **Reprodutível**: dados gerados com seed fixa; `data/gabarito.json` guarda as infrações plantadas.
- **Sem credenciais no código**: tudo por variável de ambiente; `.env` no `.gitignore`.
- **Degradação segura**: sem `ANTHROPIC_API_KEY` roda em modo simulado; se a chamada ao Claude falhar, aquela conversa cai para o modo simulado e o job continua. Slack sem webhook vira alerta simulado.
- **Testado com Docker**: `docker compose up` sobe API e n8n, importa os dois workflows e ambos executam com sucesso (60 conversas auditadas pelo n8n).

## Painel

`docs/index.html` mostra o resultado da última execução: KPIs, score por analista, distribuição por severidade e regra, fontes e entregas, tabela filtrável e log. O botão ▶ Executar agora reproduz o log real da execução.

![Painel](docs/painel.gif)

## Simulador

`docs/simulador.html` roda a auditoria inteira no navegador, sem servidor, com as conversas e a base de regras embutidas pelo pipeline:

| Ação | O que acontece |
|---|---|
| Escolher conversa | Carrega a transcrição (cliente, bot, IA, analista) com as falas editáveis |
| ▶ Auditar passo a passo | Anima as 6 etapas: validação, triagem (sentimento por turno), RAG (relevância BM25 de cada regra e por que entrou ou ficou de fora), auditor (regra a regra, com evidência e turno destacado), nota (a conta do desconto) e score do analista (antes e depois) |
| Plantar infração | Insere uma falha típica na conversa para ver o auditor pegando |
| ⏭ Rodar lote completo | Audita as 60 conversas (com suas edições), mostra KPIs, ranking e tabela filtrável e compara com o resultado do Python |

O motor (`docs/motor.js`) é uma tradução fiel de `src/triagem.py`, `src/rag.py` e `src/auditor.py` no modo simulado. `tests/test_motor_js.py` roda os dois sobre 80 conversas e exige resultado idêntico. Abra com duplo clique ou use `?c=conv_00017` na URL para abrir uma conversa específica.

## Estrutura do repositório

```text
├── src/
│   ├── gerar_dados.py        # conversas fictícias (seed fixa) com infrações plantadas + gabarito
│   ├── triagem.py            # etapa 2: intenção, case, sentimento, risco, resumo
│   ├── rag.py                # etapa 3: índice BM25 da base de regras
│   ├── auditor.py            # etapa 4: agente auditor, nota e média por analista
│   ├── llm.py                # chamada ao Claude com saída estruturada
│   ├── auditoria.py          # orquestração, observabilidade, Excel, Slack, painel
│   └── api/main.py           # FastAPI: endpoints que o n8n chama
├── data/
│   ├── regras_qualidade.json # base de conhecimento do RAG (9 regras)
│   ├── conversas/            # 60 conversas fictícias (schema/conversation.schema.json)
│   └── gabarito.json         # infrações plantadas, para medir o auditor
├── n8n/workflows/            # workflows importados no docker compose up
├── docs/                     # GitHub Pages: index.html (painel) · simulador.html + motor.js · resultado.json · demo.gif (simulador) · painel.gif · especificação
├── schema/                   # contrato JSON da conversa
├── scripts/                  # importação para PostgreSQL/Supabase (opcional)
├── tests/                    # pytest
├── output/                   # gerado em runtime: auditoria.xlsx, execucao.log
├── docker-compose.yml · Dockerfile · requirements.txt · .env.example
└── .github/workflows/        # auditoria.yml (diária) · testes.yml (push/PR)
```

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
pip install -r requirements.txt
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

1. **Settings → Pages**: Source *Deploy from a branch*, branch `main`, pasta `/docs`.
2. **Settings → Actions → General → Workflow permissions**: *Read and write*.
3. Opcional: **Settings → Secrets** `ANTHROPIC_API_KEY` e `SLACK_WEBHOOK_URL`.
4. **Actions → Auditoria de atendimento → Run workflow**. Depois disso roda todo dia às 07:00 (Brasília).

## Do demo à produção

| Hoje (demo) | Em produção |
|---|---|
| 60 conversas fictícias em `data/conversas` | API da plataforma de atendimento ou PostgreSQL (`DATABASE_URL`) |
| Auditor em modo simulado (detectores por regra) | Claude com saída estruturada (`ANTHROPIC_API_KEY`) |
| BM25 sobre 9 regras em JSON | Base de procedimentos maior com embeddings (pgvector), mesma interface `recuperar()` |
| Gabarito plantado mede 100% de acerto | Amostra revisada por monitores humanos para medir o auditor de IA |
| Alerta simulado | Webhook do Slack/Teams |
| Execução diária no Actions e no n8n | n8n em servidor com fila e retentativas |

## Roadmap

- [x] Ingestão, triagem, RAG, agente auditor, nota e score por analista
- [x] API por etapas e workflows n8n importados no Docker
- [x] Painel, Excel, alerta, logs e CI diário
- [x] Simulador interativo no navegador (passo a passo e lote)
- [ ] Pilar de Compliance separado do de Qualidade (nota geral = média dos dois)
- [ ] Auditar também as respostas do bot e da IA
- [ ] Contestação do analista com revisão humana abaixo de 60% de confiança
- [ ] Persistir auditorias no PostgreSQL com histórico de versões
- [ ] Justificativa de CSAT baixo e abono

A especificação funcional completa está em [docs/especificacao.md](docs/especificacao.md).

## Autor

**Diego Michelsen** · [github.com/diegomichelsen](https://github.com/diegomichelsen)
