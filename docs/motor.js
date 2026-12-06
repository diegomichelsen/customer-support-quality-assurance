/*
 * Motor da auditoria em JavaScript: a mesma lógica de src/triagem.py, src/rag.py e src/auditor.py
 * (modo simulado), para o simulador rodar no navegador, offline e sem servidor.
 * tests/test_motor_js.py confere que o resultado é idêntico ao do Python nas conversas de demo.
 */
(function (raiz) {
  "use strict";

  const ROTULOS = { customer: "Cliente", bot: "Bot", ai_agent: "IA", human_agent: "Analista", system: "Sistema" };
  const INTENCOES = {
    saque: ["Saque não recebido", "Financeiro", ["saque", "sacar", "retirada"]],
    deposito: ["Depósito não creditado", "Financeiro", ["deposito", "pix", "saldo"]],
    estorno: ["Cobrança em duplicidade / estorno", "Financeiro", ["estorno", "cobrado", "cobranca", "duas vezes"]],
    cadastro: ["Validação de cadastro", "Operações", ["cadastro", "documento", "validacao"]],
    acesso: ["Acesso à conta", "Produto", ["senha", "acesso", "login", "recuperacao"]],
  };
  const NEGATIVAS = ["absurdo", "irritad", "pessimo", "frustrad", "demora", "nao resolve", "nao resolveu", "ja expliquei",
    "reclame aqui", "procon", "horrivel", "cansad"];
  const POSITIVAS = ["obrigad", "perfeito", "otimo", "excelente", "resolvido", "valeu"];
  const STOPWORDS = new Set(("a o e de da do das dos em no na nos nas um uma para por com que se ao os as eu voce me meu minha " +
    "sua seu ja foi esta isso nao mais mas como ou the and").split(" "));
  const TIPOS_AUTOR = new Set(["customer", "bot", "ai_agent", "human_agent", "system"]);
  const NOTA_MAXIMA = 10;
  const ROTULO_SEVERIDADE = { baixa: "baixa", media: "média", grave: "grave", muito_grave: "muito grave" };

  // ------------------------------------------------------------ utilidades
  const normalizar = t => String(t).normalize("NFKD").replace(/[^\x00-\x7f]/g, "").toLowerCase().replace(/\s+/g, " ").trim();
  const contar = (texto, termo) => texto.split(termo).length - 1;
  const pad2 = n => String(n).padStart(2, "0");

  function transcricao(conversa) {
    return (conversa.messages || []).map(m =>
      `[${pad2(m.sequence)}] ${ROTULOS[m.author_type] || m.author_type} (${(m.created_at || "").slice(11, 16)}): ${m.body}`).join("\n");
  }

  // ------------------------------------------------------------ 1. validação
  function validar(c) {
    for (const campo of ["id", "assignee", "messages"]) {
      const v = c[campo];
      if (!v || (typeof v === "object" && !Object.keys(v).length)) return `campo obrigatório ausente: ${campo}`;
    }
    if (!(c.assignee || {}).id) return "conversa sem analista atribuído";
    const tipos = new Set(c.messages.map(m => m.author_type));
    const desconhecidos = [...tipos].filter(t => !TIPOS_AUTOR.has(t));
    if (desconhecidos.length) return `author_type desconhecido: ${desconhecidos.sort().join(", ")}`;
    if (!tipos.has("human_agent")) return "sem mensagens do analista (atendimento só de bot/IA)";
    for (const m of c.messages) if (!m.body || !m.created_at) return `mensagem ${m.id} sem texto ou horário`;
    return null;
  }

  // ------------------------------------------------------------ 2. triagem
  function sentimentoTexto(texto) {
    const t = normalizar(texto);
    const s = POSITIVAS.reduce((a, p) => a + contar(t, p), 0) - NEGATIVAS.reduce((a, n) => a + contar(t, n), 0);
    return Math.max(-1, Math.min(1, s / 2));
  }
  const rotulo = s => (s < 0 ? "negativo" : s > 0 ? "positivo" : "neutro");

  function triar(conversa) {
    const msgs = conversa.messages || [];
    const doCliente = msgs.filter(m => m.author_type === "customer");
    const textoCliente = normalizar(doCliente.map(m => m.body).join(" "));
    let intencao = "outros", melhor = 0;
    for (const [k, v] of Object.entries(INTENCOES)) {
      const p = v[2].reduce((a, kw) => a + contar(textoCliente, kw), 0);
      if (p > melhor) { melhor = p; intencao = k; }
    }
    const [caso, area] = INTENCOES[intencao] ? INTENCOES[intencao] : ["Outros assuntos", "Atendimento"];
    const porTurno = doCliente.map(m => { const s = sentimentoTexto(m.body); return { seq: m.sequence, score: s, rotulo: rotulo(s) }; });
    const scores = porTurno.length ? porTurno.map(t => t.score) : [0];
    const pior = Math.min(...scores), soma = scores.reduce((a, b) => a + b, 0);
    const geral = pior < 0 ? "negativo" : rotulo(soma);
    const ult = scores[scores.length - 1];
    const tendencia = ult > scores[0] ? "melhorou" : ult < scores[0] ? "piorou" : "estável";
    const tipos = msgs.map(m => m.author_type);
    const participantes = {};
    for (const t of tipos) { const r = ROTULOS[t] || t; participantes[r] = (participantes[r] || 0) + 1; }
    const transbordo = tipos.includes("human_agent") && tipos.some(t => t === "bot" || t === "ai_agent");
    const risco = (textoCliente.includes("procon") || textoCliente.includes("reclame aqui") || (geral === "negativo" && ult < 0))
      ? "alto" : geral === "negativo" ? "medio" : "baixo";
    const pedido = doCliente.length ? doCliente[0].body : "";
    const resumo = `${caso}: cliente relata "${[...pedido].slice(0, 90).join("")}". Passou por ${Object.keys(participantes).join(", ")}; sentimento ${geral} (${tendencia}).`;
    return {
      intencao_principal: intencao, case: caso, area,
      sentimento: { geral, inicial: rotulo(scores[0]), final: rotulo(ult), tendencia, por_turno: porTurno },
      participantes, houve_transbordo: transbordo, risco, resumo, modo: "simulado",
    };
  }

  // ------------------------------------------------------------ 3. RAG (BM25)
  const tokens = texto => (normalizar(texto).match(/[a-z0-9]+/g) || []).filter(t => !STOPWORDS.has(t) && t.length > 1);
  const round3 = x => Math.round(x * 1000) / 1000;

  class IndiceRegras {
    constructor(regras, k1 = 1.5, b = 0.75) {
      this.regras = regras; this.k1 = k1; this.b = b;
      this.docs = regras.map(r => tokens([r.nome, r.descricao, r.criterio_infracao, r.palavras_chave.join(" ")].join(" ")));
      this.media = this.docs.reduce((a, d) => a + d.length, 0) / Math.max(this.docs.length, 1);
      const df = new Map();
      for (const d of this.docs) for (const t of new Set(d)) df.set(t, (df.get(t) || 0) + 1);
      const n = this.docs.length;
      this.idf = new Map([...df].map(([t, f]) => [t, Math.log(1 + (n - f + 0.5) / (f + 0.5))]));
    }
    pontuar(consulta) {
      const termos = new Set(tokens(consulta));
      return this.docs.map(doc => {
        const tf = new Map();
        for (const t of doc) tf.set(t, (tf.get(t) || 0) + 1);
        let s = 0;
        for (const termo of termos) {
          if (!tf.has(termo)) continue;
          const f = tf.get(termo);
          s += this.idf.get(termo) * f * (this.k1 + 1) / (f + this.k1 * (1 - this.b + this.b * doc.length / this.media));
        }
        return round3(s);
      });
    }
    consulta(conversa, triagem) {
      return [transcricao(conversa), triagem.case || "", triagem.intencao_principal || "", (triagem.sentimento || {}).geral || ""].join(" ");
    }
    /** Devolve {recuperadas, ranking}; ranking traz todas as regras com score e decisão (para o simulador). */
    recuperar(conversa, triagem, k = 3, limiar = 4.0) {
      const scores = this.pontuar(this.consulta(conversa, triagem));
      const fixas = [], cand = [];
      this.regras.forEach((r, i) => {
        if (r.sempre) fixas.push({ ...r, relevancia: scores[i], motivo: "sempre" });
        else if (scores[i] >= limiar) cand.push([scores[i], r]);
      });
      cand.sort((a, b) => b[0] - a[0]);
      const escolhidas = cand.slice(0, k).map(([s, r]) => ({ ...r, relevancia: s, motivo: "relevancia" }));
      const ids = new Set([...fixas, ...escolhidas].map(r => r.id));
      const ranking = this.regras.map((r, i) => ({
        id: r.id, nome: r.nome, severidade: r.severidade, relevancia: scores[i],
        decisao: r.sempre ? "sempre" : ids.has(r.id) ? "relevancia" : scores[i] >= limiar ? "fora do top-k" : "abaixo do limiar",
      }));
      return { recuperadas: [...fixas, ...escolhidas], ranking };
    }
  }

  // ------------------------------------------------------------ 4. auditor (modo simulado) e nota
  const hora = m => Date.parse(m.created_at);
  function bate(padroes, texto) {
    const alvo = normalizar(texto);
    return padroes.some(p => new RegExp(normalizar(p)).test(alvo));
  }

  /** Avalia uma regra. Devolve {infracao, motivo} — infracao é null quando a regra foi cumprida ou não se aplica. */
  function detectar(regra, conversa, triagem) {
    const msgs = conversa.messages || [];
    const analista = msgs.filter(m => m.author_type === "human_agent");
    if (!analista.length) return { infracao: null, motivo: "sem mensagens do analista" };
    const det = regra.deteccao;
    if (regra.condicao === "sentimento_negativo" && triagem.sentimento.geral !== "negativo")
      return { infracao: null, motivo: "não se aplica: cliente sem sentimento negativo" };
    if (det.tipo === "padrao") {
      for (const m of analista) if (bate(det.padroes, m.body)) return { infracao: { turno: m.sequence, evidencia: m.body } };
      return { infracao: null, motivo: "nenhuma fala do analista bate com a infração" };
    }
    if (det.tipo === "ausencia") {
      const alvo = det.escopo === "primeira_mensagem_analista" ? analista.slice(0, 1) : analista;
      if (!alvo.some(m => bate(det.padroes, m.body)))
        return { infracao: { turno: alvo[0].sequence, evidencia: alvo.length === 1 ? alvo[0].body : "Nenhuma mensagem do analista contém o comportamento esperado." } };
      return { infracao: null, motivo: "comportamento esperado encontrado" };
    }
    if (det.tipo === "tempo") {
      const limite = det.limite_minutos * 60, inicio = msgs.indexOf(analista[0]);
      for (let i = inicio + 1; i < msgs.length; i++) {
        if (msgs[i].author_type !== "human_agent") continue;
        const espera = (hora(msgs[i]) - hora(msgs[i - 1])) / 1000;
        if (espera > limite)
          return { infracao: { turno: msgs[i].sequence, evidencia: `${Math.round(espera / 60)} min sem resposta (turno ${msgs[i - 1].sequence} → ${msgs[i].sequence})` } };
      }
      return { infracao: null, motivo: `respostas em até ${det.limite_minutos} min` };
    }
    return { infracao: null, motivo: "detector desconhecido" };
  }

  function calcularNota(infracoes, pesos) {
    const porRegra = {};
    for (const i of infracoes) porRegra[i.regra_id] = i.severidade;
    const desconto = Object.values(porRegra).reduce((a, s) => a + pesos[s], 0);
    return Math.max(0, NOTA_MAXIMA - desconto);
  }

  function auditar(conversa, triagem, regras, pesos) {
    const verificacoes = [], infracoes = [];
    for (const r of regras) {
      const { infracao, motivo } = detectar(r, conversa, triagem);
      verificacoes.push({ id: r.id, nome: r.nome, severidade: r.severidade, ok: !infracao, motivo, infracao });
      if (infracao) infracoes.push({ regra_id: r.id, ...infracao, justificativa: r.criterio_infracao, regra: r.nome,
        categoria: r.categoria, severidade: r.severidade, penalidade: pesos[r.severidade] });
    }
    const nota = calcularNota(infracoes, pesos);
    const parecer = !infracoes.length ? "Atendimento sem infrações nas regras avaliadas."
      : "Infrações: " + infracoes.map(i => `${i.regra} (${ROTULO_SEVERIDADE[i.severidade]})`).join("; ") + ".";
    const a = conversa.assignee || {};
    return { conversa_id: conversa.id, analista_id: a.id, analista: a.name, nota, infracoes, verificacoes, parecer, modo: "simulado" };
  }

  // ------------------------------------------------------------ 5. score por analista
  function mediaPorAnalista(auditorias) {
    const grupos = new Map();
    for (const a of auditorias) { const k = a.analista_id || "sem_analista"; if (!grupos.has(k)) grupos.set(k, []); grupos.get(k).push(a); }
    const ranking = [];
    for (const [id, itens] of grupos) {
      const notas = itens.map(a => a.nota);
      const sev = { baixa: 0, media: 0, grave: 0, muito_grave: 0 }, regras = {};
      for (const a of itens) for (const i of a.infracoes) { sev[i.severidade]++; regras[i.regra] = (regras[i.regra] || 0) + 1; }
      const freq = Object.keys(regras).reduce((m, r) => (m === null || regras[r] > regras[m] ? r : m), null);
      ranking.push({ analista_id: id, analista: itens[0].analista || id, conversas: itens.length,
        media: Math.round(100 * notas.reduce((x, y) => x + y, 0) / notas.length) / 100, minima: Math.min(...notas),
        notas_10: notas.filter(n => n === NOTA_MAXIMA).length, infracoes: Object.values(sev).reduce((x, y) => x + y, 0),
        por_severidade: sev, regra_mais_frequente: freq });
    }
    return ranking.sort((x, y) => y.media - x.media || (x.analista < y.analista ? -1 : x.analista > y.analista ? 1 : 0));
  }

  // ------------------------------------------------------------ etapa completa
  function auditarConversa(conversa, indice, pesos, k = 3, limiar = 4.0) {
    const triagem = triar(conversa);
    const rag = indice.recuperar(conversa, triagem, k, limiar);
    const resultado = auditar(conversa, triagem, rag.recuperadas, pesos);
    return { ...resultado, triagem, rag: rag.ranking,
      regras_consultadas: rag.recuperadas.map(r => ({ id: r.id, nome: r.nome, motivo: r.motivo, relevancia: r.relevancia })) };
  }

  const Motor = { normalizar, transcricao, validar, triar, IndiceRegras, detectar, calcularNota, auditar, mediaPorAnalista,
    auditarConversa, ROTULOS, ROTULO_SEVERIDADE };
  if (typeof module !== "undefined" && module.exports) module.exports = Motor;
  raiz.Motor = Motor;
})(typeof globalThis !== "undefined" ? globalThis : this);
