"""
Etapa 2 · Triagem: dá contexto à conversa antes da auditoria.

Saída (mesmo formato nos dois modos):
    intencao_principal, case, area, sentimento (geral, inicial, final, tendencia, por_turno),
    participantes, houve_transbordo, risco, resumo, modo

Modo IA: Claude classifica a transcrição com saída estruturada.
Modo simulado: palavras-chave + léxico de sentimento (determinístico, sem custo).
"""

from __future__ import annotations

import re
import unicodedata

from src import llm

ROTULOS = {"customer": "Cliente", "bot": "Bot", "ai_agent": "IA", "human_agent": "Analista", "system": "Sistema"}

# intenção → (case, área de negócio, palavras-chave)
INTENCOES = {
    "saque": ("Saque não recebido", "Financeiro", ["saque", "sacar", "retirada"]),
    "deposito": ("Depósito não creditado", "Financeiro", ["deposito", "pix", "saldo"]),
    "estorno": ("Cobrança em duplicidade / estorno", "Financeiro", ["estorno", "cobrado", "cobranca", "duas vezes"]),
    "cadastro": ("Validação de cadastro", "Operações", ["cadastro", "documento", "validacao"]),
    "acesso": ("Acesso à conta", "Produto", ["senha", "acesso", "login", "recuperacao"]),
}

NEGATIVAS = ["absurdo", "irritad", "pessimo", "frustrad", "demora", "nao resolve", "nao resolveu", "ja expliquei",
             "reclame aqui", "procon", "horrivel", "cansad"]
POSITIVAS = ["obrigad", "perfeito", "otimo", "excelente", "resolvido", "valeu"]


def normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", sem_acento.lower()).strip()


def transcricao(conversa: dict) -> str:
    """Transcrição legível, uma linha por turno: [seq] Autor (hh:mm): texto."""
    linhas = []
    for m in conversa.get("messages", []):
        hora = (m.get("created_at") or "")[11:16]
        linhas.append(f"[{m['sequence']:02d}] {ROTULOS.get(m['author_type'], m['author_type'])} ({hora}): {m['body']}")
    return "\n".join(linhas)


def sentimento_texto(texto: str) -> float:
    t = normalizar(texto)
    score = sum(t.count(p) for p in POSITIVAS) - sum(t.count(n) for n in NEGATIVAS)
    return max(-1.0, min(1.0, score / 2))


def rotulo(score: float) -> str:
    return "negativo" if score < 0 else "positivo" if score > 0 else "neutro"


def triagem_simulada(conversa: dict) -> dict:
    msgs = conversa.get("messages", [])
    do_cliente = [m for m in msgs if m["author_type"] == "customer"]
    texto_cliente = normalizar(" ".join(m["body"] for m in do_cliente))

    pontos = {k: sum(texto_cliente.count(p) for p in v[2]) for k, v in INTENCOES.items()}
    intencao = max(pontos, key=pontos.get) if any(pontos.values()) else "outros"
    case, area = INTENCOES[intencao][:2] if intencao in INTENCOES else ("Outros assuntos", "Atendimento")

    por_turno = [{"seq": m["sequence"], "score": sentimento_texto(m["body"]), "rotulo": rotulo(sentimento_texto(m["body"]))}
                 for m in do_cliente]
    scores = [t["score"] for t in por_turno] or [0.0]
    pior = min(scores)
    geral = "negativo" if pior < 0 else rotulo(sum(scores))
    tendencia = "melhorou" if scores[-1] > scores[0] else "piorou" if scores[-1] < scores[0] else "estável"

    tipos = [m["author_type"] for m in msgs]
    participantes = {ROTULOS.get(t, t): tipos.count(t) for t in dict.fromkeys(tipos)}
    transbordo = "human_agent" in tipos and any(t in ("bot", "ai_agent") for t in tipos)
    risco = "alto" if any(p in texto_cliente for p in ("procon", "reclame aqui")) or (geral == "negativo" and scores[-1] < 0) \
        else "medio" if geral == "negativo" else "baixo"

    pedido = do_cliente[0]["body"] if do_cliente else ""
    resumo = f"{case}: cliente relata \"{pedido[:90]}\". Passou por {', '.join(participantes)}; sentimento {geral} ({tendencia})."
    return {
        "intencao_principal": intencao, "case": case, "area": area,
        "sentimento": {"geral": geral, "inicial": rotulo(scores[0]), "final": rotulo(scores[-1]),
                       "tendencia": tendencia, "por_turno": por_turno},
        "participantes": participantes, "houve_transbordo": transbordo, "risco": risco,
        "resumo": resumo, "modo": "simulado",
    }


SCHEMA_TRIAGEM = {
    "type": "object",
    "properties": {
        "intencao_principal": {"type": "string", "description": "uma palavra: saque, deposito, estorno, cadastro, acesso ou outros"},
        "case": {"type": "string"},
        "area": {"type": "string", "enum": ["Financeiro", "Operações", "Produto", "Marketing", "Compliance", "Canais externos", "Atendimento"]},
        "sentimento_geral": {"type": "string", "enum": ["positivo", "neutro", "negativo"]},
        "sentimento_inicial": {"type": "string", "enum": ["positivo", "neutro", "negativo"]},
        "sentimento_final": {"type": "string", "enum": ["positivo", "neutro", "negativo"]},
        "tendencia": {"type": "string", "enum": ["melhorou", "piorou", "estável"]},
        "risco": {"type": "string", "enum": ["baixo", "medio", "alto"]},
        "resumo": {"type": "string"},
    },
    "required": ["intencao_principal", "case", "area", "sentimento_geral", "sentimento_inicial",
                 "sentimento_final", "tendencia", "risco", "resumo"],
    "additionalProperties": False,
}

SISTEMA_TRIAGEM = (
    "Você faz a triagem de conversas de atendimento para a monitoria de qualidade. "
    "Leia a transcrição (turnos de cliente, bot, IA e analista) e classifique: intenção principal do cliente, "
    "case (assunto em poucas palavras), área de negócio, sentimento do cliente no início, no fim e no geral, "
    "tendência, risco de reclamação externa e um resumo de uma frase. Não avalie o analista nesta etapa."
)


def triar(conversa: dict) -> dict:
    """Triagem de uma conversa. Usa Claude quando disponível; cai para o modo simulado em erro."""
    base = triagem_simulada(conversa)
    if not llm.ia_habilitada():
        return base
    try:
        r = llm.chamar_claude(SISTEMA_TRIAGEM, transcricao(conversa), SCHEMA_TRIAGEM)
    except Exception as erro:  # noqa: BLE001 - degradação segura: a auditoria segue com a triagem simulada
        llm.log.warning("Triagem por IA falhou em %s (%s); usando modo simulado", conversa.get("id"), erro)
        return base
    base.update({
        "intencao_principal": r["intencao_principal"], "case": r["case"], "area": r["area"],
        "risco": r["risco"], "resumo": r["resumo"], "modo": "ia",
    })
    base["sentimento"].update({"geral": r["sentimento_geral"], "inicial": r["sentimento_inicial"],
                               "final": r["sentimento_final"], "tendencia": r["tendencia"]})
    return base
