# Regras e resultados

[← Voltar ao README](../README.md)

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

## Resultados completos da demonstração

Execução de referência local (modo simulado, 60 conversas fictícias):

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
