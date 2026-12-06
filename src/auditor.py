"""
Etapa 3b/4 · Agente auditor e nota.

O auditor recebe a conversa, a triagem e as regras recuperadas pelo RAG e devolve as infrações.
A nota é calculada em código (nunca pelo modelo), a partir da severidade cadastrada na regra:

    nota = max(0, 10 - soma das penalidades)       baixa 1 · média 2 · grave 3 · muito grave 10

- Cada regra conta no máximo uma vez por conversa (sem penalidade em dobro pela mesma falha).
- Uma infração muito grave zera a nota.
- Só são auditadas as mensagens do analista humano; bot e IA entram como contexto.

Modo IA: Claude avalia a transcrição contra as regras recuperadas (saída estruturada).
Modo simulado: cada regra tem um detector determinístico (padrão, ausência ou tempo).
"""

from __future__ import annotations

import re
from datetime import datetime

from src import llm
from src.triagem import normalizar, transcricao

PESOS_PADRAO = {"baixa": 1, "media": 2, "grave": 3, "muito_grave": 10}
NOTA_MAXIMA = 10
ROTULO_SEVERIDADE = {"baixa": "baixa", "media": "média", "grave": "grave", "muito_grave": "muito grave"}


# ---------------------------------------------------------------- nota

def calcular_nota(infracoes: list[dict], pesos: dict = PESOS_PADRAO) -> float:
    por_regra = {i["regra_id"]: i["severidade"] for i in infracoes}  # uma penalidade por regra
    desconto = sum(pesos[s] for s in por_regra.values())
    return float(max(0, NOTA_MAXIMA - desconto))


# ---------------------------------------------------------------- detectores (modo simulado)

def _hora(m: dict) -> datetime:
    return datetime.fromisoformat(m["created_at"].replace("Z", "+00:00"))


def _bate(padroes: list[str], texto: str) -> re.Match | None:
    alvo = normalizar(texto)
    for p in padroes:
        achou = re.search(normalizar(p), alvo)
        if achou:
            return achou
    return None


def detectar(regra: dict, conversa: dict, triagem: dict) -> dict | None:
    """Devolve a infração (com evidência) ou None."""
    msgs = conversa.get("messages", [])
    do_analista = [m for m in msgs if m["author_type"] == "human_agent"]
    if not do_analista:
        return None
    det = regra["deteccao"]

    if regra.get("condicao") == "sentimento_negativo" and triagem["sentimento"]["geral"] != "negativo":
        return None

    if det["tipo"] == "padrao":
        for m in do_analista:
            if _bate(det["padroes"], m["body"]):
                return {"turno": m["sequence"], "evidencia": m["body"]}
    elif det["tipo"] == "ausencia":
        alvo = do_analista[:1] if det.get("escopo") == "primeira_mensagem_analista" else do_analista
        if not any(_bate(det["padroes"], m["body"]) for m in alvo):
            return {"turno": alvo[0]["sequence"], "evidencia": alvo[0]["body"] if len(alvo) == 1 else
                    "Nenhuma mensagem do analista contém o comportamento esperado."}
    elif det["tipo"] == "tempo":
        limite = det["limite_minutos"] * 60
        inicio = msgs.index(do_analista[0])
        for anterior, atual in zip(msgs[inicio:], msgs[inicio + 1:]):
            if atual["author_type"] == "human_agent":
                espera = (_hora(atual) - _hora(anterior)).total_seconds()
                if espera > limite:
                    return {"turno": atual["sequence"],
                            "evidencia": f"{espera / 60:.0f} min sem resposta (turno {anterior['sequence']} → {atual['sequence']})"}
    return None


def auditar_simulado(conversa: dict, triagem: dict, regras: list[dict]) -> list[dict]:
    infracoes = []
    for r in regras:
        achado = detectar(r, conversa, triagem)
        if achado:
            infracoes.append({"regra_id": r["id"], **achado, "justificativa": r["criterio_infracao"]})
    return infracoes


# ---------------------------------------------------------------- auditor com Claude

SCHEMA_AUDITORIA = {
    "type": "object",
    "properties": {
        "infracoes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "regra_id": {"type": "string"},
                    "turno": {"type": "integer"},
                    "evidencia": {"type": "string", "description": "trecho literal da transcrição"},
                    "justificativa": {"type": "string"},
                },
                "required": ["regra_id", "turno", "evidencia", "justificativa"],
                "additionalProperties": False,
            },
        },
        "parecer": {"type": "string", "description": "duas frases sobre a qualidade do atendimento do analista"},
    },
    "required": ["infracoes", "parecer"],
    "additionalProperties": False,
}

SISTEMA_AUDITOR = (
    "Você é o auditor da monitoria de qualidade de atendimento. Avalie SOMENTE as mensagens do Analista; "
    "mensagens do Bot e da IA são contexto. Use apenas as regras fornecidas. Para cada regra violada, devolva "
    "o id, o turno, um trecho literal como evidência e a justificativa. Na dúvida, não aponte infração. "
    "Não atribua nota: ela é calculada pelo sistema a partir da severidade da regra."
)


def _prompt_auditor(conversa: dict, triagem: dict, regras: list[dict]) -> str:
    regras_txt = "\n".join(f"- {r['id']} · {r['nome']} ({r['severidade']}): {r['descricao']} "
                           f"Infração quando: {r['criterio_infracao']}" for r in regras)
    contexto = (f"Case: {triagem['case']} · Intenção: {triagem['intencao_principal']} · "
                f"Sentimento do cliente: {triagem['sentimento']['geral']} ({triagem['sentimento']['tendencia']}) · "
                f"Risco: {triagem['risco']}")
    return f"<triagem>\n{contexto}\n</triagem>\n<regras>\n{regras_txt}\n</regras>\n<transcricao>\n{transcricao(conversa)}\n</transcricao>"


def auditar_ia(conversa: dict, triagem: dict, regras: list[dict]) -> tuple[list[dict], str]:
    r = llm.chamar_claude(SISTEMA_AUDITOR, _prompt_auditor(conversa, triagem, regras), SCHEMA_AUDITORIA)
    validas = {x["id"] for x in regras}
    return [i for i in r["infracoes"] if i["regra_id"] in validas], r["parecer"]


# ---------------------------------------------------------------- etapa completa

def auditar(conversa: dict, triagem: dict, regras: list[dict], pesos: dict = PESOS_PADRAO) -> dict:
    modo, parecer = "simulado", ""
    if llm.ia_habilitada():
        try:
            brutas, parecer = auditar_ia(conversa, triagem, regras)
            modo = "ia"
        except Exception as erro:  # noqa: BLE001 - degradação segura
            llm.log.warning("Auditor por IA falhou em %s (%s); usando modo simulado", conversa.get("id"), erro)
            brutas = auditar_simulado(conversa, triagem, regras)
    else:
        brutas = auditar_simulado(conversa, triagem, regras)

    por_id = {r["id"]: r for r in regras}
    infracoes, vistas = [], set()
    for i in brutas:
        if i["regra_id"] in vistas:
            continue
        vistas.add(i["regra_id"])
        r = por_id[i["regra_id"]]
        infracoes.append({**i, "regra": r["nome"], "categoria": r["categoria"], "severidade": r["severidade"],
                          "penalidade": pesos[r["severidade"]]})

    nota = calcular_nota(infracoes, pesos)
    if not parecer:
        parecer = ("Atendimento sem infrações nas regras avaliadas." if not infracoes else
                   "Infrações: " + "; ".join(f"{i['regra']} ({ROTULO_SEVERIDADE[i['severidade']]})" for i in infracoes) + ".")
    analista = conversa.get("assignee") or {}
    return {
        "conversa_id": conversa["id"],
        "analista_id": analista.get("id"),
        "analista": analista.get("name"),
        "nota": nota,
        "infracoes": infracoes,
        "regras_consultadas": [{"id": r["id"], "nome": r["nome"], "motivo": r.get("motivo"), "relevancia": r.get("relevancia")}
                               for r in regras],
        "parecer": parecer,
        "modo": modo,
    }


def media_por_analista(auditorias: list[dict]) -> list[dict]:
    """Score de cada analista: média simples das notas das conversas auditadas."""
    grupos: dict[str, list[dict]] = {}
    for a in auditorias:
        grupos.setdefault(a["analista_id"] or "sem_analista", []).append(a)
    ranking = []
    for analista_id, itens in grupos.items():
        notas = [a["nota"] for a in itens]
        sev = {s: 0 for s in PESOS_PADRAO}
        regras: dict[str, int] = {}
        for a in itens:
            for i in a["infracoes"]:
                sev[i["severidade"]] += 1
                regras[i["regra"]] = regras.get(i["regra"], 0) + 1
        ranking.append({
            "analista_id": analista_id,
            "analista": itens[0]["analista"] or analista_id,
            "conversas": len(itens),
            "media": round(sum(notas) / len(notas), 2),
            "minima": min(notas),
            "notas_10": sum(n == NOTA_MAXIMA for n in notas),
            "infracoes": sum(sev.values()),
            "por_severidade": sev,
            "regra_mais_frequente": max(regras, key=regras.get) if regras else None,
        })
    return sorted(ranking, key=lambda r: (-r["media"], r["analista"]))
