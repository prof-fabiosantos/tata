"""Monta os arquivos que o site e o agente leem (public/data/). Funções puras: recebem os agregados,
o contexto e as faixas, e devolvem dicionários prontos para gravar em JSON.

Hexágonos (hex_<janela>_r<res>.json), formato colunar (uma lista por campo, na ordem de "h3"):
    focos, deteccoes, frp_soma, frp_max, sat (máscara), ultimo (min. desde 1970 UTC),
    mun (índice em contexto/municipios.json), ti / uc (0 nenhuma, 1 a até raio_km, 2 dentro),
    ti_nome / uc_nome, deter (máscara: 1 desmatamento, 2 degradação, 4 queimada),
    deter_ultimo (data do alerta mais recente), tend ([7 d, 7 d anteriores] ou null),
    perfil, faixa (índice em "faixas"), jev (status da conferência)
"""
from collections import defaultdict

import h3

from . import risco
from .agregar_h3 import SATELITES_BIT, para_resolucao

DETER_BIT = {"desmatamento": 1, "degradacao": 2, "queimada": 4}
PROX = {None: 0, "perto": 1, "dentro": 2}


def contexto_do_hex(ctx, cel: str, res: int, filhos: dict | None):
    if res == 6:
        return ctx.res6(cel)
    return ctx.res5(cel, filhos or {})


def filhos_por_pai(ag6: dict, res: int) -> dict:
    out = defaultdict(dict)
    for k, a in ag6.items():
        out[h3.cell_to_parent(k, res)][k] = a["focos"]
    return out


def preparar_hexagonos(ag6: dict, res: int, janela: str, ctx, tend: dict, regra: dict) -> list[dict]:
    """Uma linha por hexágono com foco: agregado + contexto + perfil de risco (faixa entra depois)."""
    ag = ag6 if res == 6 else para_resolucao(ag6, res)
    filhos = filhos_por_pai(ag6, res) if res != 6 else {}
    t_hex = tend["por_hex"] if tend else {}
    linhas = []
    for cel, a in ag.items():
        c = contexto_do_hex(ctx, cel, res, filhos.get(cel))
        if c is None:  # fora da Amazônia Legal (não deveria ocorrer: o armazém já filtra)
            continue
        if res == 6:
            tr = t_hex.get(cel)
        else:
            tr = {"recentes": 0, "anteriores": 0}
            for f in filhos.get(cel, {}):
                v = t_hex.get(f)
                if v:
                    tr["recentes"] += v["recentes"]
                    tr["anteriores"] += v["anteriores"]
        base = bool(tend and tend["base_suficiente"])
        alta = risco.tendencia_alta(tr["recentes"], tr["anteriores"], base, regra) if tr and base else None
        deter = c["deter"] or {}
        perfil = risco.perfil(a["focos"], a["frp_max"], janela, "desmatamento" in deter,
                              bool(c["ti"] or c["uc"]), alta, regra)
        linhas.append({"h3": cel, **a, "ctx": c, "tend": [tr["recentes"], tr["anteriores"]] if (tr and base) else None,
                       "perfil": perfil})
    return linhas


def colunar(linhas: list[dict], faixas_por_perfil: dict, regra: dict, indice_mun: dict) -> dict:
    ids = [f["id"] for f in regra["faixas"]]
    linhas = sorted(linhas, key=lambda r: r["h3"])
    col = defaultdict(list)
    for r in linhas:
        c, fx = r["ctx"], faixas_por_perfil[risco.chave(r["perfil"])]
        col["h3"].append(r["h3"])
        for k in ("focos", "deteccoes", "frp_soma", "frp_max", "sat", "ultimo"):
            col[k].append(r[k])
        col["mun"].append(indice_mun.get(c["municipio"], -1))
        for tipo in ("ti", "uc"):
            col[tipo].append(PROX[(c[tipo] or {}).get("situacao")])
            col[f"{tipo}_nome"].append((c[tipo] or {}).get("nome"))
        deter = c["deter"] or {}
        col["deter"].append(sum(DETER_BIT[g] for g in deter))
        col["deter_ultimo"].append(max((e["ultimo"] for e in deter.values()), default=None))
        col["tend"].append(r["tend"])
        col["perfil"].append(risco.chave(r["perfil"]))
        col["faixa"].append(ids.index(fx["faixa"]))
        col["jev"].append(fx["status"])
    return dict(col)


def ranking_municipios(linhas6: list[dict], faixas_por_perfil: dict, municipios: list[dict], regra: dict) -> list[dict]:
    ids = [f["id"] for f in regra["faixas"]]
    por = {}
    for r in linhas6:
        c = r["ctx"]
        m = por.setdefault(c["municipio"], {"codigo": c["municipio"], "nome": c["municipio_nome"], "uf": c["uf"],
                                            "focos": 0, "deteccoes": 0, "frp_soma": 0.0, "hexagonos": 0,
                                            "por_faixa": {i: 0 for i in ids}, "ultimo": None})
        m["focos"] += r["focos"]
        m["deteccoes"] += r["deteccoes"]
        m["frp_soma"] = round(m["frp_soma"] + r["frp_soma"], 2)
        m["hexagonos"] += 1
        m["por_faixa"][faixas_por_perfil[risco.chave(r["perfil"])]["faixa"]] += 1
        m["ultimo"] = r["ultimo"] if m["ultimo"] is None else max(m["ultimo"], r["ultimo"])
    return sorted(por.values(), key=lambda m: (-m["focos"], m["nome"]))


def pontos_24h(deteccoes: list[dict]) -> dict:
    """Focos pontuais das últimas 24 h: [lat, lon, frp_mw, máscara do satélite, minuto UTC]."""
    from .agregar_h3 import minutos
    return {"campos": ["lat", "lon", "frp_mw", "sat", "minuto"],
            "pontos": [[d["lat"], d["lon"], d["frp_mw"], SATELITES_BIT[d["satelite"]], minutos(d["datahora_utc"])]
                       for d in sorted(deteccoes, key=lambda d: d["datahora_utc"])]}


def municipios_diario(diarios: dict, ctx) -> list[dict]:
    """Focos únicos por município e dia UTC (para a tendência por município no agente)."""
    linhas = []
    for dia in sorted(diarios):
        por = defaultdict(lambda: [0, 0])
        for cel, a in diarios[dia].items():
            c = ctx.res6(cel)
            if c:
                por[c["municipio"]][0] += a["focos"]
                por[c["municipio"]][1] += a["deteccoes"]
        linhas += [{"dia": dia, "municipio": m, "focos": v[0], "deteccoes": v[1]} for m, v in sorted(por.items())]
    return linhas
