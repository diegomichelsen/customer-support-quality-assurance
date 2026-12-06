"""
Etapa 3a · RAG: recupera da base de regras as que se aplicam a cada conversa.

A base (data/regras_qualidade.json) é indexada com BM25, em Python puro.
Consulta = transcrição + case + intenção + sentimento da triagem.
Regras recuperadas = regras marcadas como "sempre" (abertura, escuta ativa, encerramento, conduta, segurança, tempo)
                   + até k (padrão 3) das demais, se a relevância passar do limiar (padrão 4.0).

Em produção, troque o BM25 por embeddings (ex.: pgvector) mantendo a mesma interface `recuperar()`.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

from src.triagem import normalizar, transcricao

STOPWORDS = set("a o e de da do das dos em no na nos nas um uma para por com que se ao os as eu voce me meu minha "
                "sua seu ja foi esta isso nao mais mas como ou the and".split())


def tokens(texto: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", normalizar(texto)) if t not in STOPWORDS and len(t) > 1]


def carregar_regras(caminho: str | Path) -> dict:
    base = json.loads(Path(caminho).read_text(encoding="utf-8"))
    ids = [r["id"] for r in base["regras"]]
    if len(ids) != len(set(ids)):
        raise ValueError("IDs de regra duplicados na base de qualidade")
    for r in base["regras"]:
        if r["severidade"] not in base["pesos"]:
            raise ValueError(f"Severidade desconhecida na regra {r['id']}: {r['severidade']}")
    return base


class IndiceRegras:
    """Índice BM25 sobre o texto de cada regra (nome, descrição, critério e palavras-chave)."""

    def __init__(self, regras: list[dict], k1: float = 1.5, b: float = 0.75):
        self.regras = regras
        self.k1, self.b = k1, b
        self.docs = [tokens(" ".join([r["nome"], r["descricao"], r["criterio_infracao"], " ".join(r["palavras_chave"])]))
                     for r in regras]
        self.media = sum(map(len, self.docs)) / max(len(self.docs), 1)
        df = Counter(t for d in self.docs for t in set(d))
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def pontuar(self, consulta: str) -> list[float]:
        termos = Counter(tokens(consulta))
        scores = []
        for doc in self.docs:
            tf = Counter(doc)
            s = 0.0
            for termo in termos:
                if termo in tf:
                    f = tf[termo]
                    s += self.idf[termo] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * len(doc) / self.media))
            scores.append(round(s, 3))
        return scores

    def recuperar(self, conversa: dict, triagem: dict, k: int = 3, limiar: float = 4.0) -> list[dict]:
        consulta = " ".join([transcricao(conversa), triagem.get("case", ""), triagem.get("intencao_principal", ""),
                             triagem.get("sentimento", {}).get("geral", "")])
        scores = self.pontuar(consulta)
        fixas = [dict(r, relevancia=s, motivo="sempre") for r, s in zip(self.regras, scores) if r.get("sempre")]
        candidatas = sorted(((s, r) for r, s in zip(self.regras, scores) if not r.get("sempre") and s >= limiar),
                            key=lambda x: -x[0])[:k]
        return fixas + [dict(r, relevancia=s, motivo="relevancia") for s, r in candidatas]
