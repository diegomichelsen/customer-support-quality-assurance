# Arquitetura

[← Voltar ao README](../README.md)

## Visão geral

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

## Painel

`docs/index.html` mostra o resultado da última execução: KPIs, score por analista, distribuição por severidade e regra, fontes e entregas, tabela filtrável e log. O botão ▶ Executar agora reproduz o log real da execução.

![Painel](painel.gif)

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
└── .github/workflows/        # auditoria.yml (diária) · testes.yml (push/PR) · release.yml (versão nova)
```

## Qualidade e confiabilidade

- **42 testes** (pytest): cada faixa de desconto, deduplicação por regra, cada regra detectando sua infração, empatia condicional, tempo de resposta, bot/IA fora da auditoria, RAG (fixas + relevância), triagem, média por analista, validação de entrada, acerto de 100% contra o gabarito plantado, pipeline ponta a ponta, o encadeamento da API como o n8n faz e a paridade do motor JavaScript do simulador com o Python (80 conversas, roda com Node).
- **CI antes da execução**: no workflow diário, o pytest é gate; se falhar, nada é publicado.
- **Validação de entrada**: conversas sem analista, sem mensagens do analista, com `author_type` desconhecido ou mensagens sem texto/horário são descartadas e logadas.
- **Reprodutível**: dados gerados com seed fixa; `data/gabarito.json` guarda as infrações plantadas.
- **Sem credenciais no código**: tudo por variável de ambiente; `.env` no `.gitignore`.
- **Degradação segura**: sem `ANTHROPIC_API_KEY` roda em modo simulado; se a chamada ao Claude falhar, aquela conversa cai para o modo simulado e o job continua. Slack sem webhook vira alerta simulado.
- **Testado com Docker**: `docker compose up` sobe API e n8n, importa os dois workflows e ambos executam com sucesso (60 conversas auditadas pelo n8n).
