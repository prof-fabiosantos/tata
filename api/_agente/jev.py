"""Cliente do Jev (TypeSafe AI) e um simulador por palavras-chave para testes sem chave.

Mesmo cliente do Akub e do Mirá; só as regras do simulador são do Tatá.
"""
import os
import re
import unicodedata

import requests

URL = os.getenv("TYPESAFE_URL", "https://api.typesafe.ai/v1/systemone")
MODELO = os.getenv("JEV_MODEL", "jev-latest")


def _mock_ativo() -> bool:
    return os.getenv("JEV_MOCK", "0") == "1" or not os.getenv("TYPESAFE_API_KEY")


def perguntar(state, questions: dict) -> dict:
    """Envia uma chamada ao Jev e devolve {'answers': ..., 'model': ..., 'simulado': bool}."""
    if _mock_ativo():
        return {"answers": _simular(state, questions), "model": "simulador-local", "simulado": True}
    r = requests.post(
        URL,
        headers={"Authorization": f"Bearer {os.environ['TYPESAFE_API_KEY']}", "Content-Type": "application/json"},
        json={"model": MODELO, "state": state, "questions": questions},
        timeout=30,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"Jev respondeu {r.status_code}: {r.text[:300]}")
    j = r.json()
    return {"answers": j["answers"], "model": j.get("model", MODELO), "simulado": False}



# ---------------- simulador (só para desenvolvimento, testes e aula) ----------------
def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s).lower())
    return "".join(c for c in s if not unicodedata.combining(c))


# Regras por pergunta: (opção, expressão regular). A primeira que casar vence.
REGRAS: dict[str, list[tuple[str, str]]] = {
    "intencao": [
        ("tendencia", r"aument|diminu|tendenc|semana passada|semana anterior|piorando|melhorando"),
        ("como_funciona", r"como funciona|o que e (um )?foco|metodolog|limitac|de onde vem|quais satelites|com que frequencia"),
        ("explicar_area", r"esta area|essa area|area selecionada|este hexagono|esse hexagono|por que .*(faixa|critic)"),
        ("focos_perto", r"perto|proxim|ao redor|raio|-?\d{1,2}[.,]\d+\s*[,; ]\s*-?\d{1,3}[.,]\d+"),
        ("areas_criticas", r"critic|pior|mais grave|atencao alta|onde (esta|tem|ha) mais|quais municipios"),
        ("focos_municipio", r"foco|queimad|fogo|incendio|situacao|quantos"),
    ],
    "janela": [
        ("7d", r"semana|7 dias|sete dias"),
        ("30d", r"\bmes\b|30 dias|trinta dias"),
        ("24h", r"hoje|agora|24 ?h|ontem|ultimas horas"),
    ],
}


def _simular(state, questions):
    texto = _norm(state if isinstance(state, str) else str(state))
    out = {}
    for nome, q in questions.items():
        if q["type"] == "choice":
            opcoes = list(q["criteria"].keys())
            escolha = next((op for op, padrao in REGRAS.get(nome, []) if op in opcoes and re.search(padrao, texto)), None)
            escolha = escolha or ("nao_especificado" if "nao_especificado" in opcoes else
                                  "fora_do_tema" if "fora_do_tema" in opcoes else opcoes[0])
            out[nome] = {"type": "choice", "choice": escolha, "confidence": 0.9,
                         "probabilities": {o: (0.9 if o == escolha else 0.1 / max(1, len(opcoes) - 1)) for o in opcoes}}
        elif q["type"] == "score":
            out[nome] = {"type": "score", "score": 0.0, "confidence": 0.5,
                         "legend": {str(i): c for i, c in enumerate(q["criteria"])}}
        elif q["type"] == "noul":
            out[nome] = {"type": "noul", "noul": 0.1}
    return out
