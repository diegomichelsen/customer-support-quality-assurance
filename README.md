# 🎧 Auditoria de Atendimento com IA (triagem + RAG + agente auditor)

**Auditoria de atendimento com IA que avalia todas as conversas, aponta a infração com evidência e calcula a nota em código.**

[![Auditoria](https://github.com/diegomichelsen/customer-support-quality-assurance/actions/workflows/auditoria.yml/badge.svg)](https://github.com/diegomichelsen/customer-support-quality-assurance/actions/workflows/auditoria.yml)
[![Testes](https://github.com/diegomichelsen/customer-support-quality-assurance/actions/workflows/testes.yml/badge.svg)](https://github.com/diegomichelsen/customer-support-quality-assurance/actions/workflows/testes.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Testes](https://img.shields.io/badge/testes-42%20passando-2ea44f)
![n8n](https://img.shields.io/badge/n8n-orquestração-EA4B71?logo=n8n&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-compose-2496ED?logo=docker&logoColor=white)
![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Claude](https://img.shields.io/badge/Claude-D97757?logo=claude&logoColor=white)
![RAG](https://img.shields.io/badge/RAG-0F766E)
![Slack](https://img.shields.io/badge/Slack-4A154B)

👉 **[Demo ao vivo](https://diegomichelsen.github.io/customer-support-quality-assurance/)** · [Simulador](https://diegomichelsen.github.io/customer-support-quality-assurance/simulador.html) · [Arquitetura](docs/arquitetura.md) · [Regras e resultados](docs/regras.md) · [Operação](docs/operacao.md)

![Demonstração: Simulador rodando a auditoria passo a passo e o lote completo](docs/demo.gif)

> **EN** · Automated QA for support conversations: triage, RAG over quality rules and an auditor agent that cites evidence, with scores computed in code and averaged per agent. All demo data is fictional.

## 🔎 Problema

A monitoria manual audita uma amostra pequena, leva dias para devolver feedback e varia de monitor para monitor. Infrações graves, como pedido de senha, aparecem tarde.

## 💡 Solução

- **Cobertura total:** toda conversa passa por triagem, RAG e auditor.
- **Evidência em cada infração:** regra, turno e trecho citados.
- **Nota calculada em código:** o modelo aponta a falha; a penalidade vem da regra cadastrada.
- **Justo com o analista:** falas do bot e da IA são contexto, não infração.
- **Simulador no navegador:** o mesmo motor, com paridade testada contra o Python.

## 📊 Resultados

60 conversas fictícias, no modo simulado:

| Indicador | Resultado |
|---|---|
| Conversas auditadas | **60 de 60** |
| Acerto contra o gabarito plantado | **66 de 66** infrações, 0 falso positivo |
| Nota média | **7,93** |
| Testes automatizados | **42** |

Tabela completa em [docs/regras.md](docs/regras.md).

## 🏗️ Arquitetura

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

Camadas, arquivos e decisões de qualidade em [docs/arquitetura.md](docs/arquitetura.md).

## 🚀 Como rodar

```bash
git clone https://github.com/diegomichelsen/customer-support-quality-assurance.git
cd customer-support-quality-assurance
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m src.auditoria     # auditoria completa e painel
pytest                      # testes
```

O painel fica em `docs/index.html` e funciona offline. Para subir a API com o n8n, use `docker compose up --build`. Configuração e publicação em [docs/operacao.md](docs/operacao.md).

## 📚 Documentação

| Documento | Conteúdo |
|---|---|
| [Arquitetura](docs/arquitetura.md) | camadas, estrutura do repositório, qualidade e confiabilidade |
| [Regras e resultados](docs/regras.md) | regras de negócio, critérios e resultados completos |
| [Operação](docs/operacao.md) | instalação, configuração, publicação e caminho até a produção |
| [Especificação funcional](docs/especificacao.md) | requisitos e escopo completos |
| [Contexto](docs/contexto.md) | o problema em detalhe e a visão geral (PT e EN) |
| [Segurança](SECURITY.md) | como avisar uma falha e o que protege o projeto |
| [Como contribuir](CONTRIBUTING.md) | ambiente, verificações e padrão de commits |
| [Changelog](CHANGELOG.md) | histórico de mudanças |

## 🗺️ Roadmap

- [x] Ingestão, triagem, RAG, agente auditor, nota e score por analista
- [x] API por etapas e workflows n8n importados no Docker
- [x] Painel, Excel, alerta, logs e CI diário
- [x] Simulador interativo no navegador (passo a passo e lote)
- [ ] Pilar de Compliance separado do de Qualidade (nota geral = média dos dois)
- [ ] Auditar também as respostas do bot e da IA
- [ ] Contestação do analista com revisão humana abaixo de 60% de confiança
- [ ] Persistir auditorias no PostgreSQL com histórico de versões
- [ ] Justificativa de CSAT baixo e abono

## 👤 Licença e autor

Distribuído sob a licença [MIT](LICENSE). Conversas, clientes e analistas são fictícios.

**Diego Michelsen** · [Portfólio](https://diegomichelsen.github.io/) · [LinkedIn](https://www.linkedin.com/in/diegomichelsen/)
