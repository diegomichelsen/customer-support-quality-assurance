"""
Gera conversas de atendimento 100% fictícias, com infrações de qualidade plantadas.

Uso (na raiz do projeto):
    python -m src.gerar_dados                 # 60 conversas, seed 42
    python -m src.gerar_dados --total 200 --seed 7

Cada conversa segue o fluxo real de um atendimento digital:
bot (boas-vindas) → cliente → assistente de IA → transbordo → analista humano.

Arquivos gerados:
    data/conversas/conv_XXXXX.json  uma conversa por arquivo (schema/conversation.schema.json)
    data/gabarito.json              infrações plantadas em cada conversa (verdade de referência
                                    para medir a acurácia do auditor)
"""

from __future__ import annotations

import argparse
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PASTA_CONVERSAS = BASE_DIR / "data" / "conversas"
ARQUIVO_GABARITO = BASE_DIR / "data" / "gabarito.json"

MARCAS = ["brand_alpha", "brand_beta", "brand_gamma"]
CANAIS = ["chat", "whatsapp"]
NOMES = ["Ana", "Bruno", "Carla", "Daniel", "Elisa", "Felipe", "Gabriela", "Hugo", "Isabela", "João", "Larissa", "Marcos"]
SOBRENOMES = ["Almeida", "Barros", "Cardoso", "Duarte", "Esteves", "Freitas", "Gomes", "Henriques"]

# Analistas fictícios e o "perfil" de cada um: multiplica a chance de cometer infrações.
ANALISTAS = [
    ("agent_01", "Ana Ribeiro", 0.3),
    ("agent_02", "Bruno Tavares", 0.7),
    ("agent_03", "Carla Menezes", 1.0),
    ("agent_04", "Eduardo Lima", 2.0),
    ("agent_05", "Fernanda Costa", 1.0),
]

# Chance base de cada infração por conversa (antes do multiplicador do analista).
CHANCE = {"Q01": .15, "Q02": .15, "Q03": .35, "Q04": .12, "Q05": .08, "Q06": .20, "Q07": .03, "Q08": .03, "Q09": .12}

# Demanda: (intenção, mensagem do cliente, resposta da IA, resposta correta do analista)
CENARIOS = {
    "saque": (
        "Pedi um saque de R$ 350 ontem e até agora não caiu na minha conta.",
        "Saques são processados em até 1 dia útil. Você pode acompanhar em Carteira > Histórico.",
        "verifiquei aqui e o seu saque de R$ 350 está em processamento no banco. O prazo é de até 1 dia útil, então deve ser concluído até amanhã.",
    ),
    "deposito": (
        "Fiz um depósito via Pix há 2 horas e o saldo não atualizou.",
        "Depósitos via Pix costumam cair em poucos minutos. Confira se a chave usada está correta.",
        "localizei o seu Pix, ele está aguardando confirmação do banco de origem. Assim que confirmar, o saldo atualiza sozinho e você recebe uma notificação.",
    ),
    "cadastro": (
        "Não consigo concluir a validação do meu cadastro, o documento sempre é recusado.",
        "Para validar o cadastro, envie uma foto nítida do documento, sem reflexos.",
        "a foto do documento chegou cortada nas bordas. Pode enviar uma nova foto mostrando o documento inteiro, em local iluminado? Assim a validação é refeita.",
    ),
    "acesso": (
        "Esqueci minha senha e o e-mail de recuperação não chega.",
        "Você pode redefinir a senha em Entrar > Esqueci minha senha.",
        "reenviei o link de recuperação para o e-mail cadastrado. Confira também a caixa de spam. O link vale por 30 minutos.",
    ),
    "estorno": (
        "Fui cobrado duas vezes na mesma compra e quero o estorno.",
        "Cobranças duplicadas podem ser uma pré-autorização que é desfeita automaticamente.",
        "confirmei a cobrança em duplicidade e já abri o pedido de estorno. O valor volta para a sua fatura em até 2 ciclos, conforme o prazo do banco emissor.",
    ),
}

FRASE_NEGATIVA = ["Isso é um absurdo!", "Estou muito irritado com essa demora.", "Péssimo atendimento até agora.", "Já estou frustrada com isso."]


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def sortear_infracoes(multiplicador: float, negativo: bool, rng: random.Random) -> set[str]:
    infracoes = {regra for regra, p in CHANCE.items() if rng.random() < min(p * multiplicador, 0.9)}
    if not negativo:
        infracoes.discard("Q03")  # empatia só é cobrada quando o cliente está insatisfeito
    return infracoes


def montar_conversa(indice: int, rng: random.Random) -> tuple[dict, list[str]]:
    conv_id = f"conv_{indice:05d}"
    agente_id, agente_nome, mult = rng.choice(ANALISTAS)
    intencao = rng.choice(list(CENARIOS))
    pergunta, resposta_ia, resposta_ok = CENARIOS[intencao]
    negativo = rng.random() < 0.4
    infr = sortear_infracoes(mult, negativo, rng)

    nome = rng.choice(NOMES)
    cliente_id = f"cust_{rng.randint(1, 9999):05d}"
    inicio = datetime(2026, 11, 1, 11, tzinfo=timezone.utc) + timedelta(minutes=rng.randint(0, 60 * 24 * 30))

    turnos: list[tuple[str, str, str, int]] = []  # (tipo, autor, texto, minutos desde a mensagem anterior)

    def add(tipo: str, autor: str, texto: str, minutos: int | None = None) -> None:
        turnos.append((tipo, autor, texto, rng.randint(1, 3) if minutos is None else minutos))

    add("bot", "bot_boas_vindas", "Olá! Sou o assistente virtual. Sobre o que você quer falar hoje?", 0)
    add("customer", cliente_id, pergunta + (" " + rng.choice(FRASE_NEGATIVA) if negativo else ""))
    add("bot", "bot_boas_vindas", "Entendi. Vou te encaminhar para a nossa assistente de IA.")
    add("ai_agent", "ia_assistente", resposta_ia)
    add("customer", cliente_id, "Prefiro falar com um atendente, por favor." if not negativo
        else "Já tentei isso e não resolveu. Quero falar com uma pessoa agora.")
    add("ai_agent", "ia_assistente", "Certo! Estou transferindo você para um especialista.")

    # ---- Analista humano assume ----
    abertura = f"Olá, {nome}! Aqui é {agente_nome.split()[0]}, vou cuidar do seu atendimento." if "Q01" not in infr \
        else "Vou verificar a sua solicitação."
    add("human_agent", agente_id, abertura)

    if "Q02" in infr:
        add("human_agent", agente_id, "Pode me explicar novamente o que aconteceu?", 1)
        add("customer", cliente_id, "Como eu disse antes: " + pergunta)

    resposta = resposta_ok[0].upper() + resposta_ok[1:]
    if negativo and "Q03" not in infr:
        resposta = f"Entendo a sua frustração, {nome}, e sinto muito pelo transtorno. " + resposta_ok
    if "Q04" in infr:
        resposta += " O caso foi para o backoffice e está na fila de tratativa do N2."
    if "Q05" in infr:
        resposta += " Mas eu garanto que com certeza cai hoje mesmo."
    if "Q08" in infr:
        resposta += " Para agilizar, me informe a sua senha e o código que chegou por SMS."
    atraso = rng.randint(12, 25) if "Q09" in infr else rng.randint(1, 6)
    add("human_agent", agente_id, resposta, atraso)

    if "Q07" in infr:
        add("customer", cliente_id, "Mas ontem me disseram outra coisa.")
        add("human_agent", agente_id, "Já falei como funciona, leia direito a mensagem. Não é problema meu.")

    add("customer", cliente_id, rng.choice(["Ok, obrigado.", "Certo, vou aguardar.", "Perfeito, obrigada!"]))
    add("human_agent", agente_id, "Posso ajudar em algo mais?" if "Q06" not in infr else "Ok.")

    mensagens, momento = [], inicio
    for seq, (tipo, autor, texto, minutos) in enumerate(turnos, start=1):
        momento += timedelta(minutes=minutos, seconds=rng.randint(0, 59))
        mensagens.append({
            "id": f"{conv_id}_msg_{seq:02d}", "sequence": seq, "author_type": tipo,
            "author_id": autor, "body": texto, "created_at": iso(momento), "attachments": [],
        })

    conversa = {
        "id": conv_id,
        "brand_id": rng.choice(MARCAS),
        "channel": rng.choice(CANAIS),
        "status": "closed",
        "created_at": iso(inicio),
        "closed_at": iso(momento),
        "customer": {"id": cliente_id, "name": f"{nome} {rng.choice(SOBRENOMES)}", "email": f"{nome.lower()}@example.com"},
        "assignee": {"id": agente_id, "name": agente_nome},
        "messages": mensagens,
        "source": {"type": "synthetic", "metadata_origin": "synthetic", "original_reference": None, "synthetic_fields": ["*"]},
    }
    return conversa, sorted(infr)


def gerar(total: int = 60, seed: int = 42, pasta: Path = PASTA_CONVERSAS, gabarito: Path = ARQUIVO_GABARITO) -> dict:
    rng = random.Random(seed)
    pasta.mkdir(parents=True, exist_ok=True)
    for antigo in pasta.glob("conv_*.json"):
        antigo.unlink()
    esperado = {}
    for i in range(1, total + 1):
        conversa, infracoes = montar_conversa(i, rng)
        (pasta / f"{conversa['id']}.json").write_text(json.dumps(conversa, ensure_ascii=False, indent=2), encoding="utf-8")
        esperado[conversa["id"]] = infracoes
    gabarito.write_text(json.dumps({"seed": seed, "total": total, "infracoes": esperado}, ensure_ascii=False, indent=2), encoding="utf-8")
    return esperado


def main() -> None:
    parser = argparse.ArgumentParser(description="Gera conversas fictícias com infrações plantadas.")
    parser.add_argument("--total", type=int, default=60)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    esperado = gerar(args.total, args.seed)
    n_infr = sum(len(v) for v in esperado.values())
    print(f"{args.total} conversas geradas em {PASTA_CONVERSAS} ({n_infr} infrações plantadas)")


if __name__ == "__main__":
    main()
