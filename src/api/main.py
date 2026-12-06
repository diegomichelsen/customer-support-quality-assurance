"""
API da auditoria de atendimento (FastAPI). O n8n chama estes endpoints em sequência:

    GET  /conversations          1. ingestão (PostgreSQL se DATABASE_URL existir; senão data/conversas)
    POST /triagem                2. triagem de uma conversa
    POST /auditoria              3-4. RAG + agente auditor + nota
    POST /scores                 5. média e ranking por analista
    POST /pipeline/executar      tudo de uma vez (gera Excel, resultado.json e painel)

Documentação interativa: http://localhost:8000/docs
"""

import json
import os
from functools import lru_cache
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from src.auditor import auditar, media_por_analista
from src.auditoria import Config, auditar_conversa, executar, resumir, validar
from src.rag import IndiceRegras, carregar_regras
from src.triagem import triar

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL") or None

app = FastAPI(
    title="Auditoria de Atendimento API",
    description="Ingestão, triagem, RAG de regras de qualidade, agente auditor e score por analista.",
    version="1.0.0",
)


@app.get("/health")
def health_check():
    return {"status": "ok"}


# ------------------------------------------------------------------ fonte das conversas

def get_connection():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL não configurada no arquivo .env")
    return psycopg.connect(DATABASE_URL)


def _conversas_locais() -> list[dict]:
    pasta = Path(Config().fonte_conversas)
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(pasta.glob("*.json"))]


@app.get("/conversations")
def get_conversations(limit: int = 20, offset: int = 0):
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=400, detail="Limit must be between 1 and 100")
    if offset < 0:
        raise HTTPException(status_code=400, detail="Offset must be greater than or equal to 0")

    if DATABASE_URL:
        with get_connection() as conn, conn.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM public.conversations")
            total = cursor.fetchone()[0]
            cursor.execute("SELECT payload FROM public.conversations ORDER BY id LIMIT %s OFFSET %s", (limit, offset))
            conversations = [row[0] for row in cursor.fetchall()]
    else:
        todas = _conversas_locais()
        total, conversations = len(todas), todas[offset:offset + limit]

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "returned": len(conversations),
        "has_more": offset + len(conversations) < total,
        "data": conversations,
    }


@app.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str):
    if DATABASE_URL:
        with get_connection() as conn, conn.cursor() as cursor:
            cursor.execute("SELECT payload FROM public.conversations WHERE id = %s", (conversation_id,))
            row = cursor.fetchone()
        conversa = row[0] if row else None
    else:
        conversa = next((c for c in _conversas_locais() if c["id"] == conversation_id), None)
    if conversa is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conversa


# ------------------------------------------------------------------ etapas da auditoria

@lru_cache
def _base_regras() -> tuple[dict, IndiceRegras]:
    base = carregar_regras(Config().regras)
    return base, IndiceRegras(base["regras"])


def _validada(conversa: dict) -> dict:
    motivo = validar(conversa)
    if motivo:
        raise HTTPException(status_code=422, detail=f"Conversa {conversa.get('id')} inválida: {motivo}")
    return conversa


class EntradaAuditoria(BaseModel):
    conversa: dict
    triagem: dict | None = None


class EntradaScores(BaseModel):
    auditorias: list[dict]


@app.post("/triagem")
def post_triagem(conversa: dict):
    """Recebe uma conversa e devolve {conversa, triagem} para a próxima etapa."""
    return {"conversa": _validada(conversa), "triagem": triar(conversa)}


@app.post("/auditoria")
def post_auditoria(entrada: EntradaAuditoria):
    """Recupera as regras (RAG), audita e calcula a nota. Faz a triagem se ela não vier junto."""
    conversa = _validada(entrada.conversa)
    base, indice = _base_regras()
    cfg = Config()
    if entrada.triagem:
        regras = indice.recuperar(conversa, entrada.triagem, k=cfg.rag_top_k, limiar=cfg.rag_limiar)
        return {**auditar(conversa, entrada.triagem, regras, base["pesos"]), "triagem": entrada.triagem}
    return auditar_conversa(conversa, indice, base["pesos"], cfg.rag_top_k, cfg.rag_limiar)


@app.post("/scores")
def post_scores(entrada: EntradaScores):
    """Média das notas e ranking por analista a partir de uma lista de auditorias."""
    if not entrada.auditorias:
        raise HTTPException(status_code=400, detail="Lista de auditorias vazia")
    return {**resumir(entrada.auditorias), "analistas": media_por_analista(entrada.auditorias)}


@app.post("/pipeline/executar")
def post_pipeline():
    """Roda o pipeline completo e publica Excel, resultado.json e painel."""
    payload = executar(Config(), enviar=True)
    return {k: payload[k] for k in ("meta", "kpis", "por_severidade", "analistas", "entregas", "etapas")}
