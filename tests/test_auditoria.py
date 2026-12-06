"""Regras de negócio da auditoria: nota, detectores, RAG, triagem, score por analista e pipeline."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src import auditoria, gerar_dados
from src.api.main import app
from src.auditor import auditar, calcular_nota, media_por_analista
from src.rag import IndiceRegras, carregar_regras
from src.triagem import triar

RAIZ = Path(__file__).resolve().parent.parent
BASE = carregar_regras(RAIZ / "data" / "regras_qualidade.json")
INDICE = IndiceRegras(BASE["regras"])


@pytest.fixture(autouse=True)
def sem_ia(monkeypatch):
    monkeypatch.setenv("MODO_IA", "simulado")


# ---------------------------------------------------------------- builders

def conversa(analista: list[str], cliente: str = "Pedi um saque ontem e não caiu.", gap: int = 2, cid: str = "c1",
             agente: str = "agent_x", nome: str = "Analista X") -> dict:
    turnos = [("bot", "Olá! Sobre o que quer falar?"), ("customer", cliente),
              ("ai_agent", "Saques levam até 1 dia útil."), ("customer", "Quero um atendente.")]
    turnos += [("human_agent", t) for t in analista]
    msgs, minuto = [], 0
    for i, (tipo, texto) in enumerate(turnos, start=1):
        minuto += gap if tipo == "human_agent" and i > 5 else 1
        msgs.append({"id": f"m{i}", "sequence": i, "author_type": tipo, "author_id": tipo, "body": texto,
                     "created_at": f"2026-11-01T10:{minuto:02d}:00Z", "attachments": []})
    return {"id": cid, "assignee": {"id": agente, "name": nome}, "messages": msgs}


BOM = ["Olá, sou a Ana e vou te ajudar.", "Verifiquei: o saque está em processamento e conclui até amanhã.",
       "Posso ajudar em algo mais?"]


def infracoes(conv: dict) -> list[str]:
    tri = triar(conv)
    return sorted(i["regra_id"] for i in auditar(conv, tri, INDICE.recuperar(conv, tri), BASE["pesos"])["infracoes"])


# ---------------------------------------------------------------- nota

@pytest.mark.parametrize("severidades, esperado", [
    ([], 10), (["baixa"], 9), (["media"], 8), (["grave"], 7), (["muito_grave"], 0),
    (["media", "baixa"], 7), (["grave", "grave", "grave", "media"], 0),
])
def test_nota_desconta_por_severidade(severidades, esperado):
    infr = [{"regra_id": f"R{i}", "severidade": s} for i, s in enumerate(severidades)]
    assert calcular_nota(infr) == esperado


def test_mesma_regra_so_desconta_uma_vez():
    assert calcular_nota([{"regra_id": "Q04", "severidade": "baixa"}] * 3) == 9


def test_atendimento_correto_tira_10():
    conv = conversa(BOM)
    tri = triar(conv)
    resultado = auditar(conv, tri, INDICE.recuperar(conv, tri), BASE["pesos"])
    assert resultado["nota"] == 10 and resultado["infracoes"] == []


# ---------------------------------------------------------------- detectores por regra

@pytest.mark.parametrize("mensagens, regra", [
    (["Vou verificar.", *BOM[1:]], "Q01"),
    ([BOM[0], "Pode me explicar novamente o que aconteceu?", *BOM[1:]], "Q02"),
    ([BOM[0], BOM[1] + " Está na fila de tratativa do backoffice.", BOM[2]], "Q04"),
    ([BOM[0], BOM[1] + " Eu garanto que cai hoje mesmo.", BOM[2]], "Q05"),
    ([*BOM[:2], "Ok."], "Q06"),
    ([*BOM, "Já falei, leia direito."], "Q07"),
    ([BOM[0], "Me passe a sua senha para eu conferir.", BOM[2]], "Q08"),
])
def test_cada_regra_detecta_sua_infracao(mensagens, regra):
    assert regra in infracoes(conversa(mensagens))


def test_empatia_so_e_cobrada_com_cliente_insatisfeito():
    irritado = "Pedi um saque ontem e não caiu. Isso é um absurdo!"
    assert "Q03" in infracoes(conversa(BOM, cliente=irritado))
    assert "Q03" not in infracoes(conversa(BOM))
    acolhe = [BOM[0], "Entendo a sua frustração. " + BOM[1], BOM[2]]
    assert "Q03" not in infracoes(conversa(acolhe, cliente=irritado))


def test_demora_acima_de_10_minutos_e_infracao():
    assert "Q09" in infracoes(conversa(BOM, gap=12))
    assert "Q09" not in infracoes(conversa(BOM, gap=5))


def test_infracao_muito_grave_zera_a_nota():
    conv = conversa([*BOM, "Não é problema meu."])
    tri = triar(conv)
    assert auditar(conv, tri, INDICE.recuperar(conv, tri), BASE["pesos"])["nota"] == 0


def test_bot_e_ia_nao_sao_auditados():
    conv = conversa(BOM)
    conv["messages"][2]["body"] = "Eu garanto que cai hoje mesmo, leia direito."
    assert infracoes(conv) == []


# ---------------------------------------------------------------- RAG

def test_rag_sempre_traz_regras_fixas_e_filtra_as_demais():
    conv = conversa(BOM)
    ids = {r["id"] for r in INDICE.recuperar(conv, triar(conv))}
    fixas = {r["id"] for r in BASE["regras"] if r.get("sempre")}
    assert fixas <= ids
    assert "Q04" not in ids  # sem jargão na conversa, a regra de linguagem clara não é recuperada


def test_rag_recupera_regra_pelo_conteudo_da_conversa():
    conv = conversa([BOM[0], BOM[1] + " Seu caso foi para o backoffice, no N2.", BOM[2]])
    ids = [r["id"] for r in INDICE.recuperar(conv, triar(conv)) if r["motivo"] == "relevancia"]
    assert "Q04" in ids


# ---------------------------------------------------------------- triagem

def test_triagem_identifica_intencao_sentimento_e_transbordo():
    tri = triar(conversa(BOM, cliente="Fui cobrado duas vezes e quero o estorno. Péssimo!"))
    assert tri["intencao_principal"] == "estorno"
    assert tri["area"] == "Financeiro"
    assert tri["sentimento"]["geral"] == "negativo"
    assert tri["houve_transbordo"] is True
    assert set(tri["participantes"]) == {"Bot", "Cliente", "IA", "Analista"}


# ---------------------------------------------------------------- score por analista

def test_media_por_analista_e_ranking():
    auds = [{"analista_id": "a", "analista": "A", "nota": 10, "infracoes": []},
            {"analista_id": "a", "analista": "A", "nota": 7, "infracoes": [{"severidade": "grave", "regra": "X"}]},
            {"analista_id": "b", "analista": "B", "nota": 9, "infracoes": [{"severidade": "baixa", "regra": "Y"}]}]
    ranking = media_por_analista(auds)
    assert [r["analista"] for r in ranking] == ["B", "A"]
    assert ranking[1]["media"] == 8.5 and ranking[1]["notas_10"] == 1 and ranking[1]["por_severidade"]["grave"] == 1


# ---------------------------------------------------------------- validação de entrada

@pytest.mark.parametrize("mexer, motivo", [
    (lambda c: c.update(assignee={"id": None, "name": None}), "sem analista"),
    (lambda c: c.update(messages=[m for m in c["messages"] if m["author_type"] != "human_agent"]), "sem mensagens do analista"),
    (lambda c: c["messages"][0].update(author_type="robo"), "author_type desconhecido"),
])
def test_validacao_recusa_conversa_invalida(mexer, motivo):
    conv = conversa(BOM)
    mexer(conv)
    assert motivo in auditoria.validar(conv)


# ---------------------------------------------------------------- ponta a ponta

def test_auditor_simulado_acerta_todas_as_infracoes_plantadas(tmp_path):
    gabarito = gerar_dados.gerar(40, seed=7, pasta=tmp_path / "conv", gabarito=tmp_path / "gab.json")
    for arq in sorted((tmp_path / "conv").glob("*.json")):
        conv = json.loads(arq.read_text(encoding="utf-8"))
        assert infracoes(conv) == gabarito[conv["id"]], conv["id"]


def test_pipeline_gera_excel_json_e_painel(tmp_path, monkeypatch):
    gerar_dados.gerar(15, seed=3, pasta=tmp_path / "conv", gabarito=tmp_path / "gab.json")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "index.html").write_text("<html><!--DATA_START--><!--DATA_END--></html>", encoding="utf-8")
    (tmp_path / "docs" / "simulador.html").write_text("<html><!--SIM_START--><!--SIM_END--></html>", encoding="utf-8")
    monkeypatch.setenv("FONTE_CONVERSAS", str(tmp_path / "conv"))
    monkeypatch.setenv("PASTA_SAIDA", str(tmp_path / "out"))
    monkeypatch.setenv("PASTA_PAINEL", str(tmp_path / "docs"))
    payload = auditoria.executar(auditoria.Config(), enviar=False)
    assert payload["kpis"]["conversas_auditadas"] == 15
    assert (tmp_path / "out" / "auditoria.xlsx").exists()
    assert json.loads((tmp_path / "docs" / "resultado.json").read_text(encoding="utf-8"))["kpis"] == payload["kpis"]
    assert '"kpis"' in (tmp_path / "docs" / "index.html").read_text(encoding="utf-8")
    sim = (tmp_path / "docs" / "simulador.html").read_text(encoding="utf-8")
    dados = json.loads(sim.split('<script id="sim" type="application/json">')[1].split("</script>")[0])
    assert len(dados["conversas"]) == 15 and len(dados["esperado"]) == 15 and dados["regras"]["pesos"]["muito_grave"] == 10
    assert {e["etapa"] for e in payload["etapas"]} >= {"ingestao", "triagem_rag_auditoria", "score", "entrega"}


def test_api_encadeia_triagem_auditoria_e_scores():
    client = TestClient(app)
    tri = client.post("/triagem", json=conversa(BOM, cid="c1")).json()
    aud1 = client.post("/auditoria", json=tri).json()
    aud2 = client.post("/auditoria", json={"conversa": conversa([*BOM[:2], "Ok."], cid="c2")}).json()
    assert aud1["nota"] == 10 and aud2["nota"] == 9
    scores = client.post("/scores", json={"auditorias": [aud1, aud2]}).json()
    assert scores["analistas"][0]["media"] == 9.5
    assert client.post("/triagem", json={"id": "x", "assignee": {}, "messages": []}).status_code == 422
