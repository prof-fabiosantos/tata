"""Faixas de atenção por hexágono: regra explícita + Jev (mesmo padrão do Pytu).

1. Código: cada hexágono vira um PERFIL de sinais (intensidade 0/1/2, DETER de desmatamento,
   TI ou UC, tendência de alta) e uma pontuação, pela regra de config/tata.json → risco.
2. Jev: recebe os perfis únicos (no máximo 24) numa só chamada e escolhe a faixa de cada um.
3. Servidor: confere a escolha do Jev contra a regra. Se divergir, vale a regra e o perfil fica
   marcado como "corrigida". Jev fora do ar ou sem chave: vale a regra, marcada como tal.
O Jev escolhe a faixa; ele não produz números.
"""
import hashlib
import itertools
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
from _agente import jev  # noqa: E402  (mesmo cliente do agente)

from .comum import log  # noqa: E402

ESCOPO = ("Faixa de atenção de um hexágono de cerca de 36 km² na Amazônia Legal, calculada a partir de "
          "focos de calor de satélite (Sentinel-3 e VIIRS). Não é confirmação de incêndio nem avaliação "
          "oficial de risco.")


def intensidade(focos: int, frp_max, janela: str, regra: dict) -> int:
    lim, frp = regra["intensidade"]["focos"][janela], regra["intensidade"]["frp_max_mw"]
    if focos >= lim["alta"] or (frp_max is not None and frp_max >= frp["alta"]):
        return 2
    if focos >= lim["media"] or (frp_max is not None and frp_max >= frp["media"]):
        return 1
    return 0


def tendencia_alta(recentes: int, anteriores: int, base_suficiente: bool, regra: dict) -> bool | None:
    """None quando não há 14 dias de histórico: sem base, a tendência não conta."""
    if not base_suficiente:
        return None
    t = regra["tendencia_alta"]
    return recentes >= t["focos_min"] and recentes >= t["razao_min"] * max(anteriores, 0.5)


def perfil(focos, frp_max, janela, deter_desmatamento: bool, ti_ou_uc: bool, tendencia, regra) -> tuple:
    return (intensidade(focos, frp_max, janela, regra), bool(deter_desmatamento), bool(ti_ou_uc), bool(tendencia))


def pontos(p: tuple, regra: dict) -> int:
    pts = regra["pontos"]
    i, deter, area, tend = p
    return ((pts["intensidade_alta"] if i == 2 else pts["intensidade_media"] if i == 1 else 0)
            + (pts["deter_desmatamento"] if deter else 0) + (pts["ti_ou_uc"] if area else 0)
            + (pts["tendencia_alta"] if tend else 0))


def faixa_pela_regra(p: tuple, regra: dict) -> str:
    n = pontos(p, regra)
    return [f["id"] for f in regra["faixas"] if n >= f["min"]][-1]


def chave(p: tuple) -> str:
    return "p{}{}{}{}".format(p[0], int(p[1]), int(p[2]), int(p[3]))


def descrever(p: tuple, janela_txt: str = "na janela de tempo escolhida") -> str:
    i, deter, area, tend = p
    partes = [["poucos focos e potência baixa", "intensidade média de focos ou de potência radiativa (FRP)",
               "intensidade alta de focos ou de potência radiativa (FRP)"][i] + f" {janela_txt}",
              "com alerta DETER de desmatamento nos últimos 90 dias no hexágono" if deter else "sem alerta DETER de desmatamento recente",
              "dentro ou a até 10 km de terra indígena ou unidade de conservação" if area else "longe de terra indígena e de unidade de conservação",
              "focos em alta: pelo menos o dobro da semana anterior" if tend else "sem tendência de alta"]
    return "; ".join(partes)


def todos_perfis():
    return list(itertools.product((0, 1, 2), (False, True), (False, True), (False, True)))


def perguntas(perfis: list[tuple], regra: dict) -> dict:
    criterios = {}
    for f, prox in itertools.zip_longest(regra["faixas"], regra["faixas"][1:]):
        faixa_txt = f"pontuação de {f['min']} ou mais" if prox is None else (
            f"pontuação {f['min']}" if prox["min"] - f["min"] == 1 else f"pontuação de {f['min']} a {prox['min'] - 1}")
        criterios[f["id"]] = f"{f['nome']}: {faixa_txt}."
    pts = regra["pontos"]
    regra_txt = (f"Some os pontos: intensidade média {pts['intensidade_media']}, intensidade alta {pts['intensidade_alta']}, "
                 f"alerta DETER de desmatamento {pts['deter_desmatamento']}, terra indígena ou unidade de conservação "
                 f"{pts['ti_ou_uc']}, tendência de alta {pts['tendencia_alta']}; ausência de um sinal vale 0.")
    # Como no Pytu, o Jev recebe o número já calculado pelo código e só escolhe a faixa.
    return {chave(p): {"type": "choice",
                       "instructions": f"Classifique EXCLUSIVAMENTE pela pontuação total {pontos(p, regra)} o perfil {chave(p)} "
                                       f"({descrever(p)}). {regra_txt} Use só a pontuação total e os intervalos das opções; "
                                       f"não avalie a gravidade por conta própria e não altere os intervalos.",
                       "criteria": criterios} for p in perfis}


def assinatura(perfis, regra) -> str:
    return hashlib.sha256(json.dumps([sorted(map(chave, perfis)), regra["versao"], regra["pontos"], regra["faixas"]],
                                     sort_keys=True).encode()).hexdigest()[:16]


def classificar_perfis(perfis: list[tuple], regra: dict, cache_path: Path | None = None) -> dict:
    """{chave: {'faixa', 'faixa_jev', 'status', 'confianca', 'modelo'}} para cada perfil.
    status: confirmada | corrigida | regra (Jev indisponível) | simulado."""
    perfis = sorted(set(perfis))
    if not perfis:
        return {}
    ass = assinatura(perfis, regra)
    if cache_path and cache_path.exists():
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
        if cache.get("assinatura") == ass and not any(v["status"] == "regra" for v in cache["perfis"].values()):
            log(f"Jev: perfis iguais aos da última classificação ({len(perfis)}); reaproveitando")
            return cache["perfis"]
    estado = json.dumps({"escopo": ESCOPO, "perfis": {chave(p): descrever(p) for p in perfis}}, ensure_ascii=False)
    out = {}
    try:
        r = jev.perguntar(estado, perguntas(perfis, regra))
        for p in perfis:
            a = r["answers"].get(chave(p)) or {}
            esperado = faixa_pela_regra(p, regra)
            escolha = a.get("choice")
            status = "simulado" if r["simulado"] else ("confirmada" if escolha == esperado else "corrigida")
            out[chave(p)] = {"faixa": esperado, "faixa_jev": escolha, "status": status,
                             "confianca": a.get("confidence"), "modelo": r["model"]}
        corrigidas = sum(v["status"] == "corrigida" for v in out.values())
        log(f"Jev ({r['model']}): {len(perfis)} perfis, {corrigidas} corrigidos pela regra")
    except Exception as e:  # rede, cota, chave
        log(f"Jev: FALHA ({str(e)[:120]}); faixas pela regra")
        out = {chave(p): {"faixa": faixa_pela_regra(p, regra), "faixa_jev": None, "status": "regra",
                          "confianca": None, "modelo": None} for p in perfis}
    if cache_path:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps({"assinatura": ass, "perfis": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    return out
