"""Agregação H3: contagens, FRP sem dupla contagem, satélites, janelas, resolução 5 e tendência."""
import datetime as dt

import h3

from ingestao import agregar_h3 as ag
from ingestao.dedup import agrupar
from ingestao.esquema import foco


def f(sat, quando, lat, lon, frp):
    fonte, sensor = ("sentinel3", "SLSTR") if sat.startswith("Sentinel") else ("firms", "VIIRS")
    return foco(fonte, sat, sensor, quando, lat, lon, frp, None, "dia")


def test_foco_duplicado_conta_uma_vez_e_frp_e_o_maior():
    d = agrupar([f("NOAA-20", "2026-11-28T17:10:00Z", -8.0, -55.0, 12.0),
                 f("NOAA-21", "2026-11-28T17:58:00Z", -8.003, -55.0, 20.0)])
    a = ag.agregar(d)
    assert len(a) == 1
    x = next(iter(a.values()))
    assert (x["focos"], x["deteccoes"], x["frp_soma"], x["frp_max"]) == (1, 2, 20.0, 20.0)
    assert ag.satelites_da_mascara(x["sat"]) == ["NOAA-20", "NOAA-21"]
    assert ag.iso_de_minutos(x["ultimo"]) == "2026-11-28T17:58:00Z"


def test_focos_distintos_somam_frp():
    d = agrupar([f("NOAA-20", "2026-11-28T17:10:00Z", -8.0, -55.0, 12.0),
                 f("NOAA-20", "2026-11-28T17:10:00Z", -8.0, -55.0035, 3.5)])
    x = next(iter(ag.agregar(d).values()))
    assert (x["focos"], x["frp_soma"], x["frp_max"]) == (2, 15.5, 12.0)


def test_frp_ausente_nao_vira_zero():
    d = agrupar([f("Sentinel-3A", "2026-11-28T01:40:00Z", -8.0, -55.0, None)])
    x = next(iter(ag.agregar(d).values()))
    assert x["focos"] == 1 and x["frp_max"] is None


def test_somar_dias_e_pai_res5():
    dia1 = ag.agregar(agrupar([f("NOAA-20", "2026-11-27T17:10:00Z", -8.0, -55.0, 5.0)]))
    dia2 = ag.agregar(agrupar([f("NOAA-21", "2026-11-28T17:10:00Z", -8.0, -55.0, 7.0),
                               f("NOAA-21", "2026-11-28T17:10:00Z", -8.2, -55.2, 1.0)]))
    soma = ag.somar([dia1, dia2])
    assert sum(a["focos"] for a in soma.values()) == 3
    r5 = ag.para_resolucao(soma, 5)
    assert all(h3.get_resolution(k) == 5 for k in r5)
    assert sum(a["focos"] for a in r5.values()) == 3
    assert max(a["frp_max"] for a in r5.values()) == 7.0


def test_tendencia_exige_14_dias():
    hoje = dt.date(2026, 11, 28)
    um = ag.agregar(agrupar([f("NOAA-20", "2026-11-28T17:10:00Z", -8.0, -55.0, 5.0)]))
    diarios = {(hoje - dt.timedelta(days=i)).isoformat(): {} for i in range(14)}
    diarios[hoje.isoformat()] = um
    t = ag.tendencia(diarios, hoje)
    assert t["base_suficiente"] and t["total"] == {"recentes": 1, "anteriores": 0}
    del diarios[(hoje - dt.timedelta(days=13)).isoformat()]
    assert not ag.tendencia(diarios, hoje)["base_suficiente"]


def test_colunar_ida_e_volta():
    a = ag.agregar(agrupar([f("NOAA-20", "2026-11-28T17:10:00Z", -8.0, -55.0, 5.0)]))
    assert ag.de_colunar(ag.colunar(a)) == a
