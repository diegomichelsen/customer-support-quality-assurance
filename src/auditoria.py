"""
Auditoria de atendimento ponta a ponta.

Uso (na raiz do projeto):
    python -m src.gerar_dados               # conversas fictícias (uma vez)
    python -m src.auditoria                 # roda o pipeline completo
    python -m src.auditoria --sem-envio     # não tenta enviar alerta ao Slack

Etapas:
    1. Ingestão     lê as conversas (pasta local, URL da API ou PostgreSQL) e valida o contrato
    2. Triagem      intenção, case, área, sentimento por turno e tendência, risco, resumo
    3. RAG          recupera da base de regras as que se aplicam à conversa
    4. Auditoria    agente auditor aponta infrações; nota = 10 - penalidades (mín. 0)
    5. Score        média das notas por analista + ranking
    6. Entrega      Excel, alerta de infração muito grave (Slack), resultado.json e painel

Arquivos gerados:
    output/auditoria.xlsx    abas Analistas, Auditorias e Infrações
    output/execucao.log      log da execução
    docs/resultado.json      payload consumido pelo painel (GitHub Pages)
    docs/index.html          painel com o JSON embutido (abre offline)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import platform
import re
import sys
import time
import urllib.request
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from src import llm
from src.auditor import NOTA_MAXIMA, auditar, media_por_analista
from src.rag import IndiceRegras, carregar_regras
from src.triagem import triar

VERSAO = "1.0.0"
BASE_DIR = Path(__file__).resolve().parent.parent
log = logging.getLogger("auditoria")

CAMPOS_OBRIGATORIOS = ("id", "assignee", "messages")
TIPOS_AUTOR = {"customer", "bot", "ai_agent", "human_agent", "system"}


# ================================================================ configuração (12-factor)

def env(nome: str, padrao: str) -> str:
    """Variável de ambiente; vazia conta como não definida (útil com .env copiado do exemplo)."""
    return os.getenv(nome) or padrao


@dataclass(frozen=True)
class Config:
    fonte_conversas: str = field(default_factory=lambda: env("FONTE_CONVERSAS", str(BASE_DIR / "data" / "conversas")))
    regras: str = field(default_factory=lambda: env("REGRAS_QUALIDADE", str(BASE_DIR / "data" / "regras_qualidade.json")))
    pasta_saida: str = field(default_factory=lambda: env("PASTA_SAIDA", str(BASE_DIR / "output")))
    pasta_painel: str = field(default_factory=lambda: env("PASTA_PAINEL", str(BASE_DIR / "docs")))
    rag_top_k: int = field(default_factory=lambda: int(env("RAG_TOP_K", "3")))
    rag_limiar: float = field(default_factory=lambda: float(env("RAG_LIMIAR", "4.0")))
    slack_webhook: str = field(default_factory=lambda: env("SLACK_WEBHOOK_URL", ""), repr=False)
    ambiente: str = field(default_factory=lambda: env("AMBIENTE", "local"))

    def publica(self) -> dict:
        d = asdict(self)
        d["slack_webhook"] = "configurado" if self.slack_webhook else "simulado"
        d["modo_ia"] = "ia" if llm.ia_habilitada() else "simulado"
        d["modelo_ia"] = env("MODELO_IA", llm.MODELO_PADRAO) if llm.ia_habilitada() else None
        for chave in ("fonte_conversas", "regras", "pasta_saida", "pasta_painel"):
            caminho = Path(d[chave])
            d[chave] = str(caminho.relative_to(BASE_DIR)) if caminho.is_absolute() and BASE_DIR in caminho.parents else d[chave]
        return d


# ================================================================ observabilidade

class Execucao:
    """Registra eventos com tempo relativo e mede a duração de cada etapa."""

    def __init__(self):
        self.t0 = time.perf_counter()
        self.eventos: list[dict] = []
        self.etapas: list[dict] = []
        self._etapa = "inicio"

    def evento(self, msg: str, nivel: str = "info") -> None:
        t = round(time.perf_counter() - self.t0, 3)
        self.eventos.append({"t": t, "etapa": self._etapa, "nivel": nivel, "msg": msg})
        getattr(log, "warning" if nivel == "alerta" else "error" if nivel == "erro" else "info")(f"[{self._etapa}] {msg}")

    @contextmanager
    def etapa(self, nome: str):
        self._etapa, inicio = nome, time.perf_counter()
        try:
            yield
        finally:
            self.etapas.append({"etapa": nome, "ms": round((time.perf_counter() - inicio) * 1000, 1)})

    @property
    def duracao(self) -> float:
        return round(time.perf_counter() - self.t0, 3)


# ================================================================ 1. ingestão e validação

def validar(conversa: dict) -> str | None:
    """Devolve o motivo da recusa ou None se a conversa está apta à auditoria."""
    for campo in CAMPOS_OBRIGATORIOS:
        if not conversa.get(campo):
            return f"campo obrigatório ausente: {campo}"
    if not (conversa["assignee"] or {}).get("id"):
        return "conversa sem analista atribuído"
    tipos = {m.get("author_type") for m in conversa["messages"]}
    if tipos - TIPOS_AUTOR:
        return f"author_type desconhecido: {sorted(tipos - TIPOS_AUTOR)}"
    if "human_agent" not in tipos:
        return "sem mensagens do analista (atendimento só de bot/IA)"
    for m in conversa["messages"]:
        if not m.get("body") or not m.get("created_at"):
            return f"mensagem {m.get('id')} sem texto ou horário"
    return None


def ler_conversas(fonte: str) -> list[dict]:
    """Pasta com JSONs, arquivo JSON (lista) ou URL da API (/conversations, com paginação)."""
    if re.match(r"^https?://", fonte):
        conversas, offset = [], 0
        while True:
            sep = "&" if "?" in fonte else "?"
            with urllib.request.urlopen(f"{fonte}{sep}limit=100&offset={offset}", timeout=30) as r:
                pagina = json.load(r)
            conversas += pagina["data"]
            if not pagina.get("has_more"):
                return conversas
            offset += pagina["returned"]
    caminho = Path(fonte)
    if caminho.is_dir():
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(caminho.glob("*.json"))]
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    return dados if isinstance(dados, list) else dados.get("data", [])


# ================================================================ 2-5. triagem, RAG, auditoria, score

def auditar_conversa(conversa: dict, indice: IndiceRegras, pesos: dict, k: int = 3, limiar: float = 4.0) -> dict:
    tri = triar(conversa)
    regras = indice.recuperar(conversa, tri, k=k, limiar=limiar)
    resultado = auditar(conversa, tri, regras, pesos)
    resultado["triagem"] = tri
    return resultado


def resumir(auditorias: list[dict]) -> dict:
    notas = [a["nota"] for a in auditorias]
    infracoes = [i for a in auditorias for i in a["infracoes"]]
    por_sev = {s: sum(i["severidade"] == s for i in infracoes) for s in ("baixa", "media", "grave", "muito_grave")}
    por_regra: dict[str, int] = {}
    for i in infracoes:
        por_regra[f"{i['regra_id']} · {i['regra']}"] = por_regra.get(f"{i['regra_id']} · {i['regra']}", 0) + 1
    faixas = {"10": 0, "8 a 9": 0, "5 a 7": 0, "1 a 4": 0, "0": 0}
    for n in notas:
        faixas["10" if n == 10 else "8 a 9" if n >= 8 else "5 a 7" if n >= 5 else "1 a 4" if n >= 1 else "0"] += 1
    return {
        "kpis": {
            "conversas_auditadas": len(auditorias),
            "nota_media": round(sum(notas) / len(notas), 2) if notas else None,
            "sem_infracao_pct": round(100 * sum(n == NOTA_MAXIMA for n in notas) / len(notas), 1) if notas else None,
            "infracoes": len(infracoes),
            "notas_zeradas": sum(n == 0 for n in notas),
        },
        "por_severidade": por_sev,
        "por_regra": dict(sorted(por_regra.items(), key=lambda x: -x[1])),
        "faixas_nota": faixas,
    }


# ================================================================ 6. entregas

def gerar_excel(caminho: Path, ranking: list[dict], auditorias: list[dict]) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    abas = {
        "Analistas": (["Analista", "Conversas", "Média", "Mínima", "Notas 10", "Infrações", "Baixa", "Média sev.", "Grave",
                       "Muito grave", "Regra mais frequente"],
                      [[r["analista"], r["conversas"], r["media"], r["minima"], r["notas_10"], r["infracoes"],
                        *r["por_severidade"].values(), r["regra_mais_frequente"] or "-"] for r in ranking]),
        "Auditorias": (["Conversa", "Analista", "Nota", "Case", "Intenção", "Sentimento", "Tendência", "Risco", "Infrações", "Parecer"],
                       [[a["conversa_id"], a["analista"], a["nota"], a["triagem"]["case"], a["triagem"]["intencao_principal"],
                         a["triagem"]["sentimento"]["geral"], a["triagem"]["sentimento"]["tendencia"], a["triagem"]["risco"],
                         len(a["infracoes"]), a["parecer"]] for a in auditorias]),
        "Infrações": (["Conversa", "Analista", "Regra", "Severidade", "Penalidade", "Turno", "Evidência"],
                      [[a["conversa_id"], a["analista"], f"{i['regra_id']} · {i['regra']}", i["severidade"], i["penalidade"],
                        i["turno"], i["evidencia"]] for a in auditorias for i in a["infracoes"]]),
    }
    wb.remove(wb.active)
    for nome, (cab, linhas) in abas.items():
        ws = wb.create_sheet(nome)
        ws.append(cab)
        for linha in linhas:
            ws.append(linha)
        for c in ws[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F3A68")
        ws.freeze_panes = "A2"
        for i, col in enumerate(ws.columns, start=1):
            ws.column_dimensions[get_column_letter(i)].width = min(60, max(len(str(c.value or "")) for c in col) + 2)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    wb.save(caminho)
    return caminho


def alertar_slack(cfg: Config, auditorias: list[dict], enviar: bool) -> dict:
    graves = [(a, i) for a in auditorias for i in a["infracoes"] if i["severidade"] == "muito_grave"]
    texto = (f":rotating_light: {len(graves)} infração(ões) muito grave(s) na auditoria de atendimento:\n" +
             "\n".join(f"• {a['conversa_id']} · {a['analista']} · {i['regra']}" for a, i in graves)) if graves else ""
    if not graves:
        return {"canal": "slack", "status": "sem alerta", "detalhe": "nenhuma infração muito grave"}
    if not (enviar and cfg.slack_webhook):
        return {"canal": "slack", "status": "simulado", "detalhe": f"{len(graves)} alerta(s) prontos; defina SLACK_WEBHOOK_URL para enviar",
                "previa": texto}
    try:
        req = urllib.request.Request(cfg.slack_webhook, data=json.dumps({"text": texto}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=15).close()
        return {"canal": "slack", "status": "enviado", "detalhe": f"{len(graves)} alerta(s)"}
    except Exception as erro:  # noqa: BLE001 - alerta não derruba o job
        return {"canal": "slack", "status": "falhou", "detalhe": str(erro)[:200]}


def publicar_painel(pasta: Path, payload: dict) -> None:
    """Grava docs/resultado.json e embute o mesmo JSON no index.html (abre com duplo clique)."""
    pasta.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(payload, ensure_ascii=False, indent=2)
    (pasta / "resultado.json").write_text(texto + "\n", encoding="utf-8")
    html_path = pasta / "index.html"
    if html_path.exists():
        html = html_path.read_text(encoding="utf-8")
        embutido = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
        bloco = f'<!--DATA_START--><script id="dados" type="application/json">{embutido}</script><!--DATA_END-->'
        html = re.sub(r"<!--DATA_START-->.*?<!--DATA_END-->", lambda _: bloco, html, flags=re.S)
        html_path.write_text(html, encoding="utf-8")


def publicar_simulador(pasta: Path, base: dict, conversas: list[dict], auditorias: list[dict], cfg: Config) -> None:
    """Embute conversas, regras e o resultado do Python no simulador (docs/simulador.html), que roda offline."""
    html_path = pasta / "simulador.html"
    if not html_path.exists():
        return
    dados = {
        "gerado_em": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "parametros": {"rag_top_k": cfg.rag_top_k, "rag_limiar": cfg.rag_limiar},
        "regras": base,
        "conversas": conversas,
        "esperado": {a["conversa_id"]: {"nota": a["nota"], "infracoes": [i["regra_id"] for i in a["infracoes"]]}
                     for a in auditorias if a["modo"] == "simulado"},
    }
    embutido = json.dumps(dados, ensure_ascii=False).replace("</", "<\\/")
    bloco = f'<!--SIM_START--><script id="sim" type="application/json">{embutido}</script><!--SIM_END-->'
    html = re.sub(r"<!--SIM_START-->.*?<!--SIM_END-->", lambda _: bloco, html_path.read_text(encoding="utf-8"), flags=re.S)
    html_path.write_text(html, encoding="utf-8")


# ================================================================ orquestração

def executar(cfg: Config | None = None, enviar: bool = True) -> dict:
    cfg = cfg or Config()
    ex = Execucao()
    ex.evento(f"Auditoria v{VERSAO} iniciada · modo {'IA (Claude)' if llm.ia_habilitada() else 'simulado'}")

    with ex.etapa("ingestao"):
        brutas = ler_conversas(cfg.fonte_conversas)
        base = carregar_regras(cfg.regras)
        indice = IndiceRegras(base["regras"])
        validas, recusadas = [], []
        for c in brutas:
            motivo = validar(c)
            if motivo:
                recusadas.append({"conversa_id": c.get("id"), "motivo": motivo})
                ex.evento(f"Conversa {c.get('id')} descartada: {motivo}", "alerta")
            else:
                validas.append(c)
        ex.evento(f"{len(brutas)} conversas lidas · {len(validas)} válidas · {len(base['regras'])} regras na base")

    with ex.etapa("triagem_rag_auditoria"):
        auditorias = []
        for c in validas:
            a = auditar_conversa(c, indice, base["pesos"], cfg.rag_top_k, cfg.rag_limiar)
            auditorias.append(a)
            if any(i["severidade"] == "muito_grave" for i in a["infracoes"]):
                ex.evento(f"{a['conversa_id']} · {a['analista']} · nota {a['nota']:.0f} · infração muito grave", "alerta")
        n_regras = sum(len(a["regras_consultadas"]) for a in auditorias)
        ex.evento(f"{len(auditorias)} conversas triadas e auditadas · {n_regras} regras consultadas via RAG "
                  f"({n_regras / max(len(auditorias), 1):.1f} por conversa)")

    with ex.etapa("score"):
        ranking = media_por_analista(auditorias)
        resumo = resumir(auditorias)
        ex.evento(f"Nota média {resumo['kpis']['nota_media']} · {resumo['kpis']['infracoes']} infrações · "
                  f"{len(ranking)} analistas no ranking")

    with ex.etapa("entrega"):
        saida = Path(cfg.pasta_saida)
        xlsx = gerar_excel(saida / "auditoria.xlsx", ranking, auditorias)
        entregas = [{"canal": "excel", "status": "gerado", "detalhe": str(xlsx.relative_to(BASE_DIR)) if BASE_DIR in xlsx.parents else str(xlsx)},
                    alertar_slack(cfg, auditorias, enviar)]
        for e in entregas:
            ex.evento(f"Entrega {e['canal']}: {e['status']} ({e['detalhe']})")

    ex._etapa = "fim"
    ex.evento(f"Concluída em {ex.duracao:.2f}s")
    payload = {
        "meta": {"gerado_em": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "versao": VERSAO,
                 "ambiente": cfg.ambiente, "python": platform.python_version(), "duracao_s": ex.duracao,
                 "parametros": cfg.publica()},
        "fontes": {"conversas": {"lidas": len(brutas), "validas": len(validas), "recusadas": recusadas},
                   "regras": {"versao": base.get("versao"), "total": len(base["regras"]), "pesos": base["pesos"],
                              "lista": [{k: r[k] for k in ("id", "nome", "categoria", "severidade", "descricao")} | {"sempre": bool(r.get("sempre"))}
                                        for r in base["regras"]]}},
        **resumo,
        "analistas": ranking,
        "etapas": ex.etapas,
        "auditorias": auditorias,
        "entregas": entregas,
        "eventos": ex.eventos,
    }
    with ex.etapa("painel"):
        publicar_painel(Path(cfg.pasta_painel), payload)
        publicar_simulador(Path(cfg.pasta_painel), base, validas, auditorias, cfg)
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Auditoria de atendimento: triagem → RAG → auditor → nota → score por analista")
    parser.add_argument("--sem-envio", action="store_true", help="não envia alerta ao Slack (só simula)")
    args = parser.parse_args(argv)

    cfg = Config()
    Path(cfg.pasta_saida).mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(sys.stdout),
                                  logging.FileHandler(Path(cfg.pasta_saida) / "execucao.log", mode="w", encoding="utf-8")])
    try:
        payload = executar(cfg, enviar=not args.sem_envio)
    except Exception:
        log.exception("Falha na auditoria")
        return 1
    for r in payload["analistas"]:
        log.info("%-16s média %5.2f · %2d conversas · %2d infrações", r["analista"], r["media"], r["conversas"], r["infracoes"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
