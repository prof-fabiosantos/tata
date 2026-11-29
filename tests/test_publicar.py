"""Montagem das saídas: hexágonos com contexto e faixa, ranking de municípios, pontos de 24 h."""
import h3

from ingestao import agregar_h3 as ag
from ingestao import publicar, risco
from ingestao.comum import config
from ingestao.dedup import agrupar
from ingestao.esquema import foco

R = config()["risco"]


class Ctx:
    """Contexto mínimo: todo hexágono em Manaus; o da primeira posição tem DETER e fica numa UC."""
    def __init__(self, cel_deter):
        self.cel_deter = cel_deter

    def res6(self, c):
        com = c == self.cel_deter
        return {"municipio": "1302603", "municipio_nome": "Manaus", "uf": "AM", "ti": None,
                "uc": {"situacao": "dentro", "nome": "APA X"} if com else None,
                "deter": {"desmatamento": {"ultimo": "2026-11-20", "area_km2": 1.0}} if com else None}

    def res5(self, c, filhos):
        return self.res6(next(iter(filhos)))


def montar():
    fs = [foco("firms", "NOAA-20", "VIIRS", "2026-11-28T17:10:00Z", -3.0, -60.0 - 0.004 * k, 5.0, "nominal", "dia") for k in range(3)]
    fs.append(foco("firms", "NOAA-21", "VIIRS", "2026-11-28T17:50:00Z", -5.0, -62.0, 2.0, "nominal", "dia"))
    a6 = ag.agregar(agrupar(fs))
    cel_deter = h3.latlng_to_cell(-3.0, -60.0, 6)
    return a6, Ctx(cel_deter), cel_deter


def test_hexagonos_com_faixa_e_contexto():
    a6, ctx, cel = montar()
    ls = publicar.preparar_hexagonos(a6, 6, "24h", ctx, None, R)
    faixas = {risco.chave(r["perfil"]): {"faixa": risco.faixa_pela_regra(r["perfil"], R), "status": "regra"} for r in ls}
    col = publicar.colunar(ls, faixas, R, {"1302603": 0})
    i = col["h3"].index(cel)
    ids = [f["id"] for f in R["faixas"]]
    assert col["uc"][i] == 2 and col["deter"][i] == 1 and col["deter_ultimo"][i] == "2026-11-20"
    assert ids[col["faixa"][i]] == risco.faixa_pela_regra(risco.perfil(col["focos"][i], col["frp_max"][i], "24h", True, True, None, R), R)
    assert col["tend"][i] is None  # sem histórico de 14 dias
    assert all(len(v) == len(col["h3"]) for v in col.values())


def test_ranking_e_pontos():
    a6, ctx, _ = montar()
    ls = publicar.preparar_hexagonos(a6, 6, "24h", ctx, None, R)
    faixas = {risco.chave(r["perfil"]): {"faixa": risco.faixa_pela_regra(r["perfil"], R), "status": "regra"} for r in ls}
    rk = publicar.ranking_municipios(ls, faixas, [], R)
    assert rk[0]["nome"] == "Manaus" and rk[0]["focos"] == sum(r["focos"] for r in ls)
    p = publicar.pontos_24h([{**foco("firms", "NOAA-21", "VIIRS", "2026-11-28T17:50:00Z", -5.0, -62.0, 2.0, "nominal", "dia")}])
    assert p["pontos"][0][:4] == [-5.0, -62.0, 2.0, 16]


def test_res5_tem_contexto():
    a6, ctx, _ = montar()
    ls = publicar.preparar_hexagonos(a6, 5, "7d", ctx, None, R)
    assert all(h3.get_resolution(r["h3"]) == 5 for r in ls) and sum(r["focos"] for r in ls) == sum(a["focos"] for a in a6.values())
