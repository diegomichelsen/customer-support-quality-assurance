"""O motor JavaScript do simulador (docs/motor.js) dá o mesmo resultado que o Python."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from src import auditoria, gerar_dados
from src.rag import IndiceRegras, carregar_regras

RAIZ = Path(__file__).resolve().parent.parent

SCRIPT_NODE = """
const fs = require("fs"), path = require("path");
const Motor = require(process.argv[1]);
const base = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const indice = new Motor.IndiceRegras(base.regras);
const saida = {};
for (const arq of fs.readdirSync(process.argv[3]).filter(a => a.endsWith(".json")).sort()) {
  const c = JSON.parse(fs.readFileSync(path.join(process.argv[3], arq), "utf8"));
  const motivo = Motor.validar(c);
  if (motivo) { saida[c.id] = {motivo}; continue; }
  const a = Motor.auditarConversa(c, indice, base.pesos);
  saida[c.id] = {nota: a.nota, infracoes: a.infracoes.map(i => i.regra_id), regras: a.regras_consultadas.map(r => r.id),
                 intencao: a.triagem.intencao_principal, sentimento: a.triagem.sentimento.geral, risco: a.triagem.risco};
}
console.log(JSON.stringify(saida));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node não instalado")
def test_motor_js_igual_ao_python(tmp_path, monkeypatch):
    monkeypatch.setenv("MODO_IA", "simulado")
    pasta = tmp_path / "conv"
    gerar_dados.gerar(80, seed=11, pasta=pasta, gabarito=tmp_path / "gab.json")
    regras = RAIZ / "data" / "regras_qualidade.json"
    js = subprocess.run(["node", "-e", SCRIPT_NODE, str(RAIZ / "docs" / "motor.js"), str(regras), str(pasta)],
                        capture_output=True, text=True, check=True)
    resultado_js = json.loads(js.stdout)

    base = carregar_regras(regras)
    indice = IndiceRegras(base["regras"])
    for arq in sorted(pasta.glob("*.json")):
        c = json.loads(arq.read_text(encoding="utf-8"))
        a = auditoria.auditar_conversa(c, indice, base["pesos"])
        esperado = {"nota": a["nota"], "infracoes": [i["regra_id"] for i in a["infracoes"]],
                    "regras": [r["id"] for r in a["regras_consultadas"]], "intencao": a["triagem"]["intencao_principal"],
                    "sentimento": a["triagem"]["sentimento"]["geral"], "risco": a["triagem"]["risco"]}
        assert resultado_js[c["id"]] == esperado, c["id"]
