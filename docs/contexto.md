# Contexto do projeto

[← Voltar ao README](../README.md)

## Visão geral

**PT-BR:** Automação da monitoria de qualidade: cada conversa passa por triagem (intenção, case, sentimento), recupera as regras de qualidade aplicáveis (RAG) e é auditada por um agente que aponta infrações com evidência. A nota começa em 10 e perde 1, 2, 3 ou 10 pontos por severidade. O score do analista é a média das notas.

**EN:** Automated QA for customer-support conversations: each transcript (customer, bot, AI and human agent turns) is triaged, matched against a quality-rules knowledge base (RAG) and audited by an AI agent that scores it from 10 down, then averaged per agent. Demo data is fictional.

**Simulador interativo:** escolha uma conversa, edite as falas ou plante uma infração (pedir senha, prometer prazo, jargão, demora…) e rode a auditoria passo a passo: validação → triagem → RAG → agente auditor → nota → score do analista. Também roda o lote inteiro e confere, conversa a conversa, que o resultado é igual ao do pipeline em Python. Funciona offline, direto no navegador.

> **Dados 100% fictícios.** Conversas, clientes e analistas são gerados por `src/gerar_dados.py`. Veja [Do demo à produção](operacao.md#do-demo-à-produção).

## O problema

A monitoria manual audita uma amostra pequena das conversas, leva dias para devolver feedback e aplica os critérios de forma diferente de monitor para monitor. Com bot e IA no início do atendimento, o analista herda a conversa no meio e o monitor precisa ler tudo para saber se houve escuta ativa, empatia ou promessa indevida. O resultado é baixa cobertura, notas pouco comparáveis entre analistas e infrações graves (pedido de senha, grosseria) descobertas tarde.
